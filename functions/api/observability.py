"""Cloud Trace, Cloud Logging, Cloud Monitoring, and Firestore telemetry aggregation."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

try:
    from .config import ApiConfig
    from .pii_redactor import PiiRedactor
    from .storage import ResearchStore
    from .telemetry import StructuredLogger, get_local_logs, utc_now_iso
except ImportError:
    from config import ApiConfig  # type: ignore[no-redef]
    from pii_redactor import PiiRedactor  # type: ignore[no-redef]
    from storage import ResearchStore  # type: ignore[no-redef]
    from telemetry import StructuredLogger, get_local_logs, utc_now_iso  # type: ignore[no-redef]


_SERVICE_ALIASES = {
    "all": "ALL",
    "agent-runtime": "agent-runtime",
    "agent runtime": "agent-runtime",
    "reasoning_engine": "agent-runtime",
    "research-api": "research-api",
    "research api": "research-api",
    "api": "research-api",
    "research-worker": "research-worker",
    "research worker": "research-worker",
    "worker": "research-worker",
}


def normalize_service_name(raw: str | None) -> str:
    if not raw:
        return "ALL"
    return _SERVICE_ALIASES.get(raw.strip().lower(), raw.strip())


def parse_iso_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except Exception:
        return None


def _infer_span_kind(name: str, labels: dict[str, Any]) -> str:
    explicit = str(labels.get("span.kind") or labels.get("adk.span.kind") or "").lower()
    if explicit in {"agent", "llm", "tool", "node"}:
        return explicit
    low = name.lower()
    if any(k in low for k in ("llm", "gemini", "generate_content", "planner", "consolidator", "reviewer")):
        return "llm"
    if any(k in low for k in ("tool", "search", "google_search", "url_context", "worker_")):
        return "tool"
    if any(k in low for k in ("workflow", "agent", "research_workflow", "invocation")):
        return "agent"
    return "node"


def _format_cloud_log_entry(entry: Any) -> dict[str, Any] | None:
    """Convert a google.cloud.logging_v2 entry into the canonical LogEntry schema."""
    res_type = getattr(entry.resource, "type", "")
    res_labels = getattr(entry.resource, "labels", {}) or {}
    if res_type == "aiplatform.googleapis.com/ReasoningEngine":
        svc = "agent-runtime"
    else:
        svc = str(res_labels.get("service_name") or "research-api")

    payload = entry.payload
    http_req = getattr(entry, "http_request", None)
    msg = ""
    json_payload: dict[str, Any] = {}

    if isinstance(payload, dict):
        json_payload = dict(payload)
        msg = str(
            payload.get("message")
            or payload.get("msg")
            or payload.get("error")
            or ""
        ).strip()
        if not msg:
            msg = json.dumps(payload, default=str)[:300]
    elif isinstance(payload, str):
        text = payload.strip()
        if text.startswith("{") and text.endswith("}"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    json_payload = parsed
                    msg = str(
                        parsed.get("message")
                        or parsed.get("msg")
                        or parsed.get("error")
                        or text
                    ).strip()
                else:
                    msg = text
            except json.JSONDecodeError:
                msg = text
        else:
            msg = text
    elif payload is not None:
        msg = str(payload).strip()

    if not msg and isinstance(http_req, dict) and http_req:
        method = str(http_req.get("requestMethod") or "HTTP").upper()
        raw_url = str(http_req.get("requestUrl") or "/")
        parsed_url = urlsplit(raw_url)
        path = parsed_url.path or "/"
        if parsed_url.query:
            path = f"{path}?{parsed_url.query}"
        status = http_req.get("status", "")
        latency = str(http_req.get("latency") or "").strip()
        latency_part = f" ({latency})" if latency else ""
        msg = f"{method} {path} -> {status}{latency_part}".strip()
        json_payload = {"http_request": dict(http_req)}

    if not msg and not json_payload:
        return None

    raw_trace = str(
        entry.trace
        or json_payload.get("logging.googleapis.com/trace")
        or json_payload.get("trace_id")
        or ""
    )
    tid = raw_trace.rsplit("/", 1)[-1] if "/" in raw_trace else raw_trace
    ts = (
        entry.timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if entry.timestamp
        else utc_now_iso()
    )
    raw_sev = entry.severity or json_payload.get("severity") or "INFO"
    return {
        "insert_id": str(entry.insert_id or ""),
        "timestamp": ts,
        "severity": str(raw_sev).upper(),
        "service": svc,
        "trace_id": tid,
        "message": msg,
        "json_payload": json_payload,
    }


def _normalize_adk_span(raw: dict[str, Any], default_service: str = "agent-runtime") -> dict[str, Any]:
    attrs = raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {}
    name = str(raw.get("name") or "span")
    kind = str(raw.get("kind") or _infer_span_kind(name, attrs)).lower()
    if kind not in {"agent", "llm", "tool", "node"}:
        kind = "node"
    model = raw.get("model") or attrs.get("model")
    input_tokens = raw.get("input_tokens")
    if input_tokens is None:
        input_tokens = attrs.get("input_tokens")
    output_tokens = raw.get("output_tokens")
    if output_tokens is None:
        output_tokens = attrs.get("output_tokens")
    total_tokens = raw.get("total_tokens")
    if total_tokens is None:
        total_tokens = attrs.get("total_tokens")
    if total_tokens is None and (input_tokens is not None or output_tokens is not None):
        total_tokens = int(input_tokens or 0) + int(output_tokens or 0)

    return {
        "span_id": str(raw.get("span_id") or ""),
        "parent_span_id": raw.get("parent_span_id"),
        "name": name,
        "service": str(raw.get("service") or default_service),
        "kind": kind,
        "start_offset_ms": max(0, int(raw.get("start_offset_ms", 0))),
        "duration_ms": max(1, int(raw.get("duration_ms", 1))),
        "status": str(raw.get("status") or "ok"),
        "model": str(model) if model else None,
        "input_tokens": int(input_tokens) if input_tokens is not None else None,
        "output_tokens": int(output_tokens) if output_tokens is not None else None,
        "total_tokens": int(total_tokens) if total_tokens is not None else None,
        "attributes": attrs,
    }


class ObservabilityService:
    """Queries live Cloud Trace, Cloud Logging, Cloud Monitoring, and Firestore telemetry."""

    def __init__(
        self,
        config: ApiConfig,
        store: ResearchStore,
        logger: StructuredLogger,
        *,
        redactor: PiiRedactor | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.logger = logger
        self.redactor = redactor or PiiRedactor(
            project_id=config.project_id,
            enable_cloud_dlp=config.enable_cloud_dlp,
        )

    # ------------------------------------------------------------------
    # Distributed Traces (Cloud Trace API + Firestore ADK Telemetry)
    # ------------------------------------------------------------------
    def _query_cloud_trace_list(self, limit: int) -> list[dict[str, Any]]:
        if self.config.local_dev_mode:
            return []
        try:
            from google.cloud import trace_v1
            from google.protobuf.timestamp_pb2 import Timestamp

            client = trace_v1.TraceServiceClient()
            now = datetime.now(UTC)
            start_ts = Timestamp()
            start_ts.FromDatetime(now - timedelta(hours=24))
            end_ts = Timestamp()
            end_ts.FromDatetime(now)

            req = trace_v1.ListTracesRequest(
                project_id=self.config.project_id,
                view=trace_v1.ListTracesRequest.ViewType.ROOTSPAN,
                page_size=min(limit, 50),
                start_time=start_ts,
                end_time=end_ts,
            )
            results: list[dict[str, Any]] = []
            for trace_obj in client.list_traces(request=req):
                spans = list(trace_obj.spans)
                root = spans[0] if spans else None
                start_iso = utc_now_iso()
                duration_ms = 0
                service = "research-api"
                if root and root.start_time and root.end_time:
                    s_dt = root.start_time.astimezone(UTC)
                    e_dt = root.end_time.astimezone(UTC)
                    start_iso = s_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                    duration_ms = max(1, int((e_dt - s_dt).total_seconds() * 1000))
                    labels = dict(root.labels or {})
                    service = (
                        labels.get("g.co/r/cloud_run_revision/service_name")
                        or labels.get("service.name")
                        or "agent-runtime"
                    )
                results.append(
                    {
                        "trace_id": trace_obj.trace_id,
                        "report_id": None,
                        "name": root.name if root else f"Trace {trace_obj.trace_id[:8]}",
                        "report_title": root.name if root else f"Trace {trace_obj.trace_id[:8]}",
                        "topic": None,
                        "service": service,
                        "status": "ok",
                        "start_time": start_iso,
                        "duration_ms": duration_ms,
                        "span_count": len(spans),
                        "total_tokens": 0,
                        "model": self.config.gemini_model_id,
                        "source": "cloud_trace",
                    }
                )
                if len(results) >= limit:
                    break
            return results
        except Exception as exc:
            self.logger.warning("Cloud Trace list_traces failed; using Firestore telemetry", error=str(exc))
            return []

    def _query_cloud_trace_detail(self, trace_id: str) -> list[dict[str, Any]]:
        if self.config.local_dev_mode:
            return []
        try:
            from google.cloud import trace_v1

            client = trace_v1.TraceServiceClient()
            trace_obj = client.get_trace(
                request={"project_id": self.config.project_id, "trace_id": trace_id}
            )
            raw_spans = list(trace_obj.spans)
            if not raw_spans:
                return []

            valid_starts = [s.start_time.astimezone(UTC) for s in raw_spans if s.start_time]
            trace_start = min(valid_starts) if valid_starts else datetime.now(UTC)

            normalized: list[dict[str, Any]] = []
            for s in raw_spans:
                labels = dict(s.labels or {})
                s_dt = s.start_time.astimezone(UTC) if s.start_time else trace_start
                e_dt = s.end_time.astimezone(UTC) if s.end_time else s_dt
                offset_ms = max(0, int((s_dt - trace_start).total_seconds() * 1000))
                dur_ms = max(1, int((e_dt - s_dt).total_seconds() * 1000))
                parent_id = f"{s.parent_span_id:016x}" if s.parent_span_id else None
                service = (
                    labels.get("g.co/r/cloud_run_revision/service_name")
                    or labels.get("service.name")
                    or "cloud-trace"
                )
                status = "error" if labels.get("/http/status_code", "").startswith("5") or labels.get("error") else "ok"
                normalized.append(
                    {
                        "span_id": f"{s.span_id:016x}",
                        "parent_span_id": parent_id,
                        "name": s.name or "span",
                        "service": service,
                        "kind": _infer_span_kind(s.name or "", labels),
                        "start_offset_ms": offset_ms,
                        "duration_ms": dur_ms,
                        "status": status,
                        "attributes": labels,
                    }
                )
            normalized.sort(key=lambda sp: sp["start_offset_ms"])
            return normalized
        except Exception as exc:
            self.logger.warning(
                "Cloud Trace get_trace failed; falling back to Firestore spans",
                trace_id=trace_id,
                error=str(exc),
            )
            return []

    def list_traces(self, *, limit: int = 25, report_id: str | None = None) -> dict[str, Any]:
        limit = max(1, min(limit, 100))
        reports = self.store.list_all_reports_raw(limit=100)

        merged: dict[str, dict[str, Any]] = {}
        for rep in reports:
            if report_id and rep.get("report_id") != report_id:
                continue
            tel = rep.get("telemetry") or {}
            tid = str(rep.get("trace_id") or tel.get("trace_id") or "").strip()
            if not tid:
                continue
            spans = tel.get("spans") or []
            rep_status = str(rep.get("status") or "")
            if rep_status == "failed":
                status = "error"
            elif rep_status == "cancelled":
                status = "cancelled"
            elif rep_status in {"queued", "running", "researching", "awaiting_approval"}:
                status = "running"
            else:
                status = "ok"
            title_val = rep.get("title") or rep.get("topic") or rep.get("report_id")
            merged[tid] = {
                "trace_id": tid,
                "report_id": rep.get("report_id"),
                "name": title_val,
                "report_title": title_val,
                "topic": rep.get("topic"),
                "service": "agent-runtime",
                "status": status,
                "start_time": rep.get("updated_at") or rep.get("created_at") or utc_now_iso(),
                "duration_ms": int(tel.get("total_duration_ms") or rep.get("total_duration_ms") or 0),
                "span_count": len(spans),
                "total_tokens": int(tel.get("total_tokens") or rep.get("total_tokens") or 0),
                "model": tel.get("model") or self.config.gemini_model_id,
                "source": "local" if self.config.local_dev_mode else "firestore",
            }

        # Merge live Cloud Trace entries when running on GCP
        if not report_id:
            for ct in self._query_cloud_trace_list(limit=limit):
                tid = ct["trace_id"]
                if tid in merged:
                    merged[tid]["source"] = "cloud_trace+firestore"
                    merged[tid]["span_count"] = max(merged[tid]["span_count"], ct["span_count"])
                else:
                    merged[tid] = ct

        traces = sorted(
            merged.values(),
            key=lambda item: str(item.get("start_time") or ""),
            reverse=True,
        )[:limit]

        return {
            "traces": traces,
            "console_base_url": f"https://console.cloud.google.com/traces/list?project={self.config.project_id}",
        }

    def get_trace(self, trace_id: str) -> dict[str, Any] | None:
        # Locate matching Firestore report telemetry
        matched_report: dict[str, Any] | None = None
        for rep in self.store.list_all_reports_raw(limit=200):
            tel = rep.get("telemetry") or {}
            if rep.get("trace_id") == trace_id or tel.get("trace_id") == trace_id:
                matched_report = rep
                break

        cloud_spans = self._query_cloud_trace_detail(trace_id)
        adk_spans: list[dict[str, Any]] = []
        tel: dict[str, Any] = {}

        if matched_report is not None:
            tel = matched_report.get("telemetry") or {}
            adk_spans = [_normalize_adk_span(s) for s in (tel.get("spans") or [])]

        if not cloud_spans and not matched_report:
            return None

        # Merge ADK rich spans with Cloud Trace spans (deduplicate by span_id)
        spans_by_id: dict[str, dict[str, Any]] = {}
        for sp in cloud_spans:
            spans_by_id[sp["span_id"]] = sp
        for sp in adk_spans:
            sid = sp["span_id"]
            if sid in spans_by_id:
                # Enrich Cloud Trace span with ADK metadata
                existing = spans_by_id[sid]
                existing["kind"] = sp["kind"]
                existing["attributes"] = {**existing.get("attributes", {}), **sp.get("attributes", {})}
            else:
                spans_by_id[sid] = sp

        spans = sorted(
            spans_by_id.values(),
            key=lambda sp: (sp["start_offset_ms"], -sp["duration_ms"]),
        )

        max_end = max((s["start_offset_ms"] + s["duration_ms"] for s in spans), default=0)
        total_duration_ms = int(tel.get("total_duration_ms") or max_end)

        status = "ok"
        if matched_report and matched_report.get("status") == "failed":
            status = "error"
        elif any(s.get("status") == "error" for s in spans):
            status = "error"

        title_val = (
            (matched_report.get("title") or matched_report.get("topic"))
            if matched_report
            else f"Trace {trace_id[:8]}"
        )
        return {
            "trace_id": trace_id,
            "report_id": matched_report.get("report_id") if matched_report else None,
            "name": title_val,
            "report_title": title_val,
            "topic": matched_report.get("topic") if matched_report else None,
            "status": status,
            "start_time": (
                (matched_report.get("updated_at") or matched_report.get("created_at"))
                if matched_report
                else utc_now_iso()
            ),
            "duration_ms": total_duration_ms,
            "total_duration_ms": total_duration_ms,
            "total_tokens": int(tel.get("total_tokens") or (matched_report or {}).get("total_tokens") or 0),
            "total_input_tokens": int(
                tel.get("total_input_tokens") or (matched_report or {}).get("total_input_tokens") or 0
            ),
            "total_output_tokens": int(
                tel.get("total_output_tokens") or (matched_report or {}).get("total_output_tokens") or 0
            ),
            "model": tel.get("model") or self.config.gemini_model_id,
            "spans": spans,
            "console_url": f"https://console.cloud.google.com/traces/list?project={self.config.project_id}&tid={trace_id}",
        }

    # ------------------------------------------------------------------
    # Cloud Logging API + Local Structured Logs
    # ------------------------------------------------------------------
    def _query_cloud_logs(
        self,
        *,
        severity: str,
        service: str,
        q: str,
        limit: int,
        trace_id: str | None,
    ) -> list[dict[str, Any]] | None:
        if self.config.local_dev_mode:
            return None
        try:
            from google.cloud import logging_v2

            client = logging_v2.Client(project=self.config.project_id)

            resource_clauses: list[str] = []
            if service in {"ALL", "agent-runtime"}:
                resource_clauses.append('resource.type="aiplatform.googleapis.com/ReasoningEngine"')
            if service in {"ALL", "research-api"}:
                resource_clauses.append(
                    '(resource.type="cloud_run_revision" AND resource.labels.service_name="research-api")'
                )
            if service in {"ALL", "research-worker"}:
                resource_clauses.append(
                    '(resource.type="cloud_run_revision" AND resource.labels.service_name="research-worker")'
                )
            if not resource_clauses:
                resource_clauses.append(
                    '(resource.type="aiplatform.googleapis.com/ReasoningEngine" OR resource.type="cloud_run_revision")'
                )

            filters = [f"({' OR '.join(resource_clauses)})"]
            if severity != "ALL":
                filters.append(f'severity="{severity}"')
            if trace_id:
                filters.append(f'trace="projects/{self.config.project_id}/traces/{trace_id}"')
            if q:
                escaped = q.replace('"', '\\"')
                filters.append(f'"{escaped}"')

            filter_str = " AND ".join(filters)
            entries: list[dict[str, Any]] = []
            for entry in client.list_entries(
                filter_=filter_str,
                order_by=logging_v2.DESCENDING,
                max_results=limit,
            ):
                formatted = _format_cloud_log_entry(entry)
                if formatted is not None:
                    entries.append(formatted)
            return entries
        except Exception as exc:
            self.logger.warning("Cloud Logging list_entries failed; falling back to local buffer", error=str(exc))
            return None

    def list_logs(
        self,
        *,
        severity: str = "ALL",
        service: str = "ALL",
        q: str = "",
        limit: int = 100,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        sev = (severity or "ALL").strip().upper()
        svc = normalize_service_name(service)
        query = (q or "").strip()
        limit = max(1, min(limit, 200))

        cloud_logs = self._query_cloud_logs(
            severity=sev,
            service=svc,
            q=query,
            limit=limit,
            trace_id=trace_id,
        )
        if cloud_logs is not None:
            logs = cloud_logs
        else:
            combined = get_local_logs() + self.store.get_seeded_logs()
            logs = []
            q_low = query.lower()
            for item in combined:
                if sev != "ALL" and str(item.get("severity", "")).upper() != sev:
                    continue
                if svc != "ALL" and normalize_service_name(item.get("service")) != svc:
                    continue
                if trace_id and item.get("trace_id") != trace_id:
                    continue
                if q_low:
                    haystack = (
                        f"{item.get('message', '')} "
                        f"{item.get('service', '')} "
                        f"{item.get('trace_id', '')} "
                        f"{item.get('json_payload', '')}"
                    ).lower()
                    if q_low not in haystack:
                        continue
                logs.append(item)
            logs.sort(key=lambda e: str(e.get("timestamp") or ""), reverse=True)
            logs = logs[:limit]

        # Scrub all log messages & JSON payloads in a single batched Cloud DLP Table RPC
        scrubbed_raw, total_redacted, _, engine_used = self.redactor.redact_structure(logs)
        scrubbed_logs = scrubbed_raw if isinstance(scrubbed_raw, list) else logs

        logs_console = f"https://console.cloud.google.com/logs/query?project={self.config.project_id}"
        return {
            "logs": scrubbed_logs,
            "count": len(scrubbed_logs),
            "pii_redacted": True,
            "dlp_engine": engine_used,
            "pii_redaction": {
                "enabled": True,
                "engine": engine_used,
                "total_redacted": total_redacted,
            },
            "console_url": logs_console,
            "console_base_url": logs_console,
        }

    # ------------------------------------------------------------------
    # Cloud Monitoring API + Firestore Live Aggregated Metrics
    # ------------------------------------------------------------------
    def _query_cloud_monitoring_summary(self, window_hours: float) -> dict[str, Any]:
        if self.config.local_dev_mode:
            return {
                "api_request_count": 0,
                "api_p95_latency_ms": 0,
                "worker_request_count": 0,
                "worker_error_count": 0,
                "source": "local_store",
            }
        try:
            from google.cloud import monitoring_v3
            from google.protobuf.timestamp_pb2 import Timestamp

            client = monitoring_v3.MetricServiceClient()
            now = datetime.now(UTC)
            start_ts = Timestamp()
            start_ts.FromDatetime(now - timedelta(hours=window_hours))
            end_ts = Timestamp()
            end_ts.FromDatetime(now)
            interval = monitoring_v3.TimeInterval(start_time=start_ts, end_time=end_ts)

            project_name = f"projects/{self.config.project_id}"
            req_filter = (
                'metric.type="run.googleapis.com/request_count" '
                'AND resource.type="cloud_run_revision"'
            )
            api_reqs = 0
            worker_reqs = 0
            worker_errs = 0
            for ts in client.list_time_series(
                request={
                    "name": project_name,
                    "filter": req_filter,
                    "interval": interval,
                    "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
                }
            ):
                svc = ts.resource.labels.get("service_name", "")
                code_class = ts.metric.labels.get("response_code_class", "")
                total_pts = sum(int(p.value.int64_value) for p in ts.points)
                if svc == "research-api":
                    api_reqs += total_pts
                elif svc == "research-worker":
                    worker_reqs += total_pts
                    if code_class in {"4xx", "5xx"}:
                        worker_errs += total_pts

            return {
                "api_request_count": api_reqs,
                "api_p95_latency_ms": 0,
                "worker_request_count": worker_reqs,
                "worker_error_count": worker_errs,
                "source": "cloud_monitoring",
            }
        except Exception as exc:
            self.logger.warning(
                "Cloud Monitoring query unavailable; using Firestore metrics only",
                error=str(exc),
            )
            return {
                "api_request_count": 0,
                "api_p95_latency_ms": 0,
                "worker_request_count": 0,
                "worker_error_count": 0,
                "source": "firestore_only",
            }

    def get_metrics(self, *, window_hours: float = 24.0) -> dict[str, Any]:
        window_hours = max(0.5, min(float(window_hours), 720.0))
        now = datetime.now(UTC)
        cutoff = now - timedelta(hours=window_hours)

        all_reports = self.store.list_all_reports_raw(limit=500)
        window_reports: list[dict[str, Any]] = []
        for rep in all_reports:
            ts = parse_iso_timestamp(rep.get("updated_at") or rep.get("created_at"))
            if ts is None or ts >= cutoff:
                window_reports.append(rep)

        total_reports = len(window_reports)
        completed_reports = sum(1 for r in window_reports if r.get("status") == "completed")
        failed_reports = sum(1 for r in window_reports if r.get("status") == "failed")
        running_reports = sum(
            1
            for r in window_reports
            if r.get("status") in {"queued", "running", "researching", "awaiting_approval"}
        )

        terminal = completed_reports + failed_reports
        success_rate_pct = round((completed_reports / terminal) * 100.0, 1) if terminal > 0 else 100.0

        durations: list[int] = []
        total_input_tokens = 0
        total_output_tokens = 0
        total_tokens = 0
        review_iters: list[int] = []
        estimated_cost_usd = 0.0

        for r in window_reports:
            tel = r.get("telemetry") or {}
            dur = int(r.get("total_duration_ms") or tel.get("total_duration_ms") or 0)
            if dur > 0:
                durations.append(dur)
            in_tok = int(r.get("total_input_tokens") or tel.get("total_input_tokens") or 0)
            out_tok = int(r.get("total_output_tokens") or tel.get("total_output_tokens") or 0)
            tot_tok = int(r.get("total_tokens") or tel.get("total_tokens") or (in_tok + out_tok))
            total_input_tokens += in_tok
            total_output_tokens += out_tok
            total_tokens += tot_tok
            rev = int(
                r.get("review_iterations")
                or tel.get("review_iterations")
                or (r.get("review_summary") or {}).get("iterations")
                or 0
            )
            if rev > 0:
                review_iters.append(rev)
            cost = float(r.get("estimated_cost_usd") or tel.get("estimated_cost_usd") or 0.0)
            if cost == 0.0 and (in_tok or out_tok):
                cost = (in_tok / 1_000_000) * 1.25 + (out_tok / 1_000_000) * 5.0
            estimated_cost_usd += cost

        durations.sort()
        avg_duration_ms = int(sum(durations) / len(durations)) if durations else 0
        if durations:
            p95_idx = min(len(durations) - 1, max(0, math.ceil(0.95 * len(durations)) - 1))
            p95_duration_ms = int(durations[p95_idx])
        else:
            p95_duration_ms = 0

        avg_review_iterations = (
            round(sum(review_iters) / len(review_iters), 2) if review_iters else 0.0
        )

        # Build clean time-series buckets for Recharts
        if window_hours <= 1.5:
            bucket_count = 12
            label_fmt = "%H:%M"
        elif window_hours <= 48:
            bucket_count = 12
            label_fmt = "%H:%M"
        else:
            bucket_count = min(14, max(7, int(round(window_hours / 24))))
            label_fmt = "%b %d"

        bucket_span_sec = (window_hours * 3600.0) / bucket_count
        buckets: list[dict[str, Any]] = []
        for idx in range(bucket_count):
            b_start = cutoff + timedelta(seconds=idx * bucket_span_sec)
            b_end = cutoff + timedelta(seconds=(idx + 1) * bucket_span_sec)
            b_reports = []
            for r in window_reports:
                ts = parse_iso_timestamp(r.get("updated_at") or r.get("created_at"))
                if ts is not None and b_start <= ts < b_end:
                    b_reports.append(r)
                elif idx == bucket_count - 1 and ts is not None and ts >= b_end:
                    b_reports.append(r)

            b_durs = [
                int(r.get("total_duration_ms") or (r.get("telemetry") or {}).get("total_duration_ms") or 0)
                for r in b_reports
            ]
            b_durs = [d for d in b_durs if d > 0]
            b_tokens = sum(
                int(r.get("total_tokens") or (r.get("telemetry") or {}).get("total_tokens") or 0)
                for r in b_reports
            )
            b_errors = sum(1 for r in b_reports if r.get("status") == "failed")
            buckets.append(
                {
                    "bucket": b_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "label": b_start.strftime(label_fmt),
                    "reports": len(b_reports),
                    "avg_duration_ms": int(sum(b_durs) / len(b_durs)) if b_durs else 0,
                    "tokens": b_tokens,
                    "errors": b_errors,
                }
            )

        cloud_mon = self._query_cloud_monitoring_summary(window_hours)

        mon_console = f"https://console.cloud.google.com/monitoring?project={self.config.project_id}"
        return {
            "window_hours": window_hours,
            "total_reports": total_reports,
            "completed_reports": completed_reports,
            "failed_reports": failed_reports,
            "running_reports": running_reports,
            "success_rate_pct": success_rate_pct,
            "avg_duration_ms": avg_duration_ms,
            "p95_duration_ms": p95_duration_ms,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_tokens": total_tokens,
            "avg_review_iterations": avg_review_iterations,
            "estimated_cost_usd": round(estimated_cost_usd, 4),
            "cloud_monitoring": cloud_mon,
            "timeseries": buckets,
            "console_url": mon_console,
            "console_base_url": mon_console,
        }
