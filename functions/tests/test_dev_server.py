"""End-to-end tests for dev_server.py local API + in-process async worker simulation."""

from __future__ import annotations

import time

from dev_server import create_dev_app


def test_dev_server_full_research_and_amendment_flow():
    flask_app, in_proc_worker = create_dev_app(
        gcp_mode=False,
        seed=True,
        step_delay_seconds=0.01,
    )
    assert in_proc_worker is not None
    flask_app.config["TESTING"] = True

    with flask_app.test_client() as client:
        # 1. Start a new research report (skipping HITL pause for fast automated flow)
        start = client.post(
            "/api/research",
            json={
                "topic": "Global semiconductor supply chain & AI accelerator competitive landscape",
                "user_id": "tester",
                "depth": "comprehensive",
                "require_plan_approval": False,
            },
        )
        assert start.status_code == 202
        report_id = start.get_json()["report_id"]

        # Wait for in-process async simulation to finish
        in_proc_worker.join_all(timeout=10.0)

        # 2. Verify completed report
        detail = client.get(f"/api/reports/{report_id}")
        assert detail.status_code == 200
        doc = detail.get_json()
        assert doc["status"] == "completed"
        assert doc["progress_pct"] == 100
        assert doc["current_version"] == 1
        assert doc["pdf_available"] is True
        assert doc["active_nodes"] == []
        assert doc["review_iteration"] == 2  # comprehensive exercises refinement loop
        kinds = {e["kind"] for e in doc["agent_events"]}
        assert {"memory", "search", "delegate", "join", "synthesize", "review", "refine", "publish"}.issubset(
            kinds
        )
        assert len(doc["agent_events"]) <= 40
        assert all(s["status"] == "completed" for s in doc["stages"])
        assert len(doc["subtopics"]) == 4
        assert all(st["sources_found"] > 0 for st in doc["subtopics"])
        assert doc["report"]["kpis"]
        assert len(doc["report"]["charts"]) >= 2

        # 3. Verify downloadable PDF binary for v1
        pdf_v1 = client.get(f"/api/reports/{report_id}/pdf?version=1")
        assert pdf_v1.status_code == 200
        assert pdf_v1.data.startswith(b"%PDF-1.4")

        # 4. Amend report -> v2
        amend = client.post(
            f"/api/reports/{report_id}/amend",
            json={"instruction": "Add HBM4 memory bandwidth bottlenecks analysis"},
        )
        assert amend.status_code == 202
        assert amend.get_json()["target_version"] == 2
        in_proc_worker.join_all(timeout=10.0)

        # 5. Verify both v1 and v2 versions exist and v2 incorporates amendment
        updated = client.get(f"/api/reports/{report_id}").get_json()
        assert updated["status"] == "completed"
        assert updated["current_version"] == 2
        assert len(updated["versions"]) == 2

        v1_doc = client.get(f"/api/reports/{report_id}/versions/1").get_json()
        v2_doc = client.get(f"/api/reports/{report_id}/versions/2").get_json()
        assert len(v2_doc["report"]["sections"]) == len(v1_doc["report"]["sections"]) + 1
        assert "HBM4" in v2_doc["report"]["sections"][-1]["heading"]

        # 6. Verify trace & memory were recorded
        traces = client.get(f"/api/observability/traces?report_id={report_id}").get_json()["traces"]
        assert len(traces) == 1
        trace_detail = client.get(f"/api/observability/traces/{traces[0]['trace_id']}").get_json()
        assert len(trace_detail["spans"]) >= 10

        mem = client.get("/api/memory?user_id=tester").get_json()
        assert len(mem["memories"]) >= 1


