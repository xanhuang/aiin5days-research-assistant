"""Unit tests for all REST API endpoints, CORS, validation, PDF delivery, and Memory Bank."""

from __future__ import annotations

import pathlib
import subprocess
import sys
from unittest.mock import MagicMock, patch

import httpx

from api.config import ApiConfig
from api.storage import GcpResearchStore, LocalResearchStore
from api.telemetry import StructuredLogger


def test_health_endpoint(api_client):
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert data["project_id"] == "example-gcp-project"
    assert data["region"] == "us-central1"
    assert data["agent_runtime_configured"] is False
    assert data["mode"] == "local"
    assert data["dlp_enabled"] is False
    assert data["pii_redaction_engine"] == "regex_fallback"
    assert "timestamp" in data
    assert "X-Trace-Id" in resp.headers

    # Alias /health also responds 200
    alias = api_client.get("/health")
    assert alias.status_code == 200


def test_cors_preflight_and_headers(api_client):
    pre = api_client.options(
        "/api/research",
        headers={"Origin": "http://localhost:5173"},
    )
    assert pre.status_code == 204
    assert pre.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert "POST" in pre.headers["Access-Control-Allow-Methods"]
    assert "traceparent" in pre.headers["Access-Control-Allow-Headers"]


def test_start_research_creates_doc_and_enqueues_task(api_client, local_store: LocalResearchStore):
    resp = api_client.post(
        "/api/research",
        json={
            "topic": "State of fusion energy commercialization in 2026",
            "user_id": "researcher-1",
            "depth": "comprehensive",
            "focus_areas": ["Tokamak vs Stellarator", "Private funding"],
        },
        headers={"traceparent": "00-11112222333344445555666677778888-1111222233334444-01"},
    )
    assert resp.status_code == 202
    data = resp.get_json()
    assert data["report_id"].startswith("rep_")
    assert len(data["report_id"]) == 16
    assert data["session_id"].startswith("sess-")
    assert "_" not in data["session_id"]
    assert data["status"] == "queued"
    assert data["trace_id"] == "11112222333344445555666677778888"

    saved = local_store.get_report(data["report_id"])
    assert saved is not None
    assert saved["status"] == "queued"
    assert saved["progress_pct"] == 5
    assert saved["active_nodes"] == []
    assert saved["review_iteration"] == 0
    assert saved["agent_events"] == []
    assert [s["id"] for s in saved["stages"]] == [
        "planning",
        "researching",
        "consolidating",
        "reviewing",
        "publishing",
    ]
    assert len(local_store.dispatched_tasks) == 1
    task_payload, tp = local_store.dispatched_tasks[0]
    assert task_payload["report_id"] == data["report_id"]
    assert task_payload["mode"] == "new"
    assert task_payload["require_plan_approval"] is True
    assert task_payload["target_version"] == 1
    assert tp.startswith("00-11112222333344445555666677778888-")


