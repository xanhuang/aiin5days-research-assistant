"""Unit tests for the async Research Worker Cloud Function."""

from __future__ import annotations

import copy
import json
import pathlib
import subprocess
import sys
from typing import Any

import httpx
from flask import Flask, request

from worker.agent_client import AgentRuntimeClient, AgentRuntimeError
from worker.config import WorkerConfig
from worker.main import handle_worker_request, process_research_job
from worker.telemetry import StructuredLogger, sanitize_error_message


class InMemoryWorkerStore:
    def __init__(self) -> None:
        self.reports: dict[str, dict[str, Any]] = {}
        self.versions: dict[tuple[str, int], dict[str, Any]] = {}
        self.memories: list[tuple[str, str, str]] = []
        self.update_history: list[dict[str, Any]] = []

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        doc = self.reports.get(report_id)
        return copy.deepcopy(doc) if doc is not None else None

    def get_version(self, report_id: str, version: int) -> dict[str, Any] | None:
        doc = self.versions.get((report_id, version))
        return copy.deepcopy(doc) if doc is not None else None

    def update_report(self, report_id: str, updates: dict[str, Any]) -> None:
        self.update_history.append(copy.deepcopy(updates))
        self.reports.setdefault(report_id, {"report_id": report_id}).update(copy.deepcopy(updates))

    def save_version(self, report_id: str, version: int, doc: dict[str, Any]) -> None:
        self.versions[(report_id, version)] = copy.deepcopy(doc)

    def record_memory_fallback(self, user_id: str, fact: str, topic: str) -> None:
        self.memories.append((user_id, fact, topic))


def _worker_cfg(**overrides: Any) -> WorkerConfig:
    defaults = {
        "project_id": "example-gcp-project",
        "region": "us-central1",
        "gemini_model_id": "gemini-helium",
        "gemini_model_location": "global",
        "agent_runtime_resource_name": "projects/example-gcp-project/locations/us-central1/reasoningEngines/12345",
        "agent_runtime_local_url": "",
        "agent_invocation_mode": "passthrough",
        "reports_bucket_name": "example-gcp-project-research-reports",
        "firestore_database": "(default)",
        "agent_timeout_seconds": 60.0,
        "enable_cloud_trace": False,
    }
    defaults.update(overrides)
    return WorkerConfig(**defaults)


def test_worker_url_construction():
    cfg = _worker_cfg()
    assert cfg.build_research_run_url(stream=True) == (
        "https://us-central1-aiplatform.googleapis.com/reasoningEngines/v1/"
        "projects/example-gcp-project/locations/us-central1/reasoningEngines/12345/api/research/run?stream=true"
    )
    assert cfg.build_stream_query_url() == (
        "https://us-central1-aiplatform.googleapis.com/v1/"
        "projects/example-gcp-project/locations/us-central1/reasoningEngines/12345:streamQuery"
    )

    local_cfg = _worker_cfg(agent_runtime_local_url="http://localhost:8080")
    assert local_cfg.build_research_run_url(stream=True) == "http://localhost:8080/research/run?stream=true"


