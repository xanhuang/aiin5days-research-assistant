"""Unit & HTTP tests for ADK v2 HITL Plan Approval pause, edit, resume, and cancel flows."""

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


def _build_hitl_client(tmp_path: Path) -> tuple[TestClient, ScriptedResearchLlm, ProgressStore]:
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
        enable_cloud_dlp=False,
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
    return TestClient(fastapi_app), llm, store


def test_hitl_pause_edit_and_native_adk_resume_over_ndjson(tmp_path: Path) -> None:
    client, llm, _ = _build_hitl_client(tmp_path)

    # Step 1: Launch with require_plan_approval=True -> pauses cleanly at plan_approval_gate
    r1 = client.post(
        "/research/run?stream=true",
        json={
            "report_id": "rep_hitl_001",
            "user_id": "analyst-hitl",
            "session_id": "sess-hitl-001",
            "topic": "Fundamental analysis of Alphabet Inc.",
            "depth": "standard",
            "require_plan_approval": True,
        },
    )
    assert r1.status_code == 200
    events_1 = [json.loads(line) for line in r1.text.splitlines() if line.strip()]
    assert events_1[-1]["type"] == "awaiting_approval"
    paused = events_1[-1]
    assert paused["interrupt_id"] == "approve_plan_rep_hitl_001"
    assert paused["active_nodes"] == ["plan_approval_gate"]
    assert len(paused["pending_plan"]["subtopics"]) == 3
    # Sub-topic researchers MUST NOT have run yet!
    assert llm._call_log.count("subtopic_searcher") == 0
    assert llm._call_log.count("planner") == 1

    # Step 2: User edits sub-topics + adds steering note, then resumes via mode="resume"
    edited_subtopics = paused["pending_plan"]["subtopics"][:2]
    edited_subtopics[0]["title"] = "Edited Track: Alphabet AI Margin Inflection"
    r2 = client.post(
        "/research/run?stream=true",
        json={
            "report_id": "rep_hitl_001",
            "user_id": "analyst-hitl",
            "session_id": "sess-hitl-001",
            "topic": "Fundamental analysis of Alphabet Inc.",
            "mode": "resume",
            "interrupt_id": paused["interrupt_id"],
            "resume_payload": {
                "approved": True,
                "subtopics": edited_subtopics,
                "notes": "Focus on TPU efficiency and Cloud operating leverage",
            },
        },
    )
    assert r2.status_code == 200
    events_2 = [json.loads(line) for line in r2.text.splitlines() if line.strip()]
    assert events_2[-1]["type"] == "completed"
    completed = events_2[-1]
    assert completed["report_id"] == "rep_hitl_001"
    assert completed["pdf_available"] is True
    # Planner was replayed from session (NOT re-invoked!) and ONLY the 2 user-edited subtopics ran!
    assert llm._call_log.count("planner") == 1
    assert llm._call_log.count("subtopic_searcher") == 2
    assert any(
        e["kind"] == "approval" and e["status"] == "completed"
        for e in completed["agent_events"]
    )


def test_hitl_cancel_terminates_without_running_subagents(tmp_path: Path) -> None:
    client, llm, _ = _build_hitl_client(tmp_path)

    r1 = client.post(
        "/research/run?stream=false",
        json={
            "report_id": "rep_hitl_cancel",
            "user_id": "analyst-cancel",
            "session_id": "sess-hitl-cancel",
            "topic": "Alphabet Inc.",
            "require_plan_approval": True,
        },
    )
    assert r1.status_code == 200
    paused = r1.json()
    assert paused["type"] == "awaiting_approval"

    r2 = client.post(
        "/research/run?stream=false",
        json={
            "report_id": "rep_hitl_cancel",
            "user_id": "analyst-cancel",
            "session_id": "sess-hitl-cancel",
            "topic": "Alphabet Inc.",
            "mode": "resume",
            "interrupt_id": paused["interrupt_id"],
            "resume_payload": {"approved": False, "notes": "Wrong scope"},
        },
    )
    assert r2.status_code == 200
    cancelled = r2.json()
    assert cancelled["type"] == "cancelled"
    assert cancelled["status"] == "cancelled"
    assert llm._call_log.count("subtopic_searcher") == 0


def test_hitl_cold_container_resume_fallback_completes_without_prior_session(tmp_path: Path) -> None:
    """Verify resume still succeeds cleanly if container scaled to zero and session was reset."""
    client, llm, _ = _build_hitl_client(tmp_path)

    resp = client.post(
        "/research/run?stream=false",
        json={
            "report_id": "rep_hitl_cold",
            "user_id": "analyst-cold",
            "session_id": "sess-brand-new-container",
            "topic": "Fundamental analysis of Alphabet Inc.",
            "mode": "resume",
            "interrupt_id": "approve_plan_rep_hitl_cold",
            "resume_payload": {
                "approved": True,
                "notes": "Cold container recovery resume",
                "subtopics": [
                    {
                        "id": "cloud-margins",
                        "title": "Google Cloud Margins",
                        "research_questions": ["What is Google Cloud operating margin?"],
                        "suggested_visual_type": "bar",
                        "key_metrics_to_find": ["Operating margin %"],
                    },
                    {
                        "id": "ai-capex",
                        "title": "AI CapEx Trajectory",
                        "research_questions": ["How fast is CapEx growing?"],
                        "suggested_visual_type": "line",
                        "key_metrics_to_find": ["Annual CapEx $B"],
                    },
                ],
            },
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["type"] == "completed"
    assert data["pdf_available"] is True
    assert llm._call_log.count("planner") == 0
    assert llm._call_log.count("subtopic_searcher") == 2
