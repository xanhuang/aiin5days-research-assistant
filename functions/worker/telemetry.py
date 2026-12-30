"""Structured JSON logging and OpenTelemetry trace propagation for the Research Worker."""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags

try:
    from .pii_redactor import PiiRedactor
except ImportError:
    from pii_redactor import PiiRedactor  # type: ignore[no-redef]

_TRACING_INITIALIZED = False
_TRACING_LOCK = threading.Lock()

_TRACEPARENT_RE = re.compile(
    r"^(?P<version>[0-9a-f]{2})-(?P<trace_id>[0-9a-f]{32})-(?P<span_id>[0-9a-f]{16})-(?P<flags>[0-9a-f]{2})$"
)
_CLOUD_TRACE_RE = re.compile(r"^(?P<trace_id>[0-9a-f]{32})(?:/(?P<span_id>\d+))?")


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_trace_id() -> str:
    return uuid.uuid4().hex


def generate_span_id() -> str:
    return uuid.uuid4().hex[:16]


def configure_tracing(
    service_name: str,
    project_id: str,
    enable_gcp_export: bool = False,
) -> trace.Tracer:
    global _TRACING_INITIALIZED
    with _TRACING_LOCK:
        if not _TRACING_INITIALIZED:
            resource = Resource.create({"service.name": service_name})
            provider = TracerProvider(resource=resource)
            if enable_gcp_export:
                try:
                    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

                    exporter = CloudTraceSpanExporter(project_id=project_id)
                    provider.add_span_processor(BatchSpanProcessor(exporter))
                except Exception as exc:  # pragma: no cover
                    sys.stderr.write(
                        json.dumps(
                            {
                                "severity": "WARNING",
                                "service": service_name,
                                "message": f"Cloud Trace exporter disabled: {exc}",
                                "timestamp": utc_now_iso(),
                            }
                        )
                        + "\n"
                    )
            trace.set_tracer_provider(provider)
            _TRACING_INITIALIZED = True
    return trace.get_tracer(service_name)


def parse_trace_headers(headers: Mapping[str, str]) -> tuple[str | None, str | None]:
    lowered = {k.lower(): v for k, v in headers.items()}

    tp = lowered.get("traceparent", "").strip().lower()
    if tp:
        match = _TRACEPARENT_RE.match(tp)
        if match:
            tid, sid = match.group("trace_id"), match.group("span_id")
            if tid != "0" * 32 and sid != "0" * 16:
                return (tid, sid)

    gcp = lowered.get("x-cloud-trace-context", "").strip()
    if gcp:
        match = _CLOUD_TRACE_RE.match(gcp)
        if match:
            tid = match.group("trace_id").lower()
            raw_span = match.group("span_id")
            sid = f"{int(raw_span):016x}" if raw_span else generate_span_id()
            return (tid, sid)

    return (None, None)


def build_parent_context(headers: Mapping[str, str]) -> Any:
    trace_id, span_id = parse_trace_headers(headers)
    if not trace_id or not span_id:
        return None
    span_ctx = SpanContext(
        trace_id=int(trace_id, 16),
        span_id=int(span_id, 16),
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    return trace.set_span_in_context(NonRecordingSpan(span_ctx))


def current_trace_ids() -> tuple[str, str]:
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx and ctx.is_valid:
        return (f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}")
    return (generate_trace_id(), generate_span_id())


def format_traceparent(trace_id: str, span_id: str | None = None) -> str:
    sid = span_id or generate_span_id()
    return f"00-{trace_id.lower()[:32].zfill(32)}-{sid.lower()[:16].zfill(16)}-01"


def sanitize_error_message(
    exc: Exception | str,
    max_len: int = 500,
    *,
    redactor: PiiRedactor | None = None,
) -> str:
    """Strip potential bearer tokens, API keys, and PII from error strings before saving."""
    text = str(exc)
    active_redactor = redactor or PiiRedactor(enable_cloud_dlp=False)
    text = active_redactor.redact_text(text).text
    text = re.sub(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", "[REDACTED_AUTH_TOKEN]", text)
    text = re.sub(r"ya29\.[A-Za-z0-9\-._]+", "[REDACTED_AUTH_TOKEN]", text)
    text = text.strip() or "Unexpected research worker error"
    return text[:max_len]


class StructuredLogger:
    """Cloud Logging compatible JSON logger with active PII redaction for research-worker."""

    def __init__(
        self,
        service: str,
        project_id: str,
        *,
        redactor: PiiRedactor | None = None,
    ) -> None:
        self.service = service
        self.project_id = project_id
        self._redactor = redactor or PiiRedactor(project_id=project_id, enable_cloud_dlp=False)
        self._logger = logging.getLogger(service)
        if not self._logger.handlers:
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._logger.addHandler(handler)
            self._logger.setLevel(logging.INFO)
            self._logger.propagate = False

    def log(
        self,
        severity: str,
        message: str,
        *,
        trace_id: str | None = None,
        span_id: str | None = None,
        **payload: Any,
    ) -> dict[str, Any]:
        active_trace, active_span = current_trace_ids()
        tid = trace_id or active_trace
        sid = span_id or active_span
        msg_res = self._redactor.redact_text(str(message))
        raw_payload = {k: v for k, v in payload.items() if v is not None}
        clean_payload, redacted_cnt, _, _ = self._redactor.redact_structure(raw_payload)
        if not isinstance(clean_payload, dict):
            clean_payload = {}
        total_redacted = msg_res.redacted_count + redacted_cnt
        if total_redacted > 0:
            clean_payload["pii_redacted_count"] = total_redacted

        record: dict[str, Any] = {
            "severity": severity.upper(),
            "message": msg_res.text,
            "service": self.service,
            "timestamp": utc_now_iso(),
            "logging.googleapis.com/trace": f"projects/{self.project_id}/traces/{tid}",
            "logging.googleapis.com/spanId": sid,
            "logging.googleapis.com/trace_sampled": True,
            **clean_payload,
        }
        try:
            self._logger.info(json.dumps(record, default=str))
        except Exception:  # pragma: no cover
            pass
        return record

    def info(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log("INFO", message, **kwargs)

    def warning(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log("WARNING", message, **kwargs)

    def error(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log("ERROR", message, **kwargs)