def test_worker_streams_ndjson_and_publishes_report():
    cfg = _worker_cfg()
    logger = StructuredLogger("research-worker", cfg.project_id)
    store = InMemoryWorkerStore()
    store.reports["rep_abc123"] = {
        "report_id": "rep_abc123",
        "status": "queued",
        "progress_pct": 5,
        "stages": [{"id": "planning", "label": "Planning", "status": "pending"}],
    }

    captured_req: dict[str, Any] = {}

    def mock_handler(req: httpx.Request) -> httpx.Response:
        captured_req["url"] = str(req.url)
        captured_req["auth"] = req.headers.get("Authorization")
        captured_req["traceparent"] = req.headers.get("traceparent")
        captured_req["body"] = json.loads(req.content.decode("utf-8"))

        ndjson_lines = [
            json.dumps({"type": "started", "report_id": "rep_abc123"}),
            json.dumps(
                {
                    "type": "stage",
                    "stage": "researching",
                    "progress_pct": 35,
                    "message": "Launching parallel sub-topic researchers...",
                    "recalled_memories": ["Prefers tables"],
                    "active_nodes": ["subtopic:s1", "subtopic:s2"],
                    "review_iteration": 0,
                    "agent_events": [
                        {
                            "id": "evt_1",
                            "timestamp": "2026-12-30T19:30:00Z",
                            "from_agent": "planner",
                            "to_agent": "subtopic:s1",
                            "node_id": "subtopic:s1",
                            "kind": "delegate",
                            "label": "Delegate Market Size",
                            "detail": "Dispatched s1",
                            "status": "running",
                        }
                    ],
                }
            ),
            json.dumps(
                {
                    "type": "subtopic_update",
                    "progress_pct": 55,
                    "active_nodes": ["subtopic:s2"],
                    "review_iteration": 1,
                    "agent_event": {
                        "id": "evt_2",
                        "timestamp": "2026-12-30T19:30:05Z",
                        "from_agent": "subtopic:s1",
                        "to_agent": "collect_findings",
                        "node_id": "subtopic:s1",
                        "kind": "search",
                        "label": "Found 3 sources",
                        "detail": "Market size search finished",
                        "status": "completed",
                    },
                    "subtopics": [
                        {"id": "s1", "title": "Market Size", "status": "completed", "queries": ["q1"], "sources_count": 3},
                        {"id": "s2", "title": "Policy", "status": "running", "queries": ["q2"], "sources_count": 1},
                    ],
                }
            ),
            json.dumps(
                {
                    "type": "completed",
                    "report_id": "rep_abc123",
                    "session_id": "sess_1",
                    "version": 1,
                    "trace_id": "abcdef1234567890abcdef1234567890",
                    "report": {
                        "title": "Fusion Energy 2026",
                        "subtitle": "Commercialization benchmarks",
                        "category": "Energy",
                        "sources": [{"id": 1, "title": "ITER", "url": "https://iter.org", "domain": "iter.org"}],
                    },
                    "review_summary": {"verdict": "approve", "score": 9.2, "iterations": 1},
                    "telemetry": {
                        "model": "gemini-helium",
                        "total_duration_ms": 14200,
                        "total_input_tokens": 12000,
                        "total_output_tokens": 4000,
                        "total_tokens": 16000,
                    },
                    "pdf_gcs_uri": "gs://example-gcp-project-research-reports/reports/rep_abc123/v1/report.pdf",
                    "pdf_available": True,
                }
            ),
        ]
        return httpx.Response(
            200,
            headers={"Content-Type": "application/x-ndjson"},
            content=("\n".join(ndjson_lines) + "\n").encode("utf-8"),
        )

    http_client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    agent_client = AgentRuntimeClient(
        cfg,
        logger,
        http_client=http_client,
        token_provider=lambda: "mock-adc-token",
    )

    result, status = process_research_job(
        {
            "report_id": "rep_abc123",
            "user_id": "alice",
            "session_id": "sess_1",
            "topic": "Fusion energy",
            "depth": "comprehensive",
            "focus_areas": [],
            "mode": "new",
            "amendment_instruction": None,
            "target_version": 1,
        },
        config=cfg,
        store=store,
        agent_client=agent_client,
        logger=logger,
        traceparent="00-abcdef1234567890abcdef1234567890-1234567890abcdef-01",
        trace_id="abcdef1234567890abcdef1234567890",
    )

    assert status == 200
    assert result["status"] == "completed"
    assert captured_req["auth"] == "Bearer mock-adc-token"
    assert captured_req["traceparent"].startswith("00-abcdef1234567890")
    assert captured_req["body"]["report_id"] == "rep_abc123"

    saved = store.get_report("rep_abc123")
    assert saved is not None
    assert saved["status"] == "completed"
    assert saved["progress_pct"] == 100
    assert saved["title"] == "Fusion Energy 2026"
    assert saved["total_tokens"] == 16000
    assert saved["sources_count"] == 1
    assert saved["pdf_available"] is True
    assert saved["subtopics"][0]["sources_found"] == 3
    assert saved["subtopics"][0]["sources_count"] == 3
    assert saved["subtopics"][1]["sources_found"] == 1
    assert saved["active_nodes"] == []
    assert saved["review_iteration"] == 1
    assert len(saved["agent_events"]) == 2
    assert saved["agent_events"][0]["kind"] == "delegate"
    assert saved["agent_events"][1]["kind"] == "search"
    # Verify subtopic_update event without explicit message synthesized current_stage and preserved active_nodes
    subtopic_updates = [u for u in store.update_history if u.get("progress_pct") == 55]
    assert len(subtopic_updates) == 1
    assert "1/2" in subtopic_updates[0]["current_stage"]
    assert subtopic_updates[0]["active_nodes"] == ["subtopic:s2"]
    assert subtopic_updates[0]["review_iteration"] == 1

    ver = store.get_version("rep_abc123", 1)
    assert ver is not None
    assert ver["report_id"] == "rep_abc123"
    assert ver["version"] == 1
    assert len(store.memories) == 1


