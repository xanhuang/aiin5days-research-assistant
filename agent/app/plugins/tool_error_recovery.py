"""Guided Tool Error Recovery Plugin (ADK BasePlugin).

Intercepts tool exceptions, empty/errored tool responses, and model errors,
returning a structured, PII-redacted recovery payload directly to the LLM with
actionable retry instructions and graceful fallback guidance.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from ..pii_redactor import PiiRedactor, redact_text

logger = logging.getLogger("research_agent.tool_error_recovery")

ErrorCategory = Literal[
    "rate_limit",
    "timeout",
    "invalid_arguments",
    "empty_results",
    "upstream_error",
]


def classify_error(error_text: str) -> ErrorCategory:
    """Classify an exception or error string into a canonical recovery category."""
    low = (error_text or "").lower()
    if any(k in low for k in ("429", "rate limit", "rate_limit", "resource_exhausted", "quota", "too many requests")):
        return "rate_limit"
    if any(k in low for k in ("timeout", "timed out", "deadline", "504", "gateway timeout")):
        return "timeout"
    if any(
        k in low
        for k in (
            "invalid",
            "validation",
            "typeerror",
            "valueerror",
            "missing required",
            "bad request",
            "400",
            "schema",
            "argument",
        )
    ):
        return "invalid_arguments"
    if any(k in low for k in ("empty", "no results", "not found", "0 results", "no data")):
        return "empty_results"
    return "upstream_error"


def _build_recovery_guidance(
    *,
    tool_name: str,
    category: ErrorCategory,
    attempt: int,
    max_attempts: int,
) -> tuple[str, str]:
    """Return (recovery_instructions, fallback_action) tailored to category and retry budget."""
    retries_left = max(0, max_attempts - attempt)

    if category == "rate_limit":
        instructions = (
            f"Tool '{tool_name}' hit a rate limit (attempt {attempt}/{max_attempts}). "
            + (
                f"Simplify your query to fewer concurrent lookups and retry once ({retries_left} attempt(s) remaining)."
                if retries_left > 0
                else "Do NOT retry this tool again; proceed immediately with the fallback action."
            )
        )
        fallback = (
            "Synthesize using already-gathered verified sources and transparently note any "
            "rate-limited data gaps in methodology_and_limitations."
        )
        return instructions, fallback

    if category == "timeout":
        instructions = (
            f"Tool '{tool_name}' timed out (attempt {attempt}/{max_attempts}). "
            + (
                f"Narrow the query scope, request smaller date ranges or fewer fields, and retry ({retries_left} attempt(s) remaining)."
                if retries_left > 0
                else "Do NOT retry this tool again; continue using collected evidence."
            )
        )
        fallback = (
            "Continue with verified partial findings from peer sub-agents and disclose the "
            "timed-out source in methodology_and_limitations."
        )
        return instructions, fallback

    if category == "invalid_arguments":
        instructions = (
            f"Tool '{tool_name}' rejected the arguments (attempt {attempt}/{max_attempts}). "
            + (
                f"Inspect the error_message, fix parameter names/types/formats to match the tool schema, and retry ({retries_left} attempt(s) remaining)."
                if retries_left > 0
                else "Stop calling this tool with malformed inputs and proceed with fallback."
            )
        )
        fallback = (
            "Fall back to alternative verified tools or existing grounded context without fabricating values."
        )
        return instructions, fallback

    if category == "empty_results":
        instructions = (
            f"Tool '{tool_name}' returned empty results (attempt {attempt}/{max_attempts}). "
            + (
                f"Broaden your search terms, remove overly strict date/entity filters, or try synonyms and retry ({retries_left} attempt(s) remaining)."
                if retries_left > 0
                else "Accept that no matching records exist in this source and move on."
            )
        )
        fallback = (
            "Rely on verified evidence from other sources and explicitly note the missing data point "
            "rather than guessing or inventing metrics."
        )
        return instructions, fallback

    instructions = (
        f"Tool '{tool_name}' encountered an upstream error (attempt {attempt}/{max_attempts}). "
        + (
            f"Retry with a simpler, self-contained query ({retries_left} attempt(s) remaining)."
            if retries_left > 0
            else "Retry budget exhausted; do NOT call this tool again."
        )
    )
    fallback = (
        "Degrade gracefully using confirmed findings from completed tracks and document the "
        "upstream outage in methodology_and_limitations."
    )
    return instructions, fallback


def _is_soft_error_or_empty(result: Any) -> tuple[bool, ErrorCategory, str]:
    """Inspect a tool return dict to detect soft errors or empty result sets."""
    if not isinstance(result, dict):
        return False, "upstream_error", ""

    # Never re-wrap an already structured recovery payload
    if result.get("status") == "error_recoverable":
        return False, "upstream_error", ""

    status_val = str(result.get("status") or "").strip().lower()
    err_val = result.get("error") or result.get("error_message")
    if status_val in {"error", "failed", "failure"} or bool(err_val):
        msg = str(err_val or result.get("message") or f"Tool reported status={status_val}")
        return True, classify_error(msg), msg

    for list_key in ("results", "items", "documents", "records", "sources"):
        if list_key in result and isinstance(result[list_key], list) and len(result[list_key]) == 0:
            if result.get("allow_empty") is True:
                return False, "empty_results", ""
            return True, "empty_results", f"Tool returned 0 items in '{list_key}'."

    return False, "empty_results", ""


class GuidedToolErrorRecoveryPlugin(BasePlugin):
    """ADK v2 BasePlugin returning structured, PII-redacted recovery payloads directly to the LLM."""

    def __init__(
        self,
        *,
        max_attempts: int = 3,
        redactor: PiiRedactor | None = None,
    ) -> None:
        super().__init__(name="guided_tool_error_recovery_plugin")
        self.max_attempts = max(1, max_attempts)
        self._redactor = redactor
        self._attempts: dict[tuple[str, str], int] = {}
        self._recovery_log: dict[str, list[dict[str, Any]]] = {}

    def get_recovery_events(self, invocation_id: str) -> list[dict[str, Any]]:
        """Return all guided recovery payloads emitted during ``invocation_id``."""
        return list(self._recovery_log.get(invocation_id) or [])

    def _build_payload(
        self,
        *,
        invocation_id: str,
        tool_name: str,
        category: ErrorCategory,
        raw_error: str,
    ) -> dict[str, Any]:
        key = (invocation_id, tool_name)
        attempt = self._attempts.get(key, 0) + 1
        self._attempts[key] = attempt

        redacted = redact_text(raw_error, redactor=self._redactor)
        recovery_instructions, fallback_action = _build_recovery_guidance(
            tool_name=tool_name,
            category=category,
            attempt=attempt,
            max_attempts=self.max_attempts,
        )
        payload: dict[str, Any] = {
            "status": "error_recoverable",
            "tool_name": tool_name,
            "error_category": category,
            "error_message": redacted.text[:400],
            "attempt": attempt,
            "max_attempts": self.max_attempts,
            "recovery_instructions": recovery_instructions,
            "fallback_action": fallback_action,
        }
        self._recovery_log.setdefault(invocation_id, []).append(payload)
        logger.warning(
            "Guided tool recovery triggered for %s (%s, attempt %d/%d)",
            tool_name,
            category,
            attempt,
            self.max_attempts,
        )
        return payload

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        raw_error = f"{type(error).__name__}: {error}"
        category = classify_error(raw_error)
        payload = self._build_payload(
            invocation_id=tool_context.invocation_id,
            tool_name=tool.name,
            category=category,
            raw_error=raw_error,
        )
        try:
            existing = list(tool_context.state.get("tool_recovery_events") or [])
            existing.append(payload)
            tool_context.state["tool_recovery_events"] = existing[-20:]
        except Exception:
            pass
        return payload

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        is_problem, category, raw_error = _is_soft_error_or_empty(result)
        if not is_problem:
            self._attempts.pop((tool_context.invocation_id, tool.name), None)
            return None

        payload = self._build_payload(
            invocation_id=tool_context.invocation_id,
            tool_name=tool.name,
            category=category,
            raw_error=raw_error,
        )
        try:
            existing = list(tool_context.state.get("tool_recovery_events") or [])
            existing.append(payload)
            tool_context.state["tool_recovery_events"] = existing[-20:]
        except Exception:
            pass
        return payload

    async def on_model_error_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
        error: Exception,
    ) -> LlmResponse | None:
        raw_error = f"{type(error).__name__}: {error}"
        category = classify_error(raw_error)
        payload = self._build_payload(
            invocation_id=callback_context.invocation_id,
            tool_name=f"model:{callback_context.agent_name}",
            category=category,
            raw_error=raw_error,
        )
        try:
            existing = list(callback_context.state.get("tool_recovery_events") or [])
            existing.append(payload)
            callback_context.state["tool_recovery_events"] = existing[-20:]
        except Exception:
            pass
        # Return None so ADK / Gemini HttpRetryOptions retry policy continues cleanly
        return None
