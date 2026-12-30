"""ObservabilityPlugin (ADK BasePlugin) for Cloud Trace, Cloud Logging, and run telemetry.

Records every agent, LLM call, tool invocation, and workflow event with accurate
start offsets, durations, token usage, model metadata, search counts, and OpenTelemetry
trace IDs without any BigQuery dependency.
"""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events.event import Event
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import trace as otel_trace

from .config import AgentSettings
from .pii_redactor import PiiRedactor, redact_structure, redact_text
from .schemas import RunTelemetry, SpanRecord

class _StdoutStreamHandler(logging.StreamHandler):
    """StreamHandler that always writes to the current sys.stdout."""

    def __init__(self) -> None:
        super().__init__()

    @property
    def stream(self) -> Any:
        return sys.stdout

    @stream.setter
    def stream(self, _value: Any) -> None:
        pass


def _configure_structured_logger() -> logging.Logger:
    """Configure single-line JSON stdout logging at INFO level for Cloud Logging."""
    log = logging.getLogger("research_agent.observability")
    log.setLevel(logging.INFO)
    log.propagate = False
    if not log.handlers:
        handler = _StdoutStreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
    return log


logger = _configure_structured_logger()

# Conservative pricing estimates (USD per 1M tokens) for observability dashboard display
_INPUT_USD_PER_M = 1.25
_OUTPUT_USD_PER_M = 5.00


def _state_to_dict(state: Any) -> dict[str, Any]:
    """Safely convert ADK State or Mapping to a plain Python dict."""
    if state is None:
        return {}
    if isinstance(state, dict):
        return state
    to_dict = getattr(state, "to_dict", None)
    if callable(to_dict):
        res = to_dict()
        return res if isinstance(res, dict) else {}
    if isinstance(state, Mapping):
        return dict(state)
    return {}


def _current_otel_trace_id(fallback: str | None = None) -> str:
    """Return the active OpenTelemetry 32-char hex trace ID, or a generated fallback."""
    span = otel_trace.get_current_span()
    if span is not None:
        span_ctx = span.get_span_context()
        if span_ctx is not None and span_ctx.is_valid and span_ctx.trace_id:
            return f"{span_ctx.trace_id:032x}"
    return fallback or uuid.uuid4().hex


def emit_structured_log(
    message: str,
    *,
    severity: str = "INFO",
    trace_id: str | None = None,
    project_id: str | None = None,
    report_id: str | None = None,
    extra: dict[str, Any] | None = None,
    redactor: PiiRedactor | None = None,
) -> int:
    """Emit a PII-redacted single-line JSON structured log recognized by Cloud Logging.

    Returns the number of PII findings scrubbed from this log entry.
    """
    msg_res = redact_text(message, redactor=redactor)
    redacted_count = msg_res.redacted_count

    payload: dict[str, Any] = {
        "severity": severity.upper(),
        "service": "research-agent",
        "message": msg_res.text,
    }
    if report_id:
        payload["report_id"] = report_id
    if trace_id:
        payload["trace_id"] = trace_id
        if project_id:
            payload["logging.googleapis.com/trace"] = (
                f"projects/{project_id}/traces/{trace_id}"
            )
    if extra:
        cleaned_extra, extra_res = redact_structure(extra, redactor=redactor)
        redacted_count += extra_res.redacted_count
        payload.update(cleaned_extra)
    if redacted_count > 0:
        payload["pii_redacted"] = True
        payload["pii_redactions_count"] = redacted_count

    level = getattr(logging, severity.upper(), logging.INFO)
    logger.log(level, json.dumps(payload, default=str))
    return redacted_count


