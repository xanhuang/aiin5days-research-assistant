"""Unit tests for Observability APIs: Traces, Waterfall Spans, Logs, and Metrics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from api.config import ApiConfig
from api.observability import (
    ObservabilityService,
    _format_cloud_log_entry,
    normalize_service_name,
)
from api.storage import LocalResearchStore
from api.telemetry import StructuredLogger


def test_traces_list_and_filter_by_report_id(api_client):
    resp = api_client.get("/api/observability/traces?limit=10")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "console_base_url" in data
    assert "example-gcp-project" in data["console_base_url"]
    assert len(data["traces"]) == 2
    first = data["traces"][0]
    assert {"trace_id", "report_id", "name", "report_title", "duration_ms", "span_count", "total_tokens"}.issubset(
        first.keys()
    )

    filtered = api_client.get("/api/observability/traces?report_id=rep_demo_singapore02")
    assert filtered.status_code == 200
    f_traces = filtered.get_json()["traces"]
    assert len(f_traces) == 1
    assert f_traces[0]["report_id"] == "rep_demo_singapore02"


def test_trace_detail_waterfall(api_client):
    traces = api_client.get("/api/observability/traces").get_json()["traces"]
    tid = traces[0]["trace_id"]

    resp = api_client.get(f"/api/observability/traces/{tid}")
    assert resp.status_code == 200
    detail = resp.get_json()
    assert detail["trace_id"] == tid
    assert detail["duration_ms"] > 0
    assert detail["total_duration_ms"] == detail["duration_ms"]
    assert len(detail["spans"]) >= 10
    assert "console_url" in detail

    # Verify parallel subtopic spans exist with overlapping offsets
    sub_spans = [s for s in detail["spans"] if "subtopic_worker_" in s["name"]]
    assert len(sub_spans) == 4
    assert all(s["kind"] == "tool" for s in sub_spans)
    assert all(s["total_tokens"] and s["total_tokens"] > 0 for s in sub_spans)

    # Unknown trace returns 404
    assert api_client.get("/api/observability/traces/00000000000000000000000000000000").status_code == 404


def test_logs_filtering_by_severity_service_and_query(api_client):
    all_resp = api_client.get("/api/observability/logs?severity=ALL&service=ALL&limit=50")
    assert all_resp.status_code == 200
    all_data = all_resp.get_json()
    assert all_data["count"] >= 5
    assert "console_url" in all_data
    assert "console_base_url" in all_data

    # Filter by severity=WARNING
    warn_resp = api_client.get("/api/observability/logs?severity=WARNING")
    assert warn_resp.status_code == 200
    warns = warn_resp.get_json()["logs"]
    assert len(warns) >= 1
    assert all(entry["severity"] == "WARNING" for entry in warns)

    # Filter by friendly service display name ("Agent Runtime")
    svc_resp = api_client.get("/api/observability/logs?service=Agent%20Runtime")
    assert svc_resp.status_code == 200
    svc_logs = svc_resp.get_json()["logs"]
    assert len(svc_logs) >= 1
    assert all(entry["service"] == "agent-runtime" for entry in svc_logs)

    # Keyword query filter
    q_resp = api_client.get("/api/observability/logs?q=alphabet01")
    assert q_resp.status_code == 200
    q_logs = q_resp.get_json()["logs"]
    assert len(q_logs) >= 1
    assert all("alphabet01" in str(e).lower() for e in q_logs)


def test_metrics_aggregation_and_windows(api_client):
    for window, expected_buckets in [(1, 12), (24, 12), (168, 7)]:
        resp = api_client.get(f"/api/observability/metrics?window_hours={window}")
        assert resp.status_code == 200
        m = resp.get_json()
        assert m["window_hours"] == window
        assert len(m["timeseries"]) == expected_buckets
        assert "console_url" in m
        assert "console_base_url" in m
        if window >= 24:
            assert m["total_reports"] == 2
            assert m["completed_reports"] == 2
            assert m["failed_reports"] == 0
            assert m["success_rate_pct"] == 100.0
            assert m["avg_duration_ms"] > 0
            assert m["p95_duration_ms"] >= m["avg_duration_ms"]
            assert m["total_tokens"] == m["total_input_tokens"] + m["total_output_tokens"]
            assert m["estimated_cost_usd"] > 0

    assert api_client.get("/api/observability/metrics?window_hours=-5").status_code == 400
    assert api_client.get("/api/observability/metrics?window_hours=abc").status_code == 400


def test_cloud_trace_and_firestore_span_merge():
    cfg = ApiConfig(
        project_id="example-gcp-project",
        region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        agent_runtime_resource_name="",
        agent_runtime_local_url="",
        reports_bucket_name="b",
        firestore_database="(default)",
        cloud_tasks_queue="q",
        worker_function_url="",
        worker_invoker_sa="",
        cors_allow_origins="*",
        local_dev_mode=False,
        enable_cloud_trace=False,
    )
    store = LocalResearchStore(seed=True)
    logger = StructuredLogger("research-api", cfg.project_id)
    obs = ObservabilityService(cfg, store, logger)

    tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    mock_cloud_spans = [
        {
            "span_id": "aaaa000000000001",
            "parent_span_id": None,
            "name": "POST /api/research",
            "service": "research-api",
            "kind": "node",
            "start_offset_ms": 0,
            "duration_ms": 140,
            "status": "ok",
            "attributes": {"/http/status_code": "202"},
        }
    ]

    with patch.object(obs, "_query_cloud_trace_detail", return_value=mock_cloud_spans):
        detail = obs.get_trace(tid)
        assert detail is not None
        names = [s["name"] for s in detail["spans"]]
        assert "POST /api/research" in names
        assert "research_workflow" in names


def test_service_alias_normalization():
    assert normalize_service_name("Agent Runtime") == "agent-runtime"
    assert normalize_service_name("Research API") == "research-api"
    assert normalize_service_name("Research Worker") == "research-worker"
    assert normalize_service_name("all") == "ALL"
    assert normalize_service_name(None) == "ALL"
    assert (datetime.now(UTC) - timedelta(hours=1)) < datetime.now(UTC)


def test_format_cloud_log_entry_http_request_and_json_text_payload():
    now = datetime.now(UTC)

    # 1. Cloud Run HTTP access log (payload=None, http_request populated)
    http_entry = SimpleNamespace(
        insert_id="http1",
        timestamp=now,
        severity="INFO",
        trace="projects/example-gcp-project/traces/11112222333344445555666677778888",
        payload=None,
        http_request={
            "requestMethod": "GET",
            "requestUrl": "https://research-api.a.run.app/api/reports?limit=30",
            "status": 200,
            "latency": "0.042s",
        },
        resource=SimpleNamespace(
            type="cloud_run_revision",
            labels={"service_name": "research-api"},
        ),
    )
    formatted_http = _format_cloud_log_entry(http_entry)
    assert formatted_http is not None
    assert formatted_http["message"] == "GET /api/reports?limit=30 -> 200 (0.042s)"
    assert formatted_http["service"] == "research-api"
    assert formatted_http["trace_id"] == "11112222333344445555666677778888"
    assert formatted_http["json_payload"]["http_request"]["status"] == 200

    # 2. JSON string inside textPayload
    json_text_entry = SimpleNamespace(
        insert_id="txt1",
        timestamp=now,
        severity=None,
        trace=None,
        payload='{"severity": "WARNING", "message": "Retrying search", "report_id": "rep_1", "trace_id": "abcd1234"}',
        http_request=None,
        resource=SimpleNamespace(
            type="aiplatform.googleapis.com/ReasoningEngine",
            labels={},
        ),
    )
    formatted_txt = _format_cloud_log_entry(json_text_entry)
    assert formatted_txt is not None
    assert formatted_txt["service"] == "agent-runtime"
    assert formatted_txt["severity"] == "WARNING"
    assert formatted_txt["message"] == "Retrying search"
    assert formatted_txt["json_payload"]["report_id"] == "rep_1"
    assert formatted_txt["trace_id"] == "abcd1234"

    # 3. Empty entry with neither payload nor http_request is skipped
    empty_entry = SimpleNamespace(
        insert_id="empty1",
        timestamp=now,
        severity="INFO",
        trace=None,
        payload=None,
        http_request=None,
        resource=SimpleNamespace(type="cloud_run_revision", labels={"service_name": "research-api"}),
    )
    assert _format_cloud_log_entry(empty_entry) is None