def test_hitl_approve_and_cancel_endpoints(api_client, local_store: LocalResearchStore):
    # Create report and move it into awaiting_approval state
    start = api_client.post(
        "/api/research",
        json={"topic": "Quantum computing 2026", "require_plan_approval": True},
    )
    assert start.status_code == 202
    rid = start.get_json()["report_id"]

    # Approving before awaiting_approval returns 409
    assert (
        api_client.post(f"/api/reports/{rid}/approve", json={"approved": True}).status_code == 409
    )

    local_store.update_report(
        rid,
        {
            "status": "awaiting_approval",
            "progress_pct": 26,
            "hitl_interrupt_id": f"approve_plan_{rid}",
            "pending_plan": {
                "title_idea": "Quantum Computing 2026",
                "research_angle": "Hardware & error correction benchmarks",
                "subtopics": [
                    {
                        "id": "sub_1",
                        "title": "Logical Qubits",
                        "research_questions": ["What are logical error rates?"],
                        "suggested_visual_type": "line",
                        "key_metrics_to_find": ["Logical error rate"],
                    }
                ],
            },
            "active_nodes": ["plan_approval_gate"],
        },
    )

    # Approve with edited subtopics and steering notes containing PII (should be scrubbed!)
    app_resp = api_client.post(
        f"/api/reports/{rid}/approve",
        json={
            "approved": True,
            "notes": "Focus on fault tolerance; cc analyst@example.com",
            "subtopics": [
                {
                    "id": "sub_custom",
                    "title": "Fault-Tolerant Logical Qubits",
                    "research_questions": ["Compare Willow vs neutral atom error rates"],
                }
            ],
        },
    )
    assert app_resp.status_code == 202
    app_data = app_resp.get_json()
    assert app_data["status"] == "researching"
    assert app_data["resumed"] is True

    updated = local_store.get_report(rid)
    assert updated is not None
    assert updated["status"] == "researching"
    assert updated["approval_decision"]["approved"] is True
    assert updated["approval_decision"]["edited"] is True
    assert "analyst@example.com" not in updated["approval_decision"]["notes"]
    assert "[REDACTED_EMAIL_ADDRESS]" in updated["approval_decision"]["notes"]
    assert updated["pending_plan"]["subtopics"][0]["id"] == "sub_custom"

    resume_task, _ = local_store.dispatched_tasks[-1]
    assert resume_task["mode"] == "resume"
    assert resume_task["interrupt_id"] == f"approve_plan_{rid}"
    assert resume_task["resume_payload"]["approved"] is True
    assert len(resume_task["resume_payload"]["subtopics"]) == 1

    # Test cancel path (approved: false)
    start2 = api_client.post("/api/research", json={"topic": "Test cancel"})
    rid2 = start2.get_json()["report_id"]
    local_store.update_report(
        rid2,
        {"status": "awaiting_approval", "active_nodes": ["plan_approval_gate"]},
    )
    cancel_resp = api_client.post(
        f"/api/reports/{rid2}/approve",
        json={"approved": False, "notes": "Out of scope"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.get_json() == {"report_id": rid2, "status": "cancelled"}
    cancelled = local_store.get_report(rid2)
    assert cancelled is not None
    assert cancelled["status"] == "cancelled"
    assert cancelled["active_nodes"] == []
    assert cancelled["approval_decision"]["approved"] is False

    # Validation checks
    assert api_client.post("/api/reports/rep_missing/approve", json={"approved": True}).status_code == 404
    assert api_client.post(f"/api/reports/{rid2}/approve", json={"approved": "yes"}).status_code == 400


def test_start_research_validation_errors(api_client):
    assert api_client.post("/api/research", json={}).status_code == 400
    assert api_client.post("/api/research", json={"topic": "   "}).status_code == 400
    assert (
        api_client.post("/api/research", json={"topic": "AI", "depth": "ultra"}).status_code == 400
    )
    assert (
        api_client.post("/api/research", json={"topic": "AI", "focus_areas": "bad"}).status_code
        == 400
    )


def test_list_and_get_seeded_reports(api_client):
    list_resp = api_client.get("/api/reports?user_id=default-researcher&limit=10")
    assert list_resp.status_code == 200
    payload = list_resp.get_json()
    assert payload["count"] == 2
    ids = [r["report_id"] for r in payload["reports"]]
    assert "rep_demo_alphabet01" in ids
    assert "rep_demo_singapore02" in ids
    # Ordered by created_at DESC (alphabet was created 3h ago, singapore 6h ago)
    assert ids[0] == "rep_demo_alphabet01"

    detail_resp = api_client.get("/api/reports/rep_demo_alphabet01")
    assert detail_resp.status_code == 200
    detail = detail_resp.get_json()
    assert detail["current_version"] == 2
    assert len(detail["versions"]) == 2
    assert detail["versions"][0]["version"] == 1
    assert detail["versions"][1]["version"] == 2
    assert detail["report"]["kpis"]
    assert len(detail["report"]["charts"]) == 3
    # Both sources_found and sources_count populated on subtopics
    assert all("sources_found" in st and "sources_count" in st for st in detail["subtopics"])
    # Real-time delegation fields always present on GET /api/reports/{id}
    assert detail["active_nodes"] == []
    assert detail["review_iteration"] == 1
    assert isinstance(detail["agent_events"], list) and len(detail["agent_events"]) >= 2


def test_get_specific_report_version(api_client):
    v1_resp = api_client.get("/api/reports/rep_demo_alphabet01/versions/1")
    v2_resp = api_client.get("/api/reports/rep_demo_alphabet01/versions/2")
    assert v1_resp.status_code == 200
    assert v2_resp.status_code == 200
    v1 = v1_resp.get_json()
    v2 = v2_resp.get_json()
    assert v1["report_id"] == "rep_demo_alphabet01"
    assert v1["version"] == 1
    assert v2["version"] == 2
    assert v2["amendment_prompt"] is not None
    assert len(v2["report"]["sections"]) > len(v1["report"]["sections"])

    assert api_client.get("/api/reports/rep_demo_alphabet01/versions/99").status_code == 404


def test_amend_report_lifecycle_and_conflicts(api_client, local_store: LocalResearchStore):
    resp = api_client.post(
        "/api/reports/rep_demo_singapore02/amend",
        json={"instruction": "Expand on the 1963 Merger negotiations and Goh Keng Swee's role"},
    )
    assert resp.status_code == 202
    data = resp.get_json()
    assert data["report_id"] == "rep_demo_singapore02"
    assert data["target_version"] == 2
    assert data["status"] == "queued"

    # Attempting second amend while already queued returns 409 Conflict
    conflict = api_client.post(
        "/api/reports/rep_demo_singapore02/amend",
        json={"instruction": "Another amendment"},
    )
    assert conflict.status_code == 409

    # Verify task payload sent to worker
    task_payload, _ = local_store.dispatched_tasks[-1]
    assert task_payload["mode"] == "amend"
    assert task_payload["target_version"] == 2
    assert "1963 Merger" in task_payload["amendment_instruction"]

    # Non-existent report returns 404
    assert (
        api_client.post("/api/reports/rep_missing/amend", json={"instruction": "Add data"}).status_code
        == 404
    )


def test_pdf_stream_and_url_modes(api_client):
    stream_resp = api_client.get("/api/reports/rep_demo_alphabet01/pdf?version=2&mode=stream")
    assert stream_resp.status_code == 200
    assert stream_resp.mimetype == "application/pdf"
    assert stream_resp.data.startswith(b"%PDF-1.4")
    assert b"%%EOF" in stream_resp.data
    assert 'filename="' in stream_resp.headers["Content-Disposition"]
    assert '-v2.pdf"' in stream_resp.headers["Content-Disposition"]

    url_resp = api_client.get("/api/reports/rep_demo_alphabet01/pdf?version=1&mode=url")
    assert url_resp.status_code == 200
    url_data = url_resp.get_json()
    assert "url" in url_data
    assert url_data["filename"].endswith("-v1.pdf")

    assert api_client.get("/api/reports/rep_demo_alphabet01/pdf?mode=invalid").status_code == 400
    assert api_client.get("/api/reports/rep_does_not_exist/pdf").status_code == 404


def test_delete_report(api_client):
    resp = api_client.delete("/api/reports/rep_demo_singapore02")
    assert resp.status_code == 200
    assert resp.get_json() == {"deleted": True, "report_id": "rep_demo_singapore02"}
    assert api_client.get("/api/reports/rep_demo_singapore02").status_code == 404
    assert api_client.delete("/api/reports/rep_demo_singapore02").status_code == 404


def test_memory_endpoint_local_and_vertex_fallback(api_client):
    resp = api_client.get("/api/memory?user_id=default-researcher")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["user_id"] == "default-researcher"
    assert data["source"] == "local_store"
    assert len(data["memories"]) >= 3
    assert {"id", "fact", "topic", "updated_at"}.issubset(data["memories"][0].keys())


def test_gcp_memory_bank_retrieve_and_merge():
    cfg = ApiConfig(
        project_id="example-gcp-project",
        region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        agent_runtime_resource_name="projects/example-gcp-project/locations/us-central1/reasoningEngines/999",
        agent_runtime_local_url="",
        reports_bucket_name="example-gcp-project-research-reports",
        firestore_database="(default)",
        cloud_tasks_queue="research-jobs-queue",
        worker_function_url="https://research-worker.run.app",
        worker_invoker_sa="worker-invoker@example-gcp-project.iam.gserviceaccount.com",
        cors_allow_origins="*",
        local_dev_mode=False,
        enable_cloud_trace=False,
    )
    logger = StructuredLogger("research-api", cfg.project_id)
    store = GcpResearchStore(cfg, logger)

    mock_creds = MagicMock(token="fake-access-token")
    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = {
        "retrievedMemories": [
            {
                "memory": {
                    "name": "projects/example-gcp-project/locations/us-central1/reasoningEngines/999/memories/m1",
                    "fact": "User prefers DCF tables in equity reports",
                    "topics": [{"customMemoryTopicLabel": "Valuation"}],
                    "updateTime": "2026-12-30T12:00:00Z",
                }
            },
            {
                "memory": {
                    "name": "projects/example-gcp-project/locations/us-central1/reasoningEngines/999/memories/m_str_topic",
                    "fact": "Researched Singapore independence timeline",
                    "topics": [{"managedMemoryTopic": "KEY_CONVERSATION_DETAILS"}],
                    "updateTime": "2026-12-30T12:05:00Z",
                }
            },
            {
                "memory": {
                    "name": "projects/example-gcp-project/locations/us-central1/reasoningEngines/999/memories/m_dict_topic",
                    "fact": "Prefers concise bullet summaries",
                    "topics": [{"managedMemoryTopic": {"managedTopicEnum": "USER_PREFERENCES"}}],
                    "updateTime": "2026-12-30T12:10:00Z",
                }
            },
        ]
    }
    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.post.return_value = mock_resp

    with (
        patch("google.auth.default", return_value=(mock_creds, "example-gcp-project")),
        patch.object(httpx, "Client", return_value=mock_client),
        patch.object(store, "_fetch_firestore_memories", return_value=[]),
    ):
        source, memories = store.get_memories("alice")
        assert source == "vertex_memory_bank"
        assert len(memories) == 3
        assert memories[0]["id"] == "m1"
        assert memories[0]["topic"] == "Valuation"
        assert memories[1]["id"] == "m_str_topic"
        assert memories[1]["topic"] == "KEY_CONVERSATION_DETAILS"
        assert memories[2]["id"] == "m_dict_topic"
        assert memories[2]["topic"] == "USER_PREFERENCES"
        # Verify ADK VertexAiMemoryBankService scope (app_name="app", user_id="alice") was queried first
        first_call = mock_client.post.call_args_list[0]
        assert first_call.kwargs["json"] == {"scope": {"app_name": "app", "user_id": "alice"}}

    # Also test fallback chain: app_name scope empty -> user_id-only scope empty -> GET /memories
    empty_resp = MagicMock(status_code=200)
    empty_resp.json.return_value = {"retrievedMemories": []}
    list_resp = MagicMock(status_code=200)
    list_resp.json.return_value = {
        "memories": [
            {
                "name": "projects/p/locations/l/reasoningEngines/999/memories/m2",
                "fact": "Focuses on semiconductor supply chains",
                "scope": {"app_name": "app", "user_id": "alice"},
                "updateTime": "2026-12-30T13:00:00Z",
            },
            {
                "name": "projects/p/locations/l/reasoningEngines/999/memories/m_other",
                "fact": "Other user memory",
                "scope": {"app_name": "app", "user_id": "bob"},
            },
        ]
    }
    mock_client2 = MagicMock()
    mock_client2.__enter__.return_value = mock_client2
    mock_client2.post.return_value = empty_resp
    mock_client2.get.return_value = list_resp

    with (
        patch("google.auth.default", return_value=(mock_creds, "example-gcp-project")),
        patch.object(httpx, "Client", return_value=mock_client2),
        patch.object(store, "_fetch_firestore_memories", return_value=[]),
    ):
        source2, memories2 = store.get_memories("alice")
        assert source2 == "vertex_memory_bank"
        assert [m["id"] for m in memories2] == ["m2"]
        assert mock_client2.post.call_count == 2
        assert mock_client2.post.call_args_list[0].kwargs["json"] == {
            "scope": {"app_name": "app", "user_id": "alice"}
        }
        assert mock_client2.post.call_args_list[1].kwargs["json"] == {"scope": {"user_id": "alice"}}
        assert mock_client2.get.call_count == 1


def test_functions_framework_api_entrypoint_smoke():
    """Verify Cloud Functions 2nd gen can load `api/main.py` standalone in an isolated process."""
    api_dir = pathlib.Path(__file__).resolve().parent.parent / "api"
    api_source = api_dir / "main.py"
    code = (
        "import functions_framework; "
        f"app = functions_framework.create_app(target='api', source={str(api_source)!r}); "
        "c = app.test_client(); "
        "r = c.get('/api/health'); "
        "assert r.status_code == 200 and r.get_json()['status'] == 'ok', r.data"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(api_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"stderr: {res.stderr}\nstdout: {res.stdout}"
