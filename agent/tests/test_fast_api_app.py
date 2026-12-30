"""HTTP contract tests for app/fast_api_app.py (/health and /research/run)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.agent import build_research_app
from app.config import AgentSettings
from app.fast_api_app import create_app
from app.observability import ObservabilityPlugin
from app.progress_store import ProgressStore
from tests.test_workflow_and_observability import ScriptedResearchLlm


def _build_test_client(tmp_path: Path) -> TestClient:
    cfg = AgentSettings(
        gcp_project_id="",
        gcp_region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        use_vertexai=True,
        agent_engine_id="",
        reports_bucket_name="",
        firestore_database="",
        enable_telemetry=False,
        disable_gcp_storage=True,
        local_artifacts_dir=str(tmp_path),
        max_review_iterations=2,
        max_parallel_subtopics=5,
    )
    llm = ScriptedResearchLlm(force_revise_count=0)
    store = ProgressStore(cfg)
    obs = ObservabilityPlugin(cfg)
    adk_app, _, _, _ = build_research_app(
        settings=cfg,
        model=llm,
        progress_store=store,
        observability_plugin=obs,
        include_search_tools=False,
    )
    fastapi_app = create_app(settings=cfg, adk_app=adk_app, store=store, obs_plugin=obs)
    return TestClient(fastapi_app)


def test_health_endpoint(tmp_path: Path) -> None:
    client = _build_test_client(tmp_path)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "research-agent"
    assert body["model"] == "gemini-helium"
    assert body["model_location"] == "global"
    assert body["sessions_backend"] == "in_memory"
    assert body["memory_backend"] == "in_memory"


def test_research_run_non_streaming_json(tmp_path: Path) -> None:
    client = _build_test_client(tmp_path)
    resp = client.post(
        "/research/run?stream=false",
        json={
            "report_id": "rep_http0001",
            "user_id": "default-researcher",
            "topic": "Fundamental analysis of Alphabet Inc.",
            "depth": "standard",
            "require_plan_approval": False,
        },
        headers={"traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["type"] == "completed"
    assert data["report_id"] == "rep_http0001"
    assert data["pdf_available"] is True
    assert data["report"]["title"] == "Fundamental Analysis of Alphabet Inc."
    assert len(data["report"]["charts"]) == 2
    assert data["telemetry"]["total_tokens"] > 0


def test_research_run_ndjson_streaming(tmp_path: Path) -> None:
    client = _build_test_client(tmp_path)
    resp = client.post(
        "/research/run?stream=true",
        json={
            "report_id": "rep_stream01",
            "user_id": "default-researcher",
            "topic": "Fundamental analysis of Alphabet Inc.",
            "depth": "standard",
            "require_plan_approval": False,
        },
    )
    assert resp.status_code == 200
    assert "application/x-ndjson" in resp.headers["content-type"]

    lines = [json.loads(line) for line in resp.text.splitlines() if line.strip()]
    event_types = [ev["type"] for ev in lines]
    assert event_types[0] == "started"
    assert "stage" in event_types
    assert "subtopic_update" in event_types
    assert event_types[-1] == "completed"

    subtopic_events = [ev for ev in lines if ev["type"] == "subtopic_update"]
    assert all(isinstance(ev.get("message"), str) and ev["message"] for ev in subtopic_events)
    assert all(isinstance(ev.get("active_nodes"), list) for ev in lines)
    assert all(isinstance(ev.get("review_iteration"), int) for ev in lines)
    assert all(isinstance(ev.get("agent_events"), list) for ev in lines)

    # Confirm real ADK v2 nodes appeared in active_nodes during the stream
    seen_active = {node for ev in lines for node in ev.get("active_nodes", [])}
    assert "context_loader" in seen_active
    assert "prelim_researcher" in seen_active
    assert "memory_recaller" in seen_active
    assert "planner" in seen_active
    assert any(n.startswith("subtopic:") for n in seen_active)
    assert "consolidator" in seen_active
    assert "reviewer" in seen_active
    assert "publisher" in seen_active

    completed = lines[-1]
    assert completed["report_id"] == "rep_stream01"
    assert completed["pdf_available"] is True
    assert completed["active_nodes"] == []
    assert len(completed["agent_events"]) >= 10
    assert any(
        e["from_agent"] == "planner" and e["to_agent"].startswith("subtopic:") and e["kind"] == "delegate"
        for e in completed["agent_events"]
    )
    assert len(completed["report"]["sources"]) == 4


def test_session_creation_falls_back_to_server_generated_id(tmp_path: Path, monkeypatch) -> None:
    cfg = AgentSettings(
        gcp_project_id="",
        gcp_region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        use_vertexai=True,
        agent_engine_id="",
        reports_bucket_name="",
        firestore_database="",
        enable_telemetry=False,
        disable_gcp_storage=True,
        local_artifacts_dir=str(tmp_path),
        max_review_iterations=2,
        max_parallel_subtopics=5,
    )
    llm = ScriptedResearchLlm(force_revise_count=0)
    store = ProgressStore(cfg)
    obs = ObservabilityPlugin(cfg)
    adk_app, _, _, _ = build_research_app(
        settings=cfg,
        model=llm,
        progress_store=store,
        observability_plugin=obs,
        include_search_tools=False,
    )
    fastapi_app = create_app(settings=cfg, adk_app=adk_app, store=store, obs_plugin=obs)
    session_svc = fastapi_app.state.research_runner.session_service
    real_get = session_svc.get_session
    real_create = session_svc.create_session

    async def vertex_like_get_session(*, app_name: str, user_id: str, session_id: str, **kwargs):
        if session_id in ("sess_client_123", "sess-client-123"):
            raise ValueError("Invalid Vertex AI session resource ID format")
        return await real_get(app_name=app_name, user_id=user_id, session_id=session_id, **kwargs)

    async def vertex_like_create_session(*, app_name: str, user_id: str, session_id: str | None = None, **kwargs):
        if session_id is not None:
            assert "_" not in session_id
            raise ValueError("VertexAiSessionService rejects client-specified session_id")
        return await real_create(app_name=app_name, user_id=user_id, session_id="vertex-998877", **kwargs)

    monkeypatch.setattr(session_svc, "get_session", vertex_like_get_session)
    monkeypatch.setattr(session_svc, "create_session", vertex_like_create_session)

    client = TestClient(fastapi_app)
    resp = client.post(
        "/research/run?stream=false",
        json={
            "report_id": "rep_vertexsess",
            "user_id": "default-researcher",
            "session_id": "sess_client_123",
            "topic": "Alphabet Inc.",
            "require_plan_approval": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "completed"
    assert body["session_id"] == "vertex-998877"


def test_progress_store_preserves_current_version_during_amendment(tmp_path: Path) -> None:
    cfg = AgentSettings(
        gcp_project_id="",
        gcp_region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        use_vertexai=True,
        agent_engine_id="",
        reports_bucket_name="",
        firestore_database="",
        enable_telemetry=False,
        disable_gcp_storage=True,
        local_artifacts_dir=str(tmp_path),
        max_review_iterations=2,
        max_parallel_subtopics=5,
    )
    store = ProgressStore(cfg)
    root_writes: list[dict] = []
    version_writes: list[tuple[int, dict]] = []
    store._write_doc = lambda rid, payload: root_writes.append(payload)  # type: ignore[method-assign]
    store._write_version_doc = lambda rid, ver, payload: version_writes.append((ver, payload))  # type: ignore[method-assign]

    store.init_run(
        report_id="rep_vtest",
        user_id="u1",
        session_id="s1",
        topic="Alphabet Inc.",
        depth="standard",
        focus_areas=[],
        target_version=2,
    )
    assert len(root_writes) == 1
    assert "current_version" not in root_writes[0]
    assert root_writes[0]["pending_version"] == 2

    store.fail_run(report_id="rep_vtest", error_message="transient error")
    assert root_writes[-1]["pending_version"] is None
    assert "current_version" not in root_writes[-1]

    from app.schemas import InfographicReport, ReviewSummary, RunTelemetry

    dummy_report = InfographicReport(
        title="T",
        subtitle="S",
        category="C",
        generated_date="2026-03-01",
        reading_time_minutes=3,
        executive_summary="Summary",
    )
    store.complete_run(
        report_id="rep_vtest",
        version=2,
        amendment_prompt="Add DCF",
        report=dummy_report,
        review_summary=ReviewSummary(verdict="approve", score=9.0),
        telemetry=RunTelemetry(trace_id="0" * 32, model="gemini-helium"),
        pdf_gcs_uri=None,
        pdf_local_path=None,
        pdf_available=False,
        recalled_memories=[],
    )
    assert root_writes[-1]["current_version"] == 2
    assert root_writes[-1]["pending_version"] is None
    assert len(version_writes) == 1
    assert version_writes[0][0] == 2
    assert version_writes[0][1]["report_id"] == "rep_vtest"


def test_progress_store_parallel_active_nodes_isolation_and_event_cap(tmp_path: Path) -> None:
    from app.progress_store import MAX_AGENT_EVENTS, make_agent_event

    cfg = AgentSettings(
        gcp_project_id="",
        gcp_region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        use_vertexai=True,
        agent_engine_id="",
        reports_bucket_name="",
        firestore_database="",
        enable_telemetry=False,
        disable_gcp_storage=True,
        local_artifacts_dir=str(tmp_path),
        max_review_iterations=2,
        max_parallel_subtopics=5,
    )
    store = ProgressStore(cfg)
    store.init_run(
        report_id="rep_par",
        user_id="u1",
        session_id="s1",
        topic="Parallel test",
        depth="standard",
        focus_areas=[],
    )
    store.transition_stage(
        report_id="rep_par",
        completed_stage="planning",
        next_stage="researching",
        progress_pct=25,
        message="Launching parallel tracks",
        active_nodes=["subtopic:s1", "subtopic:s2", "subtopic:s3"],
    )
    # Complete s2 first -> s1 and s3 MUST remain active (no clobbering!)
    store.update_subtopic(
        report_id="rep_par",
        subtopic_id="s2",
        title="Sub 2",
        status="completed",
        queries=["q2"],
        sources_count=5,
    )
    state = store.get_delegation_state("rep_par")
    assert state["active_nodes"] == ["subtopic:s1", "subtopic:s3"]

    # Complete s1 -> s3 MUST still remain active
    store.update_subtopic(
        report_id="rep_par",
        subtopic_id="s1",
        title="Sub 1",
        status="completed",
        queries=["q1"],
        sources_count=4,
    )
    assert store.get_delegation_state("rep_par")["active_nodes"] == ["subtopic:s3"]

    # Verify agent_events caps cleanly at latest 40 chronological entries
    extra_events = [
        make_agent_event(
            from_agent="planner",
            to_agent=f"subtopic:t{i}",
            node_id=f"subtopic:t{i}",
            kind="delegate",
            label=f"Event {i}",
            detail=f"Detail {i}",
            status="running",
        )
        for i in range(55)
    ]
    store.update_delegation(report_id="rep_par", events=extra_events, review_iteration=2)
    final_state = store.get_delegation_state("rep_par")
    assert final_state["review_iteration"] == 2
    assert len(final_state["agent_events"]) == MAX_AGENT_EVENTS
    assert final_state["agent_events"][-1]["label"] == "Event 54"
