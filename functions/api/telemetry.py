"""Structured JSON logging and OpenTelemetry Cloud Trace helpers for the API function."""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
import uuid
from collections import deque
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

# Thread-safe in-memory ring buffer for local dev observability logs
_LOCAL_LOG_BUFFER: deque[dict[str, Any]] = deque(maxlen=500)
_LOCAL_LOG_LOCK = threading.Lock()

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
    """Initialize OpenTelemetry TracerProvider with optional Cloud Trace export."""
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
                except Exception as exc:  # pragma: no cover - defensive on missing creds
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
    """Extract (trace_id, parent_span_id) from W3C traceparent or X-Cloud-Trace-Context."""
    lowered = {k.lower(): v for k, v in headers.items()}

    tp = lowered.get("traceparent", "").strip().lower()
    if tp:
        match = _TRACEPARENT_RE.match(tp)
        if match:
            trace_id = match.group("trace_id")
            span_id = match.group("span_id")
            if trace_id != "0" * 32 and span_id != "0" * 16:
                return (trace_id, span_id)

    gcp_header = lowered.get("x-cloud-trace-context", "").strip()
    if gcp_header:
        match = _CLOUD_TRACE_RE.match(gcp_header)
        if match:
            trace_id = match.group("trace_id").lower()
            raw_span = match.group("span_id")
            span_hex = f"{int(raw_span):016x}" if raw_span else generate_span_id()
            return (trace_id, span_hex)

    return (None, None)


def build_parent_context(headers: Mapping[str, str]) -> Any:
    """Create an OpenTelemetry Context linked to incoming trace headers, if present."""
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
    """Return active (trace_id_hex32, span_id_hex16) or freshly generated IDs."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx and ctx.is_valid:
        return (f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}")
    return (generate_trace_id(), generate_span_id())


def format_traceparent(trace_id: str, span_id: str | None = None) -> str:
    sid = span_id or generate_span_id()
    return f"00-{trace_id.lower()[:32].zfill(32)}-{sid.lower()[:16].zfill(16)}-01"


def record_local_log(entry: dict[str, Any]) -> None:
    with _LOCAL_LOG_LOCK:
        _LOCAL_LOG_BUFFER.appendleft(entry)


def get_local_logs() -> list[dict[str, Any]]:
    with _LOCAL_LOG_LOCK:
        return list(_LOCAL_LOG_BUFFER)


def clear_local_logs() -> None:
    with _LOCAL_LOG_LOCK:
        _LOCAL_LOG_BUFFER.clear()


class StructuredLogger:
    """Emits Cloud Logging-compatible structured JSON logs with active PII scrubbing."""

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
        sev = severity.upper()
        active_trace, active_span = current_trace_ids()
        tid = trace_id or active_trace
        sid = span_id or active_span
        timestamp = utc_now_iso()

        msg_res = self._redactor.redact_text(str(message))
        raw_payload: dict[str, Any] = {k: v for k, v in payload.items() if v is not None}
        json_payload, payload_redacted, _, _ = self._redactor.redact_structure(raw_payload)
        if not isinstance(json_payload, dict):
            json_payload = {}
        total_redacted = msg_res.redacted_count + payload_redacted
        if total_redacted > 0:
            json_payload["pii_redacted_count"] = total_redacted

        record: dict[str, Any] = {
            "severity": sev,
            "message": msg_res.text,
            "service": self.service,
            "timestamp": timestamp,
            "logging.googleapis.com/trace": f"projects/{self.project_id}/traces/{tid}",
            "logging.googleapis.com/spanId": sid,
            "logging.googleapis.com/trace_sampled": True,
            **json_payload,
        }

        try:
            self._logger.info(json.dumps(record, default=str))
        except Exception:  # pragma: no cover
            pass

        entry = {
            "insert_id": f"loc_{uuid.uuid4().hex[:12]}",
            "timestamp": timestamp,
            "severity": sev,
            "service": self.service,
            "trace_id": tid,
            "message": msg_res.text,
            "json_payload": json_payload,
        }
        record_local_log(entry)
        return entry

    def info(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log("INFO", message, **kwargs)

    def warning(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log("WARNING", message, **kwargs)

    def error(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log("ERROR", message, **kwargs)
