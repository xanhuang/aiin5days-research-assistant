#!/usr/bin/env python3
"""Local development server running the REST API + in-process async Research Worker.

Usage:
    cd functions
    uv run python dev_server.py                 # Local demo mode on http://127.0.0.1:8081
    uv run python dev_server.py --port 8081     # Custom port
    AGENT_RUNTIME_LOCAL_URL=http://localhost:8080 uv run python dev_server.py
                                                # Local API + real ADK container
    uv run python dev_server.py --gcp           # Live GCP mode (Firestore/GCS/Tasks/Obs)
"""

from __future__ import annotations

import argparse
import copy
import os
import threading
import time
from typing import Any

from api.config import ApiConfig
from api.demo_data import (
    build_dynamic_demo_report,
    build_minimal_pdf,
    build_realistic_trace,
    initial_stages,
)
from api.main import create_app
from api.storage import LocalResearchStore
from api.telemetry import StructuredLogger, parse_trace_headers, utc_now_iso
from worker.agent_client import AgentRuntimeClient
from worker.config import WorkerConfig
from worker.main import process_research_job
from worker.telemetry import StructuredLogger as WorkerLogger


def _make_subtopics_for_topic(topic: str, mode: str, amendment: str | None) -> list[dict[str, Any]]:
    short = topic.strip()[:48]
    if mode == "amend" and amendment:
        return [
            {
                "id": "sub_amend_1",
                "title": f"Targeted Evidence: {amendment[:42]}",
                "status": "pending",
                "queries": [f"{short} {amendment[:35]}", f"{short} latest data"],
                "sources_count": 0,
                "sources_found": 0,
                "summary": "",
                "duration_ms": 0,
            },
            {
                "id": "sub_amend_2",
                "title": "Cross-Checking Prior Report Metrics & Citations",
                "status": "pending",
                "queries": [f"{short} benchmark verification", f"{short} valuation sensitivity"],
                "sources_count": 0,
                "sources_found": 0,
                "summary": "",
                "duration_ms": 0,
            },
        ]
    return [
        {
            "id": "sub_1",
            "title": f"Core Quantitative Drivers — {short}",
            "status": "pending",
            "queries": [f"{short} key metrics statistics", f"{short} growth trajectory"],
            "sources_count": 0,
            "sources_found": 0,
            "summary": "",
            "duration_ms": 0,
        },
        {
            "id": "sub_2",
            "title": "Historical Evolution & Key Milestones",
            "status": "pending",
            "queries": [f"{short} timeline milestones", f"{short} pivotal turning points"],
            "sources_count": 0,
            "sources_found": 0,
            "summary": "",
            "duration_ms": 0,
        },
        {
            "id": "sub_3",
            "title": "Competitive Landscape & Benchmarks",
            "status": "pending",
            "queries": [f"{short} peer comparison benchmarks", f"{short} market leaders"],
            "sources_count": 0,
            "sources_found": 0,
            "summary": "",
            "duration_ms": 0,
        },
        {
            "id": "sub_4",
            "title": "Strategic Risks, Policy & Outlook",
            "status": "pending",
            "queries": [f"{short} regulatory risks challenges", f"{short} 2026 forecast"],
            "sources_count": 0,
            "sources_found": 0,
            "summary": "",
            "duration_ms": 0,
        },
    ]


def _build_pending_plan(topic: str, depth: str, subtopics: list[dict[str, Any]]) -> dict[str, Any]:
    visual_types = ["bar", "timeline", "line", "table"]
    plan_subtopics = []
    for idx, st in enumerate(subtopics):
        plan_subtopics.append(
            {
                "id": st["id"],
                "title": st["title"],
                "research_questions": [
                    f"What empirical evidence and metrics anchor {st['title']}?",
                    f"How have leading benchmarks evolved for {topic.strip()[:50]}?",
                ],
                "suggested_visual_type": visual_types[idx % len(visual_types)],
                "key_metrics_to_find": [
                    "YoY growth rate (%)",
                    "Market share & benchmark delta",
                ],
            }
        )
    return {
        "title_idea": f"Deep Research Report: {topic.strip()[:80]}",
        "research_angle": (
            f"Multi-angle {depth} synthesis examining quantitative drivers, historical inflection points, "
            f"competitive positioning, and strategic risks for {topic.strip()[:100]}."
        ),
        "category": "Deep Research",
        "subtopics": plan_subtopics,
    }