def test_worker_amend_passes_prior_report_and_fallback_stream_query():
    cfg = _worker_cfg()
    logger = StructuredLogger("research-worker", cfg.project_id)
    store = InMemoryWorkerStore()
    store.reports["rep_amend1"] = {
        "report_id": "rep_amend1",
        "topic": "Alphabet analysis",
        "current_version": 1,
        "report": {"title": "Alphabet v1", "sections": [{"id": "s1", "heading": "Intro"}]},
    }

    seen_urls: list[str] = []
    sent_payloads: list[dict[str, Any]] = []

    def mock_handler(req: httpx.Request) -> httpx.Response:
        seen_urls.append(str(req.url))
        body = json.loads(req.content.decode("utf-8"))
        sent_payloads.append(body)
        if "/api/research/run" in str(req.url):
            return httpx.Response(404, text="Not found")
        # Native :streamQuery fallback returns ADK Event wrapping final JSON
        final_json = json.dumps(
            {
                "type": "completed",
                "report_id": "rep_amend1",
                "version": 2,
                "report": {"title": "Alphabet v2", "sources": []},
                "pdf_available": True,
                "pdf_gcs_uri": "gs://b/reports/rep_amend1/v2/report.pdf",
            }
        )
        adk_event = json.dumps({"content": {"parts": [{"text": final_json}]}})
        return httpx.Response(200, content=(adk_event + "\n").encode("utf-8"))

    http_client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    agent_client = AgentRuntimeClient(
        cfg, logger, http_client=http_client, token_provider=lambda: "tok"
    )

    result, status = process_research_job(
        {
            "report_id": "rep_amend1",
            "user_id": "alice",
            "session_id": "sess_2",
            "topic": "Alphabet analysis",
            "depth": "standard",
            "focus_areas": [],
            "mode": "amend",
            "amendment_instruction": "Add DCF valuation",
            "target_version": 2,
        },
        config=cfg,
        store=store,
        agent_client=agent_client,
        logger=logger,
        traceparent="00-0123456789abcdef0123456789abcdef-0123456789abcdef-01",
        trace_id="0123456789abcdef0123456789abcdef",
    )
    assert status == 200
    assert result["version"] == 2
    assert any(":streamQuery" in u for u in seen_urls)
    # First request carried prior_report
    assert sent_payloads[0]["prior_report"]["title"] == "Alphabet v1"
    assert store.get_report("rep_amend1")["current_version"] == 2