@dataclass
class _ActiveSpan:
    span_id: str
    parent_span_id: str | None
    name: str
    kind: str
    start_ns: int
    model: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class _RunTracker:
    invocation_id: str
    trace_id: str
    report_id: str
    start_ns: int
    model: str
    model_location: str
    spans: list[SpanRecord] = field(default_factory=list)
    agent_stacks: dict[str, list[_ActiveSpan]] = field(default_factory=dict)
    llm_stacks: dict[str, list[_ActiveSpan]] = field(default_factory=dict)
    tool_stacks: dict[str, list[_ActiveSpan]] = field(default_factory=dict)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    llm_calls: int = 0
    search_queries_count: int = 0
    review_iterations: int = 0
    pii_redactions_count: int = 0
    dlp_engine: str = "regex_fallback"

    def offset_ms(self, ts_ns: int) -> int:
        return max(0, (ts_ns - self.start_ns) // 1_000_000)

    def to_telemetry(self) -> RunTelemetry:
        now_ns = time.monotonic_ns()
        total_duration_ms = max(1, (now_ns - self.start_ns) // 1_000_000)
        total_tokens = self.total_input_tokens + self.total_output_tokens
        estimated_cost = round(
            (self.total_input_tokens / 1_000_000.0) * _INPUT_USD_PER_M
            + (self.total_output_tokens / 1_000_000.0) * _OUTPUT_USD_PER_M,
            6,
        )
        ordered_spans = sorted(self.spans, key=lambda s: (s.start_offset_ms, s.name))
        return RunTelemetry(
            trace_id=self.trace_id,
            model=self.model,
            model_location=self.model_location,
            total_duration_ms=total_duration_ms,
            total_input_tokens=self.total_input_tokens,
            total_output_tokens=self.total_output_tokens,
            total_tokens=total_tokens,
            llm_calls=self.llm_calls,
            search_queries_count=self.search_queries_count,
            review_iterations=self.review_iterations,
            estimated_cost_usd=estimated_cost,
            pii_redactions_count=self.pii_redactions_count,
            dlp_engine=self.dlp_engine,
            spans=ordered_spans,
        )


class ObservabilityPlugin(BasePlugin):
    """ADK v2 BasePlugin capturing trace waterfall spans, token usage, and structured logs."""

    def __init__(
        self,
        settings: AgentSettings | None = None,
        redactor: PiiRedactor | None = None,
    ) -> None:
        super().__init__(name="research_observability_plugin")
        self._settings = settings or AgentSettings.from_env()
        self._redactor = redactor or PiiRedactor(
            project_id=self._settings.gcp_project_id,
            enable_cloud_dlp=self._settings.enable_cloud_dlp,
        )
        self._trackers: dict[str, _RunTracker] = {}
        self._latest_telemetry: dict[str, RunTelemetry] = {}

    def _get_or_create_tracker(
        self,
        invocation_id: str,
        state: Any = None,
    ) -> _RunTracker:
        state_dict = _state_to_dict(state)
        tracker = self._trackers.get(invocation_id)
        if tracker is None:
            report_id = str(state_dict.get("report_id") or "")
            existing_trace = str(state_dict.get("trace_id") or "") or None
            trace_id = _current_otel_trace_id(fallback=existing_trace)
            tracker = _RunTracker(
                invocation_id=invocation_id,
                trace_id=trace_id,
                report_id=report_id,
                start_ns=time.monotonic_ns(),
                model=self._settings.gemini_model_id,
                model_location=self._settings.gemini_model_location,
                dlp_engine="cloud_dlp" if self._redactor.cloud_dlp_enabled else "regex_fallback",
            )
            self._trackers[invocation_id] = tracker
        elif state_dict:
            if not tracker.report_id and state_dict.get("report_id"):
                tracker.report_id = str(state_dict["report_id"])
            if state_dict.get("review_iteration") is not None:
                tracker.review_iterations = max(
                    tracker.review_iterations, int(state_dict["review_iteration"])
                )
            if state_dict.get("pii_redactions_count") is not None:
                tracker.pii_redactions_count = max(
                    tracker.pii_redactions_count, int(state_dict["pii_redactions_count"])
                )
            if state_dict.get("dlp_engine"):
                tracker.dlp_engine = str(state_dict["dlp_engine"])
        return tracker

    def get_telemetry(
        self,
        invocation_id: str | None = None,
        report_id: str | None = None,
    ) -> RunTelemetry:
        """Return live or completed RunTelemetry for the given invocation or report."""
        if invocation_id and invocation_id in self._trackers:
            return self._trackers[invocation_id].to_telemetry()
        if report_id and report_id in self._latest_telemetry:
            return self._latest_telemetry[report_id]
        if invocation_id and invocation_id in self._latest_telemetry:
            return self._latest_telemetry[invocation_id]
        return RunTelemetry(
            trace_id=_current_otel_trace_id(),
            model=self._settings.gemini_model_id,
            model_location=self._settings.gemini_model_location,
        )

    def record_node_span(
        self,
        *,
        invocation_id: str,
        name: str,
        duration_ms: int,
        status: str = "ok",
        attributes: dict[str, Any] | None = None,
        error: str | None = None,
        state: Any = None,
    ) -> None:
        """Explicitly record a workflow function node span."""
        tracker = self._get_or_create_tracker(invocation_id, state=state)
        now_ns = time.monotonic_ns()
        start_offset = max(0, tracker.offset_ms(now_ns) - max(0, duration_ms))
        cleaned_attrs, attr_res = redact_structure(attributes or {}, redactor=self._redactor)
        cleaned_err = redact_text(error, redactor=self._redactor) if error else None
        tracker.pii_redactions_count += attr_res.redacted_count + (
            cleaned_err.redacted_count if cleaned_err else 0
        )
        span = SpanRecord(
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=None,
            name=name,
            kind="node",
            start_offset_ms=start_offset,
            duration_ms=max(0, duration_ms),
            status="error" if status == "error" else "ok",
            attributes=cleaned_attrs,
            error=cleaned_err.text if cleaned_err else None,
        )
        tracker.spans.append(span)

    def _sync_state_snapshot(
        self,
        tracker: _RunTracker,
        state: Any,
    ) -> RunTelemetry:
        telemetry = tracker.to_telemetry()
        self._latest_telemetry[tracker.invocation_id] = telemetry
        if tracker.report_id:
            self._latest_telemetry[tracker.report_id] = telemetry
        if state is not None:
            try:
                state["trace_id"] = telemetry.trace_id
                state["telemetry_snapshot"] = telemetry.model_dump()
            except Exception:
                pass
        return telemetry

    async def before_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> types.Content | None:
        state = invocation_context.session.state if invocation_context.session else {}
        tracker = self._get_or_create_tracker(invocation_context.invocation_id, state=state)
        self._sync_state_snapshot(tracker, state)
        tracker.pii_redactions_count += emit_structured_log(
            "Research workflow invocation started",
            trace_id=tracker.trace_id,
            project_id=self._settings.gcp_project_id,
            report_id=tracker.report_id,
            extra={
                "invocation_id": invocation_context.invocation_id,
                "session_id": invocation_context.session.id if invocation_context.session else "",
                "user_id": invocation_context.user_id,
            },
            redactor=self._redactor,
        )
        return None

    async def after_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> None:
        state = invocation_context.session.state if invocation_context.session else {}
        tracker = self._get_or_create_tracker(invocation_context.invocation_id, state=state)
        telemetry = self._sync_state_snapshot(tracker, state)
        tracker.pii_redactions_count += emit_structured_log(
            "Research workflow invocation completed",
            trace_id=telemetry.trace_id,
            project_id=self._settings.gcp_project_id,
            report_id=tracker.report_id,
            extra={
                "event": "research_completed",
                "status": "completed",
                "invocation_id": invocation_context.invocation_id,
                "duration_ms": telemetry.total_duration_ms,
                "total_tokens": telemetry.total_tokens,
                "llm_calls": telemetry.llm_calls,
                "search_queries_count": telemetry.search_queries_count,
                "spans_count": len(telemetry.spans),
            },
            redactor=self._redactor,
        )
        self._trackers.pop(invocation_context.invocation_id, None)

    async def on_run_error_callback(
        self,
        *,
        invocation_context: InvocationContext,
        error: Exception,
    ) -> None:
        state = invocation_context.session.state if invocation_context.session else {}
        tracker = self._get_or_create_tracker(invocation_context.invocation_id, state=state)
        telemetry = self._sync_state_snapshot(tracker, state)
        tracker.pii_redactions_count += emit_structured_log(
            f"Research workflow invocation failed: {error}",
            severity="ERROR",
            trace_id=telemetry.trace_id,
            project_id=self._settings.gcp_project_id,
            report_id=tracker.report_id,
            extra={"invocation_id": invocation_context.invocation_id, "error_type": type(error).__name__},
            redactor=self._redactor,
        )
        self._trackers.pop(invocation_context.invocation_id, None)

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        tracker = self._get_or_create_tracker(
            callback_context.invocation_id, state=_state_to_dict(callback_context.state)
        )
        branch = getattr(callback_context._invocation_context, "branch", None) or "root"
        stack = tracker.agent_stacks.setdefault(branch, [])
        parent_id = stack[-1].span_id if stack else None
        active = _ActiveSpan(
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=parent_id,
            name=agent.name,
            kind="agent",
            start_ns=time.monotonic_ns(),
            attributes={"branch": branch},
        )
        stack.append(active)
        self._sync_state_snapshot(tracker, callback_context.state)
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        tracker = self._get_or_create_tracker(
            callback_context.invocation_id, state=_state_to_dict(callback_context.state)
        )
        branch = getattr(callback_context._invocation_context, "branch", None) or "root"
        stack = tracker.agent_stacks.get(branch) or []
        active = stack.pop() if stack else None
        now_ns = time.monotonic_ns()
        if active is not None:
            duration_ms = max(0, (now_ns - active.start_ns) // 1_000_000)
            tracker.spans.append(
                SpanRecord(
                    span_id=active.span_id,
                    parent_span_id=active.parent_span_id,
                    name=active.name,
                    kind="agent",
                    start_offset_ms=tracker.offset_ms(active.start_ns),
                    duration_ms=duration_ms,
                    status="ok",
                    attributes=active.attributes,
                )
            )
            tracker.pii_redactions_count += emit_structured_log(
                f"Agent finished: {agent.name}",
                trace_id=tracker.trace_id,
                project_id=self._settings.gcp_project_id,
                report_id=tracker.report_id,
                extra={"agent": agent.name, "branch": branch, "duration_ms": duration_ms},
                redactor=self._redactor,
            )
        self._sync_state_snapshot(tracker, callback_context.state)
        return None

    async def on_agent_error_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
        error: Exception,
    ) -> None:
        tracker = self._get_or_create_tracker(
            callback_context.invocation_id, state=_state_to_dict(callback_context.state)
        )
        branch = getattr(callback_context._invocation_context, "branch", None) or "root"
        stack = tracker.agent_stacks.get(branch) or []
        active = stack.pop() if stack else None
        now_ns = time.monotonic_ns()
        err_res = redact_text(str(error), redactor=self._redactor)
        tracker.pii_redactions_count += err_res.redacted_count
        if active is not None:
            duration_ms = max(0, (now_ns - active.start_ns) // 1_000_000)
            tracker.spans.append(
                SpanRecord(
                    span_id=active.span_id,
                    parent_span_id=active.parent_span_id,
                    name=active.name,
                    kind="agent",
                    start_offset_ms=tracker.offset_ms(active.start_ns),
                    duration_ms=duration_ms,
                    status="error",
                    attributes=active.attributes,
                    error=err_res.text,
                )
            )
        tracker.pii_redactions_count += emit_structured_log(
            f"Agent error in {agent.name}: {err_res.text}",
            severity="ERROR",
            trace_id=tracker.trace_id,
            project_id=self._settings.gcp_project_id,
            report_id=tracker.report_id,
            extra={"agent": agent.name, "branch": branch},
            redactor=self._redactor,
        )
        self._sync_state_snapshot(tracker, callback_context.state)

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        tracker = self._get_or_create_tracker(
            callback_context.invocation_id, state=_state_to_dict(callback_context.state)
        )
        branch = getattr(callback_context._invocation_context, "branch", None) or "root"
        agent_stack = tracker.agent_stacks.get(branch) or []
        parent_id = agent_stack[-1].span_id if agent_stack else None
        model_name = llm_request.model or self._settings.gemini_model_id
        active = _ActiveSpan(
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=parent_id,
            name=f"llm:{callback_context.agent_name}",
            kind="llm",
            start_ns=time.monotonic_ns(),
            model=model_name,
            attributes={"agent": callback_context.agent_name, "branch": branch},
        )
        tracker.llm_stacks.setdefault(branch, []).append(active)
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        tracker = self._get_or_create_tracker(
            callback_context.invocation_id, state=_state_to_dict(callback_context.state)
        )
        branch = getattr(callback_context._invocation_context, "branch", None) or "root"
        stack = tracker.llm_stacks.get(branch) or []
        active = stack.pop() if stack else None
        now_ns = time.monotonic_ns()

        usage = getattr(llm_response, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        total_tokens = (
            int(getattr(usage, "total_token_count", 0) or 0)
            if usage
            else input_tokens + output_tokens
        )
        if total_tokens == 0 and (input_tokens or output_tokens):
            total_tokens = input_tokens + output_tokens

        grounding = getattr(llm_response, "grounding_metadata", None)
        search_queries = []
        if grounding is not None:
            raw_queries = (
                grounding.get("web_search_queries")
                if isinstance(grounding, dict)
                else getattr(grounding, "web_search_queries", None)
            )
            search_queries = [str(q) for q in (raw_queries or []) if str(q).strip()]

        tracker.llm_calls += 1
        tracker.total_input_tokens += input_tokens
        tracker.total_output_tokens += output_tokens
        tracker.search_queries_count += len(search_queries)

        if active is not None:
            duration_ms = max(0, (now_ns - active.start_ns) // 1_000_000)
            attrs = dict(active.attributes)
            if search_queries:
                cleaned_q, q_res = redact_structure(search_queries, redactor=self._redactor)
                tracker.pii_redactions_count += q_res.redacted_count
                attrs["search_queries"] = cleaned_q
                attrs["search_queries_count"] = len(search_queries)
            tracker.spans.append(
                SpanRecord(
                    span_id=active.span_id,
                    parent_span_id=active.parent_span_id,
                    name=active.name,
                    kind="llm",
                    start_offset_ms=tracker.offset_ms(active.start_ns),
                    duration_ms=duration_ms,
                    status="ok",
                    model=active.model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    attributes=attrs,
                )
            )
            tracker.pii_redactions_count += emit_structured_log(
                f"LLM call completed: {callback_context.agent_name}",
                trace_id=tracker.trace_id,
                project_id=self._settings.gcp_project_id,
                report_id=tracker.report_id,
                extra={
                    "agent": callback_context.agent_name,
                    "model": active.model,
                    "duration_ms": duration_ms,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "search_queries_count": len(search_queries),
                },
                redactor=self._redactor,
            )
        self._sync_state_snapshot(tracker, callback_context.state)
        return None

    async def on_model_error_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
        error: Exception,
    ) -> LlmResponse | None:
        tracker = self._get_or_create_tracker(
            callback_context.invocation_id, state=_state_to_dict(callback_context.state)
        )
        branch = getattr(callback_context._invocation_context, "branch", None) or "root"
        stack = tracker.llm_stacks.get(branch) or []
        active = stack.pop() if stack else None
        now_ns = time.monotonic_ns()
        err_res = redact_text(str(error), redactor=self._redactor)
        tracker.pii_redactions_count += err_res.redacted_count
        if active is not None:
            duration_ms = max(0, (now_ns - active.start_ns) // 1_000_000)
            tracker.spans.append(
                SpanRecord(
                    span_id=active.span_id,
                    parent_span_id=active.parent_span_id,
                    name=active.name,
                    kind="llm",
                    start_offset_ms=tracker.offset_ms(active.start_ns),
                    duration_ms=duration_ms,
                    status="error",
                    model=active.model or llm_request.model,
                    attributes=active.attributes,
                    error=err_res.text,
                )
            )
        tracker.pii_redactions_count += emit_structured_log(
            f"LLM error in {callback_context.agent_name}: {err_res.text}",
            severity="ERROR",
            trace_id=tracker.trace_id,
            project_id=self._settings.gcp_project_id,
            report_id=tracker.report_id,
            extra={"agent": callback_context.agent_name, "model": llm_request.model},
            redactor=self._redactor,
        )
        self._sync_state_snapshot(tracker, callback_context.state)
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        tracker = self._get_or_create_tracker(
            tool_context.invocation_id, state=_state_to_dict(tool_context.state)
        )
        branch = getattr(tool_context._invocation_context, "branch", None) or "root"
        agent_stack = tracker.agent_stacks.get(branch) or []
        parent_id = agent_stack[-1].span_id if agent_stack else None
        active = _ActiveSpan(
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=parent_id,
            name=f"tool:{tool.name}",
            kind="tool",
            start_ns=time.monotonic_ns(),
            attributes={"tool": tool.name, "arg_keys": sorted(tool_args.keys())},
        )
        tracker.tool_stacks.setdefault(branch, []).append(active)
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        tracker = self._get_or_create_tracker(
            tool_context.invocation_id, state=_state_to_dict(tool_context.state)
        )
        branch = getattr(tool_context._invocation_context, "branch", None) or "root"
        stack = tracker.tool_stacks.get(branch) or []
        active = stack.pop() if stack else None
        now_ns = time.monotonic_ns()
        if active is not None:
            duration_ms = max(0, (now_ns - active.start_ns) // 1_000_000)
            tracker.spans.append(
                SpanRecord(
                    span_id=active.span_id,
                    parent_span_id=active.parent_span_id,
                    name=active.name,
                    kind="tool",
                    start_offset_ms=tracker.offset_ms(active.start_ns),
                    duration_ms=duration_ms,
                    status="ok",
                    attributes=active.attributes,
                )
            )
        self._sync_state_snapshot(tracker, tool_context.state)
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        tracker = self._get_or_create_tracker(
            tool_context.invocation_id, state=_state_to_dict(tool_context.state)
        )
        branch = getattr(tool_context._invocation_context, "branch", None) or "root"
        stack = tracker.tool_stacks.get(branch) or []
        active = stack.pop() if stack else None
        now_ns = time.monotonic_ns()
        err_res = redact_text(str(error), redactor=self._redactor)
        tracker.pii_redactions_count += err_res.redacted_count
        if active is not None:
            duration_ms = max(0, (now_ns - active.start_ns) // 1_000_000)
            tracker.spans.append(
                SpanRecord(
                    span_id=active.span_id,
                    parent_span_id=active.parent_span_id,
                    name=active.name,
                    kind="tool",
                    start_offset_ms=tracker.offset_ms(active.start_ns),
                    duration_ms=duration_ms,
                    status="error",
                    attributes=active.attributes,
                    error=err_res.text,
                )
            )
        self._sync_state_snapshot(tracker, tool_context.state)
        return None

    async def on_event_callback(
        self,
        *,
        invocation_context: InvocationContext,
        event: Event,
    ) -> Event | None:
        state = invocation_context.session.state if invocation_context.session else {}
        tracker = self._get_or_create_tracker(invocation_context.invocation_id, state=state)
        # Keep review_iterations synced if updated via state_delta
        if event.actions and event.actions.state_delta:
            rev = event.actions.state_delta.get("review_iteration")
            if isinstance(rev, int):
                tracker.review_iterations = max(tracker.review_iterations, rev)
        return None