def test_dev_server_midflight_active_nodes_and_delegation_events():
    flask_app, in_proc_worker = create_dev_app(
        gcp_mode=False,
        seed=False,
        step_delay_seconds=0.04,
    )
    assert in_proc_worker is not None
    flask_app.config["TESTING"] = True

    seen_active_nodes: set[str] = set()
    saw_parallel_subtopics = False
    with flask_app.test_client() as client:
        start = client.post(
            "/api/research",
            json={
                "topic": "Quantum error correction 2026",
                "user_id": "tester",
                "depth": "standard",
                "require_plan_approval": False,
            },
        )
        assert start.status_code == 202
        report_id = start.get_json()["report_id"]

        for _ in range(80):
            doc = client.get(f"/api/reports/{report_id}").get_json()
            active = doc.get("active_nodes") or []
            seen_active_nodes.update(active)
            sub_active = [n for n in active if n.startswith("subtopic:")]
            if len(sub_active) >= 2:
                saw_parallel_subtopics = True
            if doc["status"] == "completed":
                break
            time.sleep(0.015)

        in_proc_worker.join_all(timeout=10.0)
        final_doc = client.get(f"/api/reports/{report_id}").get_json()
        assert final_doc["status"] == "completed"
        assert final_doc["active_nodes"] == []
        assert saw_parallel_subtopics, f"Expected >=2 parallel subtopic active_nodes, saw {seen_active_nodes}"
        assert len(final_doc["agent_events"]) >= 10


def test_dev_server_hitl_pause_edit_approve_and_cancel_flow():
    flask_app, in_proc_worker = create_dev_app(
        gcp_mode=False,
        seed=False,
        step_delay_seconds=0.01,
    )
    assert in_proc_worker is not None
    flask_app.config["TESTING"] = True

    with flask_app.test_client() as client:
        # 1. Start with default require_plan_approval=True -> pauses at awaiting_approval
        start = client.post(
            "/api/research",
            json={"topic": "Solid-state battery manufacturing 2026", "user_id": "hitl-user", "depth": "standard"},
        )
        assert start.status_code == 202
        report_id = start.get_json()["report_id"]
        in_proc_worker.join_all(timeout=10.0)

        paused = client.get(f"/api/reports/{report_id}").get_json()
        assert paused["status"] == "awaiting_approval"
        assert paused["hitl_interrupt_id"] == f"approve_plan_{report_id}"
        assert paused["active_nodes"] == ["plan_approval_gate"]
        assert paused["pending_plan"] is not None
        assert len(paused["pending_plan"]["subtopics"]) == 4

        # 2. Approve with 2 custom edited subtopics + steering note
        approve = client.post(
            f"/api/reports/{report_id}/approve",
            json={
                "approved": True,
                "notes": "Focus on Toyota & QuantumScape yield rates",
                "subtopics": [
                    {
                        "id": "sub_yield",
                        "title": "Solid-State Manufacturing Yield Rates",
                        "research_questions": ["What are 2026 pilot line yields?"],
                    },
                    {
                        "id": "sub_cost",
                        "title": "Pack Cost per kWh Comparison",
                        "research_questions": ["Compare $/kWh vs LFP and NMC"],
                    },
                ],
            },
        )
        assert approve.status_code == 202
        assert approve.get_json()["resumed"] is True
        in_proc_worker.join_all(timeout=10.0)

        completed = client.get(f"/api/reports/{report_id}").get_json()
        assert completed["status"] == "completed"
        assert completed["active_nodes"] == []
        assert [s["id"] for s in completed["subtopics"]] == ["sub_yield", "sub_cost"]
        assert completed["approval_decision"]["approved"] is True
        assert completed["approval_decision"]["edited"] is True
        assert any(e["kind"] == "approval" for e in completed["agent_events"])
        pdf = client.get(f"/api/reports/{report_id}/pdf?version=1")
        assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF-1.4")

        # 3. Cancel path
        start2 = client.post(
            "/api/research",
            json={"topic": "Cancelled research test", "user_id": "hitl-user"},
        )
        rid2 = start2.get_json()["report_id"]
        in_proc_worker.join_all(timeout=10.0)
        assert client.get(f"/api/reports/{rid2}").get_json()["status"] == "awaiting_approval"

        cancel = client.post(f"/api/reports/{rid2}/approve", json={"approved": False})
        assert cancel.status_code == 200
        assert cancel.get_json()["status"] == "cancelled"
        assert client.get(f"/api/reports/{rid2}").get_json()["status"] == "cancelled"