def test_worker_retry_and_failure_sanitization():
    cfg = _worker_cfg()
    logger = StructuredLogger("research-worker", cfg.project_id)
    store = InMemoryWorkerStore()
    store.reports["rep_fail"] = {
        "report_id": "rep_fail",
        "status": "running",
        "stages": [
            {"id": "planning", "label": "Planning", "status": "completed"},
            {"id": "researching", "label": "Parallel Research", "status": "running"},
        ],
    }

    class FailingClient:
        def stream_research(self, *_args: Any, **_kwargs: Any):
            synthetic_tok = "".join(["ya", "29.", "secret_token_value"])
            raise AgentRuntimeError(
                f"Upstream 503 with Bearer {synthetic_tok}", retryable=True, status_code=503
            )

    payload = {
        "report_id": "rep_fail",
        "user_id": "u1",
        "session_id": "s1",
        "topic": "Test",
        "depth": "standard",
        "focus_areas": [],
        "mode": "new",
        "amendment_instruction": None,
        "target_version": 1,
    }

    # Attempt 0: transient error returns 503 so Cloud Tasks retries once
    res0, code0 = process_research_job(
        payload,
        config=cfg,
        store=store,
        agent_client=FailingClient(),  # type: ignore[arg-type]
        logger=logger,
        traceparent="00-aaaa1111222233334444555566667777-1111222233334444-01",
        trace_id="aaaa1111222233334444555566667777",
        retry_count=0,
    )
    assert code0 == 503
    assert res0["status"] == "retrying"
    assert "secret_token" not in res0["error"]

    # Attempt 1: marks failed permanently in Firestore and returns 200
    res1, code1 = process_research_job(
        payload,
        config=cfg,
        store=store,
        agent_client=FailingClient(),  # type: ignore[arg-type]
        logger=logger,
        traceparent="00-aaaa1111222233334444555566667777-1111222233334444-01",
        trace_id="aaaa1111222233334444555566667777",
        retry_count=1,
    )
    assert code1 == 200
    assert res1["status"] == "failed"
    saved = store.get_report("rep_fail")
    assert saved is not None
    assert saved["status"] == "failed"
    assert saved["active_nodes"] == []
    assert "[REDACTED_AUTH_TOKEN]" in saved["error"]
    assert saved["stages"][1]["status"] == "failed"
    assert "[REDACTED_AUTH_TOKEN]" in sanitize_error_message("Authorization: Bearer abc.def.ghi.jkl")