def _subtopics_from_plan(plan_subtopics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for idx, st in enumerate(plan_subtopics):
        title = str(st.get("title") or f"Sub-Topic {idx + 1}").strip()
        qs = [str(q) for q in (st.get("research_questions") or []) if str(q).strip()]
        if not qs:
            qs = [f"{title[:48]} latest metrics", f"{title[:48]} benchmarks"]
        converted.append(
            {
                "id": str(st.get("id") or f"sub_{idx + 1}"),
                "title": title,
                "status": "pending",
                "queries": qs[:3],
                "sources_count": 0,
                "sources_found": 0,
                "summary": "",
                "duration_ms": 0,
            }
        )
    return converted


class _LocalWorkerStoreAdapter:
    """Adapts LocalResearchStore to the WorkerStore protocol for live local ADK runs."""

    def __init__(self, store: LocalResearchStore) -> None:
        self._store = store

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        return self._store.get_report(report_id)

    def get_version(self, report_id: str, version: int) -> dict[str, Any] | None:
        return self._store.get_version(report_id, version)

    def update_report(self, report_id: str, updates: dict[str, Any]) -> None:
        self._store.update_report(report_id, updates)

    def save_version(self, report_id: str, version: int, doc: dict[str, Any]) -> None:
        report_obj = doc.get("report")
        if isinstance(report_obj, dict) and not self._store.get_pdf_bytes(report_id, version):
            pdf_bytes = build_minimal_pdf(report_obj, version=version)
            uri = self._store.save_pdf_bytes(report_id, version, pdf_bytes)
            doc = {**doc, "pdf_available": True, "pdf_gcs_uri": doc.get("pdf_gcs_uri") or uri}
            self._store.update_report(
                report_id,
                {"pdf_available": True, "pdf_gcs_uri": doc["pdf_gcs_uri"]},
            )
        self._store.save_version(report_id, version, doc)

    def record_memory_fallback(self, user_id: str, fact: str, topic: str) -> None:
        self._store.add_memory(user_id, fact, topic=topic)


class LocalInProcessWorker:
    """Executes research tasks asynchronously in background threads during local development."""

    def __init__(
        self,
        store: LocalResearchStore,
        api_config: ApiConfig,
        *,
        step_delay_seconds: float | None = None,
    ) -> None:
        self.store = store
        self.api_config = api_config
        self.step_delay = (
            step_delay_seconds
            if step_delay_seconds is not None
            else float(os.getenv("DEMO_STEP_DELAY", "0.85"))
        )
        self.worker_logger = StructuredLogger("research-worker", api_config.project_id)
        self.agent_logger = StructuredLogger("agent-runtime", api_config.project_id)
        self._threads: list[threading.Thread] = []

    def dispatch(self, payload: dict[str, Any], traceparent: str) -> None:
        thread = threading.Thread(
            target=self._run_safe,
            args=(payload, traceparent),
            daemon=True,
            name=f"worker-{payload.get('report_id', 'job')}",
        )
        self._threads.append(thread)
        thread.start()

    def join_all(self, timeout: float = 15.0) -> None:
        for t in list(self._threads):
            t.join(timeout=timeout)

    def _run_safe(self, payload: dict[str, Any], traceparent: str) -> None:
        if self.api_config.agent_runtime_local_url:
            self._run_against_local_adk(payload, traceparent)
        else:
            self._run_demo_simulation(payload, traceparent)

    def _run_against_local_adk(self, payload: dict[str, Any], traceparent: str) -> None:
        worker_cfg = WorkerConfig.from_env()
        w_logger = WorkerLogger("research-worker", worker_cfg.project_id)
        trace_id, _ = parse_trace_headers({"traceparent": traceparent})
        tid = trace_id or "0" * 32
        adapter = _LocalWorkerStoreAdapter(self.store)
        client = AgentRuntimeClient(worker_cfg, w_logger)
        process_research_job(
            payload,
            config=worker_cfg,
            store=adapter,
            agent_client=client,
            logger=w_logger,
            traceparent=traceparent,
            trace_id=tid,
        )

    def _run_demo_simulation(self, payload: dict[str, Any], traceparent: str) -> None:
        report_id = payload["report_id"]
        user_id = payload.get("user_id", "default-researcher")
        topic = payload.get("topic", "")
        depth = payload.get("depth", "standard")
        focus_areas = payload.get("focus_areas") or []
        mode = payload.get("mode", "new")
        amendment = payload.get("amendment_instruction")
        target_version = int(payload.get("target_version", 1))
        require_plan_approval = bool(payload.get("require_plan_approval", mode == "new"))
        resume_payload = payload.get("resume_payload") if isinstance(payload.get("resume_payload"), dict) else None
        trace_id, _ = parse_trace_headers({"traceparent": traceparent})
        tid = trace_id or "a" * 32
        started_mono = time.monotonic()

        try:
            existing = self.store.get_report(report_id) or {}
            prior_report = existing.get("report") if mode == "amend" else None
            _, memories = self.store.get_memories(user_id)
            recalled = [m["fact"] for m in memories[:3]]

            stages = (
                copy.deepcopy(existing.get("stages"))
                if mode == "resume" and isinstance(existing.get("stages"), list) and len(existing["stages"]) == 5
                else initial_stages()
            )
            agent_events: list[dict[str, Any]] = (
                copy.deepcopy(existing.get("agent_events") or [])
                if mode == "resume"
                else []
            )
            evt_seq = len(agent_events)

            def _push_event(
                *,
                from_agent: str,
                to_agent: str,
                node_id: str,
                kind: str,
                label: str,
                detail: str,
                status: str = "running",
            ) -> None:
                nonlocal evt_seq
                evt_seq += 1
                agent_events.append(
                    {
                        "id": f"evt_{report_id[-6:]}_{evt_seq:02d}",
                        "timestamp": utc_now_iso(),
                        "from_agent": from_agent,
                        "to_agent": to_agent,
                        "node_id": node_id,
                        "kind": kind,
                        "label": label,
                        "detail": detail,
                        "status": status,
                    }
                )
                if len(agent_events) > 40:
                    del agent_events[:-40]

            self.worker_logger.info(
                "Local worker picked up research task",
                trace_id=tid,
                report_id=report_id,
                mode=mode,
                target_version=target_version,
                require_plan_approval=require_plan_approval,
            )

            if mode == "resume":
                # Pick up approved / user-edited subtopics from resume_payload or saved pending_plan
                plan_subs = (
                    (resume_payload or {}).get("subtopics")
                    or ((existing.get("pending_plan") or {}).get("subtopics"))
                    or []
                )
                subtopics = (
                    _subtopics_from_plan(plan_subs)
                    if plan_subs
                    else _make_subtopics_for_topic(topic, "new", None)
                )
                stages[0]["status"] = "completed"
                stages[0]["completed_at"] = stages[0].get("completed_at") or utc_now_iso()
                stages[0]["duration_ms"] = stages[0].get("duration_ms") or 2180
                resume_notes = str((resume_payload or {}).get("notes") or "").strip()
                if resume_notes and resume_notes not in focus_areas:
                    focus_areas = [*focus_areas, resume_notes]
            else:
                subtopics = _make_subtopics_for_topic(topic, mode, amendment)

                # Stage 1a: Context Loader -> fan out to Prelim Search + Memory Bank
                stages[0]["status"] = "running"
                stages[0]["started_at"] = utc_now_iso()
                stages[0]["detail"] = "Loading context, recalling Memory Bank & running preliminary search"
                _push_event(
                    from_agent="context_loader",
                    to_agent="memory_recaller",
                    node_id="memory_recaller",
                    kind="memory",
                    label="Recall Long-Term Preferences",
                    detail=f"Querying Memory Bank for researcher '{user_id}'",
                    status="running",
                )
                _push_event(
                    from_agent="context_loader",
                    to_agent="prelim_researcher",
                    node_id="prelim_researcher",
                    kind="search",
                    label="Preliminary Grounded Search",
                    detail=f"Running initial google_search queries for '{topic[:60]}'",
                    status="running",
                )
                self.store.update_report(
                    report_id,
                    {
                        "status": "running",
                        "progress_pct": 12,
                        "current_stage": "Recalling Memory Bank & running preliminary search...",
                        "stages": copy.deepcopy(stages),
                        "recalled_memories": recalled,
                        "active_nodes": ["prelim_researcher", "memory_recaller"],
                        "review_iteration": 0,
                        "agent_events": copy.deepcopy(agent_events),
                        "updated_at": utc_now_iso(),
                    },
                )
                time.sleep(max(0.02, self.step_delay * 0.7))

                _push_event(
                    from_agent="memory_recaller",
                    to_agent="planner",
                    node_id="memory_recaller",
                    kind="memory",
                    label=f"Loaded {len(recalled)} Preferences",
                    detail="Injected researcher formatting & citation preferences into planner",
                    status="completed",
                )
                _push_event(
                    from_agent="prelim_researcher",
                    to_agent="planner",
                    node_id="prelim_researcher",
                    kind="join",
                    label="Initial Context Joined",
                    detail="Merged preliminary grounding sources with recalled user preferences",
                    status="completed",
                )

                # Stage 1b: Planner / Orchestrator
                stages[0]["detail"] = f"Planner decomposing topic into {len(subtopics)} parallel tracks"
                _push_event(
                    from_agent="initial_context_join",
                    to_agent="planner",
                    node_id="planner",
                    kind="delegate",
                    label="Orchestrator Planning Sub-Topics",
                    detail=f"Decomposing '{topic[:60]}' into {len(subtopics)} non-overlapping sub-agents",
                    status="running",
                )
                self.store.update_report(
                    report_id,
                    {
                        "progress_pct": 20,
                        "current_stage": "Orchestrator planning parallel sub-topics...",
                        "stages": copy.deepcopy(stages),
                        "active_nodes": ["planner"],
                        "agent_events": copy.deepcopy(agent_events),
                        "updated_at": utc_now_iso(),
                    },
                )
                self.agent_logger.info(
                    "ADK planner decomposed topic into parallel sub-topics",
                    trace_id=tid,
                    report_id=report_id,
                    subtopics_count=len(subtopics),
                    memories_recalled=len(recalled),
                )
                time.sleep(max(0.02, self.step_delay * 0.8))

                stages[0]["status"] = "completed"
                stages[0]["completed_at"] = utc_now_iso()
                stages[0]["duration_ms"] = 2180

                # HITL Plan Approval Gate: pause if require_plan_approval=True on new research
                if mode == "new" and require_plan_approval:
                    pending_plan = _build_pending_plan(topic, depth, subtopics)
                    interrupt_id = f"approve_plan_{report_id}"
                    _push_event(
                        from_agent="planner",
                        to_agent="plan_approval_gate",
                        node_id="plan_approval_gate",
                        kind="approval",
                        label="Awaiting Human Plan Confirmation",
                        detail=f"Proposed {len(subtopics)} parallel research tracks — review, edit, or approve to launch sub-agents",
                        status="running",
                    )
                    self.store.update_report(
                        report_id,
                        {
                            "status": "awaiting_approval",
                            "progress_pct": 26,
                            "current_stage": "Awaiting human plan confirmation...",
                            "stages": copy.deepcopy(stages),
                            "hitl_interrupt_id": interrupt_id,
                            "pending_plan": pending_plan,
                            "active_nodes": ["plan_approval_gate"],
                            "agent_events": copy.deepcopy(agent_events),
                            "updated_at": utc_now_iso(),
                        },
                    )
                    self.agent_logger.info(
                        "Paused research at HITL plan approval gate",
                        trace_id=tid,
                        report_id=report_id,
                        interrupt_id=interrupt_id,
                        subtopics_count=len(subtopics),
                    )
                    return

            # Stage 2: Parallel Research — Planner delegates to all sub-topic agents
            stages[1]["status"] = "running"
            stages[1]["started_at"] = utc_now_iso()
            stages[1]["detail"] = f"Running {len(subtopics)} parallel grounded search agents"
            active_sub_nodes: list[str] = []
            for st in subtopics:
                st["status"] = "running"
                sub_node_id = f"subtopic:{st['id']}"
                active_sub_nodes.append(sub_node_id)
                _push_event(
                    from_agent="planner",
                    to_agent=sub_node_id,
                    node_id=sub_node_id,
                    kind="delegate",
                    label=f"Delegate: {st['title'][:36]}",
                    detail=f"Dispatched parallel worker with {len(st['queries'])} search queries",
                    status="running",
                )
            self.store.update_report(
                report_id,
                {
                    "progress_pct": 32,
                    "current_stage": f"Orchestrator delegated {len(subtopics)} parallel sub-agents...",
                    "stages": copy.deepcopy(stages),
                    "subtopics": copy.deepcopy(subtopics),
                    "active_nodes": list(active_sub_nodes),
                    "agent_events": copy.deepcopy(agent_events),
                    "updated_at": utc_now_iso(),
                },
            )
            time.sleep(self.step_delay)

            # Complete first half of sub-topics while siblings keep running
            mid = max(1, len(subtopics) // 2)
            for idx in range(mid):
                found = 3 + (idx % 2)
                subtopics[idx]["status"] = "completed"
                subtopics[idx]["sources_count"] = found
                subtopics[idx]["sources_found"] = found
                subtopics[idx]["duration_ms"] = 4100 + idx * 550
                subtopics[idx]["summary"] = "Gathered grounded quantitative benchmarks and citations."
                sub_node_id = f"subtopic:{subtopics[idx]['id']}"
                if sub_node_id in active_sub_nodes:
                    active_sub_nodes.remove(sub_node_id)
                _push_event(
                    from_agent=sub_node_id,
                    to_agent="collect_findings",
                    node_id=sub_node_id,
                    kind="search",
                    label=f"Gathered {found} Grounded Sources",
                    detail=f"{subtopics[idx]['title'][:44]} ({len(subtopics[idx]['queries'])} queries)",
                    status="completed",
                )
            self.store.update_report(
                report_id,
                {
                    "progress_pct": 52,
                    "current_stage": f"Parallel researchers synthesizing sources ({mid}/{len(subtopics)} complete)...",
                    "subtopics": copy.deepcopy(subtopics),
                    "active_nodes": list(active_sub_nodes),
                    "agent_events": copy.deepcopy(agent_events),
                    "updated_at": utc_now_iso(),
                },
            )
            time.sleep(self.step_delay)

            # Complete remaining sub-topics -> JoinNode (collect_findings)
            for idx in range(mid, len(subtopics)):
                found = 2 + (idx % 3)
                subtopics[idx]["status"] = "completed"
                subtopics[idx]["sources_count"] = found
                subtopics[idx]["sources_found"] = found
                subtopics[idx]["duration_ms"] = 4850 + idx * 420
                subtopics[idx]["summary"] = "Verified primary filings, timeline dates, and risk factors."
                sub_node_id = f"subtopic:{subtopics[idx]['id']}"
                _push_event(
                    from_agent=sub_node_id,
                    to_agent="collect_findings",
                    node_id=sub_node_id,
                    kind="search",
                    label=f"Gathered {found} Grounded Sources",
                    detail=f"{subtopics[idx]['title'][:44]} ({len(subtopics[idx]['queries'])} queries)",
                    status="completed",
                )
            stages[1]["status"] = "completed"
            stages[1]["completed_at"] = utc_now_iso()
            stages[1]["duration_ms"] = 6120

            total_sources_found = sum(int(st.get("sources_found") or 0) for st in subtopics)
            _push_event(
                from_agent="collect_findings",
                to_agent="consolidator",
                node_id="collect_findings",
                kind="join",
                label="JoinNode Aggregated Findings",
                detail=f"Deduplicated & numbered {total_sources_found} citations across {len(subtopics)} tracks",
                status="completed",
            )

            # Stage 3: Consolidation
            stages[2]["status"] = "running"
            stages[2]["started_at"] = utc_now_iso()
            stages[2]["detail"] = "Synthesizing KPIs, Recharts charts, tables & citations"
            _push_event(
                from_agent="collect_findings",
                to_agent="consolidator",
                node_id="consolidator",
                kind="synthesize",
                label="Synthesizing InfographicReport",
                detail="Generating KPIs, quantitative chart datasets, timeline & deep-dive markdown",
                status="running",
            )
            self.store.update_report(
                report_id,
                {
                    "progress_pct": 70,
                    "current_stage": "Consolidating infographic report & charts...",
                    "stages": copy.deepcopy(stages),
                    "subtopics": copy.deepcopy(subtopics),
                    "active_nodes": ["consolidator"],
                    "agent_events": copy.deepcopy(agent_events),
                    "updated_at": utc_now_iso(),
                },
            )
            time.sleep(self.step_delay)

            stages[2]["status"] = "completed"
            stages[2]["completed_at"] = utc_now_iso()
            stages[2]["duration_ms"] = 3740
            _push_event(
                from_agent="consolidator",
                to_agent="reviewer",
                node_id="consolidator",
                kind="synthesize",
                label="Draft Report Ready",
                detail="Handing complete InfographicReport draft to Holistic Reviewer",
                status="completed",
            )

            # Stage 4: Holistic Review (with 1 refinement loop in comprehensive depth)
            stages[3]["status"] = "running"
            stages[3]["started_at"] = utc_now_iso()
            stages[3]["detail"] = "Evaluating factual grounding, visual richness & coverage"
            review_iter = 1
            _push_event(
                from_agent="consolidator",
                to_agent="reviewer",
                node_id="reviewer",
                kind="review",
                label="Holistic Quality Review (Pass 1)",
                detail="Auditing factual grounding, chart coverage & citation density",
                status="running",
            )
            self.store.update_report(
                report_id,
                {
                    "progress_pct": 82,
                    "current_stage": "Running holistic quality review (pass 1)...",
                    "stages": copy.deepcopy(stages),
                    "active_nodes": ["reviewer"],
                    "review_iteration": review_iter,
                    "agent_events": copy.deepcopy(agent_events),
                    "updated_at": utc_now_iso(),
                },
            )
            time.sleep(max(0.02, self.step_delay * 0.7))

            if depth == "comprehensive":
                _push_event(
                    from_agent="reviewer",
                    to_agent="refiner",
                    node_id="refiner",
                    kind="refine",
                    label="Targeted Refinement Search",
                    detail="Reviewer requested deeper benchmark verification before final approval",
                    status="running",
                )
                self.store.update_report(
                    report_id,
                    {
                        "progress_pct": 86,
                        "current_stage": "Refiner running targeted follow-up searches...",
                        "active_nodes": ["refiner"],
                        "review_iteration": review_iter,
                        "agent_events": copy.deepcopy(agent_events),
                        "updated_at": utc_now_iso(),
                    },
                )
                time.sleep(max(0.02, self.step_delay * 0.6))
                _push_event(
                    from_agent="refiner",
                    to_agent="consolidator",
                    node_id="refiner",
                    kind="refine",
                    label="Refinement Complete",
                    detail="Merged targeted verification data and updated draft citations",
                    status="completed",
                )
                review_iter = 2
                _push_event(
                    from_agent="consolidator",
                    to_agent="reviewer",
                    node_id="reviewer",
                    kind="review",
                    label="Holistic Quality Review (Pass 2)",
                    detail="Re-scoring refined report against quality rubric",
                    status="running",
                )
                self.store.update_report(
                    report_id,
                    {
                        "progress_pct": 90,
                        "current_stage": "Holistic reviewer verifying refined report...",
                        "active_nodes": ["reviewer"],
                        "review_iteration": review_iter,
                        "agent_events": copy.deepcopy(agent_events),
                        "updated_at": utc_now_iso(),
                    },
                )
                time.sleep(max(0.02, self.step_delay * 0.5))

            stages[3]["status"] = "completed"
            stages[3]["completed_at"] = utc_now_iso()
            stages[3]["duration_ms"] = 1940
            stages[3]["detail"] = "Approved with 9.3/10 quality score"
            _push_event(
                from_agent="reviewer",
                to_agent="publisher",
                node_id="reviewer",
                kind="review",
                label="Approved (9.3/10)",
                detail="Routing approved report to Publisher for PDF generation & archival",
                status="completed",
            )

            # Stage 5: PDF & Publishing
            stages[4]["status"] = "running"
            stages[4]["started_at"] = utc_now_iso()
            stages[4]["detail"] = "Rendering infographic PDF & publishing version"
            _push_event(
                from_agent="reviewer",
                to_agent="publisher",
                node_id="publisher",
                kind="publish",
                label=f"Publishing Report v{target_version} & PDF",
                detail="Rendering editorial PDF, uploading artifact & updating Memory Bank",
                status="running",
            )
            self.store.update_report(
                report_id,
                {
                    "progress_pct": 94,
                    "current_stage": "Generating PDF & publishing...",
                    "stages": copy.deepcopy(stages),
                    "active_nodes": ["publisher"],
                    "review_iteration": review_iter,
                    "agent_events": copy.deepcopy(agent_events),
                    "updated_at": utc_now_iso(),
                },
            )
            time.sleep(max(0.02, self.step_delay * 0.6))

            report_obj = build_dynamic_demo_report(
                topic=topic,
                depth=depth,
                focus_areas=focus_areas,
                prior_report=prior_report,
                amendment_instruction=amendment,
                version=target_version,
            )
            pdf_bytes = build_minimal_pdf(report_obj, version=target_version)
            pdf_uri = self.store.save_pdf_bytes(report_id, target_version, pdf_bytes)

            stages[4]["status"] = "completed"
            stages[4]["completed_at"] = utc_now_iso()
            stages[4]["duration_ms"] = 1480
            _push_event(
                from_agent="publisher",
                to_agent="memory_bank",
                node_id="publisher",
                kind="publish",
                label=f"Published v{target_version} InfographicReport",
                detail=f"PDF ready ({len(pdf_bytes):,} bytes) with {len(report_obj.get('sources') or [])} verified sources",
                status="completed",
            )

            sim_duration_ms = max(15460, int((time.monotonic() - started_mono) * 1000))
            in_tokens = 23400 if depth == "comprehensive" else 17800
            out_tokens = 8900 if depth == "comprehensive" else 6400
            telemetry = build_realistic_trace(
                trace_id=tid,
                report_id=report_id,
                model=self.api_config.gemini_model_id,
                total_duration_ms=sim_duration_ms,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                review_iterations=review_iter,
            )
            review_summary = {
                "verdict": "approve",
                "score": 9.3,
                "iterations": review_iter,
                "strengths": [
                    "Well-structured KPIs, interactive charts, and comparison benchmarks",
                    "Consistent inline citations linked to verified source records",
                ],
                "gaps": [],
            }
            now = utc_now_iso()

            version_doc = {
                "report_id": report_id,
                "version": target_version,
                "amendment_prompt": amendment if mode == "amend" else None,
                "report": report_obj,
                "review_summary": review_summary,
                "pdf_available": True,
                "pdf_gcs_uri": pdf_uri,
                "trace_id": tid,
                "telemetry": telemetry,
                "created_at": now,
            }
            self.store.save_version(report_id, target_version, version_doc)
            self.store.update_report(
                report_id,
                {
                    "title": report_obj["title"],
                    "subtitle": report_obj["subtitle"],
                    "category": report_obj["category"],
                    "status": "completed",
                    "progress_pct": 100,
                    "current_stage": "Completed",
                    "stages": stages,
                    "subtopics": subtopics,
                    "active_nodes": [],
                    "review_iteration": review_iter,
                    "agent_events": copy.deepcopy(agent_events),
                    "current_version": target_version,
                    "pending_version": None,
                    "report": report_obj,
                    "review_summary": review_summary,
                    "pdf_available": True,
                    "pdf_gcs_uri": pdf_uri,
                    "trace_id": tid,
                    "telemetry": telemetry,
                    "total_tokens": telemetry["total_tokens"],
                    "total_input_tokens": telemetry["total_input_tokens"],
                    "total_output_tokens": telemetry["total_output_tokens"],
                    "total_duration_ms": telemetry["total_duration_ms"],
                    "sources_count": len(report_obj.get("sources") or []),
                    "review_iterations": review_iter,
                    "estimated_cost_usd": telemetry["estimated_cost_usd"],
                    "error": None,
                    "updated_at": now,
                },
            )
            self.store.add_memory(
                user_id,
                f"Explored '{topic[:100]}' ({depth} report, v{target_version}).",
                topic="Recent Research",
            )
            self.agent_logger.info(
                f"Published v{target_version} InfographicReport for {report_id}",
                trace_id=tid,
                report_id=report_id,
                version=target_version,
                total_tokens=telemetry["total_tokens"],
                duration_ms=telemetry["total_duration_ms"],
            )
        except Exception as exc:  # pragma: no cover
            self.worker_logger.error(
                "Local demo worker failed",
                trace_id=tid,
                report_id=report_id,
                error=str(exc),
            )
            self.store.update_report(
                report_id,
                {
                    "status": "failed",
                    "current_stage": "Research failed",
                    "active_nodes": [],
                    "error": str(exc),
                    "updated_at": utc_now_iso(),
                },
            )


def create_dev_app(
    *,
    gcp_mode: bool = False,
    seed: bool = True,
    step_delay_seconds: float | None = None,
) -> tuple[Any, LocalInProcessWorker | None]:
    """Create a configured Flask app wired with an in-process worker in local mode."""
    if gcp_mode:
        os.environ["LOCAL_DEV_MODE"] = "false"
        cfg = ApiConfig.from_env()
        return (create_app(config=cfg), None)

    os.environ["LOCAL_DEV_MODE"] = "true"
    cfg = ApiConfig.from_env()
    store = LocalResearchStore(seed=seed)
    in_proc_worker = LocalInProcessWorker(
        store, cfg, step_delay_seconds=step_delay_seconds
    )
    store.set_task_dispatcher(in_proc_worker.dispatch)
    flask_app = create_app(config=cfg, store=store)
    return (flask_app, in_proc_worker)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deep Research Assistant Local Dev Server")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8081")))
    parser.add_argument("--gcp", action="store_true", help="Connect to live GCP services via ADC")
    parser.add_argument("--no-seed", action="store_true", help="Start with an empty local store")
    args = parser.parse_args()

    flask_app, _ = create_dev_app(gcp_mode=args.gcp, seed=not args.no_seed)
    mode_label = (
        "LIVE GCP"
        if args.gcp
        else (
            f"LOCAL API + ADK ({os.getenv('AGENT_RUNTIME_LOCAL_URL')})"
            if os.getenv("AGENT_RUNTIME_LOCAL_URL")
            else "LOCAL DEMO (seeded reports + simulated async ADK pipeline)"
        )
    )
    print(f"[dev_server] Mode: {mode_label}")
    print(f"[dev_server] Listening on http://{args.host}:{args.port} (API under /api/*)")
    flask_app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