def test_worker_hitl_awaiting_approval_and_resume_flow():
    cfg = _worker_cfg()
    logger = StructuredLogger("research-worker", cfg.project_id)
    store = InMemoryWorkerStore()
    store.reports["rep_hitl1"] = {
        "report_id": "rep_hitl1",
        "topic": "AI datacenter power demand",
        "status": "queued",
        "progress_pct": 5,
    }

    captured_bodies: list[dict[str, Any]] = []

    def mock_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        captured_bodies.append(body)
        if body["mode"] == "new":
            lines = [
                json.dumps({"type": "started", "report_id": "rep_hitl1"}),
                json.dumps(
                    {
                        "type": "awaiting_approval",
                        "report_id": "rep_hitl1",
                        "session_id": "sess-hitl-1",
                        "interrupt_id": "approve_plan_rep_hitl1",
                        "pending_plan": {
                            "title_idea": "AI Datacenter Power Demand",
                            "research_angle": "Grid & nuclear capacity",
                            "subtopics": [{"id": "s1", "title": "Grid Demand", "research_questions": ["GW needed?"]}],
                        },
                        "active_nodes": ["plan_approval_gate"],
                        "agent_events": [
                            {
                                "id": "e1",
                                "timestamp": "2026-12-30T21:00:00Z",
                                "from_agent": "planner",
                                "to_agent": "plan_approval_gate",
                                "node_id": "plan_approval_gate",
                                "kind": "approval",
                                "label": "Awaiting Human Plan Confirmation",
                                "detail": "Contact user@example.com for details",
                                "status": "running",
                            }
                        ],
                    }
                ),
            ]
        else:
            lines = [
                json.dumps(
                    {
                        "type": "completed",
                        "report_id": "rep_hitl1",
                        "version": 1,
                        "report": {"title": "AI Datacenter Power Demand", "sources": []},
                        "pdf_available": True,
                        "pdf_gcs_uri": "gs://example-gcp-project-research-reports/reports/rep_hitl1/v1/report.pdf",
                    }
                )
            ]
        return httpx.Response(
            200,
            headers={"Content-Type": "application/x-ndjson"},
            content=("\n".join(lines) + "\n").encode("utf-8"),
        )

    http_client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    agent_client = AgentRuntimeClient(
        cfg, logger, http_client=http_client, token_provider=lambda: "tok"
    )

    # Phase 1: Pause at HITL gate
    res_pause, code_pause = process_research_job(
        {
            "report_id": "rep_hitl1",
            "user_id": "alice",
            "session_id": "sess-hitl-1",
            "topic": "AI datacenter power demand",
            "depth": "standard",
            "focus_areas": [],
            "require_plan_approval": True,
            "mode": "new",
            "amendment_instruction": None,
            "target_version": 1,
        },
        config=cfg,
        store=store,
        agent_client=agent_client,
        logger=logger,
        traceparent="00-bbbb1111222233334444555566667777-1111222233334444-01",
        trace_id="bbbb1111222233334444555566667777",
    )
    assert code_pause == 200
    assert res_pause["status"] == "awaiting_approval"
    assert res_pause["interrupt_id"] == "approve_plan_rep_hitl1"
    paused_doc = store.get_report("rep_hitl1")
    assert paused_doc is not None
    assert paused_doc["status"] == "awaiting_approval"
    assert paused_doc["active_nodes"] == ["plan_approval_gate"]
    assert paused_doc["pending_plan"]["title_idea"] == "AI Datacenter Power Demand"
    # Verify PII in agent_event detail was actively scrubbed!
    assert "user@example.com" not in paused_doc["agent_events"][0]["detail"]
    assert "[REDACTED_EMAIL_ADDRESS]" in paused_doc["agent_events"][0]["detail"]

    # Phase 2: Resume after approval
    res_done, code_done = process_research_job(
        {
            "report_id": "rep_hitl1",
            "user_id": "alice",
            "session_id": "sess-hitl-1",
            "topic": "AI datacenter power demand",
            "depth": "standard",
            "focus_areas": [],
            "require_plan_approval": True,
            "mode": "resume",
            "interrupt_id": "approve_plan_rep_hitl1",
            "resume_payload": {"approved": True, "subtopics": [{"id": "s1", "title": "Grid Demand"}]},
            "amendment_instruction": None,
            "target_version": 1,
        },
        config=cfg,
        store=store,
        agent_client=agent_client,
        logger=logger,
        traceparent="00-bbbb1111222233334444555566667777-2222222233334444-01",
        trace_id="bbbb1111222233334444555566667777",
    )
    assert code_done == 200
    assert res_done["status"] == "completed"
    assert captured_bodies[1]["mode"] == "resume"
    assert captured_bodies[1]["interrupt_id"] == "approve_plan_rep_hitl1"
    assert store.get_report("rep_hitl1")["status"] == "completed"


def test_worker_http_validation_and_functions_framework_smoke():
    flask_app = Flask(__name__)

    @flask_app.route("/", methods=["GET", "POST", "DELETE"])
    def _entry():
        return handle_worker_request(request, config=_worker_cfg(), store=InMemoryWorkerStore())

    with flask_app.test_client() as client:
        assert client.get("/").status_code == 200
        assert client.delete("/").status_code == 405
        assert client.post("/", json={}).status_code == 400
        assert client.post("/", json={"report_id": "rep_1", "mode": "new"}).status_code == 400
        assert client.post("/", json={"report_id": "rep_1", "mode": "amend"}).status_code == 400

    worker_dir = pathlib.Path(__file__).resolve().parent.parent / "worker"
    worker_source = worker_dir / "main.py"
    code = (
        "import functions_framework; "
        f"app = functions_framework.create_app(target='worker', source={str(worker_source)!r}); "
        "c = app.test_client(); "
        "r = c.get('/'); "
        "assert r.status_code == 200 and r.get_json()['service'] == 'research-worker', r.data"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(worker_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"stderr: {res.stderr}\nstdout: {res.stdout}"
