"""ADK v2 Graph Workflow multi-agent Deep Research & Infographic Assistant.

Exposes ``root_agent`` (an ADK v2 ``Workflow``) and ``app`` (ADK ``App`` with
ObservabilityPlugin, ContextCacheConfig, and EventsCompactionConfig).
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.context import Context
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps import App, ResumabilityConfig
from google.adk.apps.app import EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.models.base_llm import BaseLlm
from google.adk.plugins import ReflectAndRetryToolPlugin
from google.adk.tools import google_search
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.adk.workflow import JoinNode, RetryConfig, Workflow, node
from google.genai import types

from .citations import (
    deduplicate_and_number_citations,
    make_grounding_capture_callback,
    select_top_citations,
)
from .config import AgentSettings, build_gemini_model
from .observability import ObservabilityPlugin, emit_structured_log
from .pdf_generator import generate_report_pdf
from .pii_redactor import PiiRedactor
from .plugins import GuidedToolErrorRecoveryPlugin, PiiRedactionPlugin
from .plugins.pii_redaction import sanitize_session_for_memory
from .progress_store import ProgressStore, make_agent_event
from .schemas import (
    CitationSource,
    ConsolidatorReportDraft,
    InfographicReport,
    PublishResult,
    ResearchPlan,
    ResearchRunRequest,
    ReviewDecision,
    ReviewSummary,
    SubTopicFindings,
    SubTopicFindingsDraft,
    SubTopicPlan,
    SubTopicProgress,
    SubTopicTask,
    materialize_infographic_report,
)

logger = logging.getLogger("research_agent.workflow")


def _extract_text(value: Any) -> str:
    """Safely extract plain text from types.Content, str, or dict payloads."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, types.Content):
        parts = value.parts or []
        return "\n".join(p.text for p in parts if getattr(p, "text", None)).strip()
    if isinstance(value, dict):
        if "parts" in value and isinstance(value["parts"], list):
            return "\n".join(
                str(p.get("text", "")) for p in value["parts"] if isinstance(p, dict)
            ).strip()
        return json.dumps(value, default=str)
    return str(value)


def _safe_branch_suffix(ctx: Context) -> str:
    inv_ctx = getattr(ctx, "_invocation_context", None)
    branch = getattr(inv_ctx, "branch", None) or "root"
    return str(branch).replace(".", "_").replace("/", "_").replace("@", "_")


def _parse_run_request(node_input: Any, ctx: Context) -> ResearchRunRequest:
    """Parse either a JSON-encoded ResearchRunRequest or a plain natural-language research topic."""
    raw_text = _extract_text(node_input).strip()
    if raw_text.startswith("{"):
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict) and parsed.get("topic"):
                req = ResearchRunRequest.model_validate(parsed)
                if not req.session_id and ctx.session:
                    req.session_id = ctx.session.id
                return req
        except Exception:
            pass

    session_id = ctx.session.id if ctx.session else ""
    user_id = getattr(ctx._invocation_context, "user_id", None) or "default-researcher"
    return ResearchRunRequest(
        report_id="",
        user_id=str(user_id),
        session_id=session_id,
        topic=raw_text or "General research overview",
        require_plan_approval=False,
    )


def _slugify(value: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug[:48] or fallback


def _extract_memory_texts(search_response: Any) -> list[str]:
    """Extract readable memory snippets from ADK SearchMemoryResponse."""
    memories = getattr(search_response, "memories", None) or []
    results: list[str] = []
    for entry in memories:
        text = ""
        content = getattr(entry, "content", None)
        if content is not None:
            text = _extract_text(content)
        elif isinstance(entry, dict):
            text = str(entry.get("fact") or entry.get("text") or "").strip()
        else:
            text = str(getattr(entry, "fact", "") or "").strip()
        if text:
            trimmed = text.strip().replace("\n", " ")[:220]
            if trimmed not in results:
                results.append(trimmed)
    return results[:6]


def _format_citations_catalog(citations: list[CitationSource]) -> str:
    if not citations:
        return "No verified web citations captured yet."
    lines = []
    for src in citations:
        snippet = f" — {src.snippet[:140]}" if src.snippet else ""
        lines.append(f"[{src.id}] {src.title} ({src.domain}) <{src.url}>{snippet}")
    return "\n".join(lines)


def _format_findings_dossier(findings: list[SubTopicFindings]) -> str:
    blocks: list[str] = []
    for f in findings:
        facts_txt = "\n".join(
            f"  - {fact.claim}: {fact.detail} ({fact.source_hint})" for fact in f.key_facts
        )
        quant_txt = "\n".join(
            f"  - {q.metric} | {q.label} | {q.series}={q.value} {q.unit} ({q.context})"
            for q in f.quantitative_data
        )
        timeline_txt = "\n".join(
            f"  - [{ev.date}] ({ev.significance}) {ev.title}: {ev.description}"
            for ev in f.timeline_events
        )
        comp_txt = "\n".join(f"  - {note}" for note in f.comparison_notes)
        blocks.append(
            f"### Sub-Topic: {f.subtopic_title} (id={f.subtopic_id})\n"
            f"Summary: {f.summary}\n"
            f"Key Facts:\n{facts_txt or '  (none)'}\n"
            f"Quantitative Data Points:\n{quant_txt or '  (none)'}\n"
            f"Timeline Milestones:\n{timeline_txt or '  (none)'}\n"
            f"Comparison Notes:\n{comp_txt or '  (none)'}\n"
        )
    return "\n".join(blocks)


def _make_memory_persist_callback(
    pii_plugin: PiiRedactionPlugin,
):
    """Build an after_agent_callback that actively scrubs PII before Memory Bank persistence."""

    async def _persist_session_memory_callback(
        callback_context: CallbackContext,
    ) -> types.Content | None:
        try:
            inv_ctx = getattr(callback_context, "_invocation_context", None)
            session = getattr(inv_ctx, "session", None)
            if session is not None:
                cnt, fnd, eng = sanitize_session_for_memory(
                    session, redactor=pii_plugin.redactor
                )
                pii_plugin.record_external_redactions(
                    callback_context.invocation_id,
                    count=cnt,
                    findings=fnd,
                    engine=eng,
                )
            await callback_context.add_session_to_memory()
        except Exception as exc:
            logger.debug("Skipping after_agent add_session_to_memory: %s", exc)
        return None

    return _persist_session_memory_callback


def build_research_workflow(
    *,
    settings: AgentSettings | None = None,
    model: str | BaseLlm | None = None,
    progress_store: ProgressStore | None = None,
    observability_plugin: ObservabilityPlugin | None = None,
    pii_plugin: PiiRedactionPlugin | None = None,
    tool_recovery_plugin: GuidedToolErrorRecoveryPlugin | None = None,
    include_search_tools: bool = True,
) -> tuple[Workflow, ProgressStore, ObservabilityPlugin, PiiRedactionPlugin, GuidedToolErrorRecoveryPlugin]:
    """Construct the complete ADK v2 multi-agent research ``Workflow``.

    Accepting an optional ``model`` (including a mocked ``BaseLlm`` in unit tests)
    allows end-to-end graph compilation and execution testing without live Vertex AI calls.
    """
    cfg = settings or AgentSettings.from_env()
    llm = model if model is not None else build_gemini_model(cfg)
    redactor = PiiRedactor(
        project_id=cfg.gcp_project_id,
        enable_cloud_dlp=cfg.enable_cloud_dlp,
    )
    active_pii_plugin = pii_plugin or PiiRedactionPlugin(redactor=redactor)
    active_recovery_plugin = tool_recovery_plugin or GuidedToolErrorRecoveryPlugin(
        max_attempts=3, redactor=redactor
    )
    store = progress_store or ProgressStore(cfg)
    obs = observability_plugin or ObservabilityPlugin(cfg, redactor=redactor)
    # Use ADK native google_search only (without url_context page crawling) for fast, grounded search
    search_tools: list[Any] = [google_search] if include_search_tools else []
    fast_thinking_config = types.GenerateContentConfig(
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    )

    # ------------------------------------------------------------------
    # Node 1: context_loader (@node)
    # ------------------------------------------------------------------
    @node(name="context_loader")
    async def context_loader(ctx: Context, node_input: Any) -> Event:
        started_ns = time.monotonic_ns()
        req = _parse_run_request(node_input, ctx)
        report_id = req.report_id
        session_id = req.session_id or (ctx.session.id if ctx.session else "")

        # Cold-container deterministic resume path when session has no prior interrupt event
        if req.mode == "resume":
            resume_payload = dict(req.resume_payload or {})
            raw_plan = resume_payload.get("pending_plan") or {}
            subtopics_raw = (
                resume_payload.get("subtopics")
                or (raw_plan.get("subtopics") if isinstance(raw_plan, dict) else None)
                or []
            )
            plan_obj = ResearchPlan(
                research_angle=str(
                    (raw_plan.get("research_angle") if isinstance(raw_plan, dict) else "")
                    or f"Investigate {req.topic}"
                ),
                category=str(
                    (raw_plan.get("category") if isinstance(raw_plan, dict) else "")
                    or "Deep Research"
                ),
                subtopics=[
                    s if isinstance(s, SubTopicPlan) else SubTopicPlan.model_validate(s)
                    for s in subtopics_raw
                ],
            )
            focus_txt = ", ".join(req.focus_areas) if req.focus_areas else "Comprehensive balanced coverage"
            resume_state: dict[str, Any] = {
                "report_id": report_id,
                "user_id": req.user_id,
                "session_id": session_id,
                "topic": req.topic,
                "depth": req.depth,
                "focus_areas": req.focus_areas,
                "focus_areas_text": focus_txt,
                "mode": "resume",
                "require_plan_approval": False,
                "hitl_interrupt_id": req.interrupt_id or f"approve_plan_{report_id}",
                "cold_resume_payload": resume_payload,
                "amendment_instruction": req.amendment_instruction or "",
                "amendment_context": "",
                "prior_report": req.prior_report,
                "target_version": req.target_version,
                "run_started_epoch": time.time(),
                "review_iteration": 0,
                "prelim_citations": list(ctx.state.get("prelim_citations") or []),
                "prelim_queries": list(ctx.state.get("prelim_queries") or []),
                "refiner_citations": [],
                "refiner_queries": [],
                "refinement_notes": [],
                "recalled_memories": list(ctx.state.get("recalled_memories") or []),
                "recalled_memories_text": str(
                    ctx.state.get("recalled_memories_text") or "No prior user preferences recalled."
                ),
            }
            obs.record_node_span(
                invocation_id=ctx.invocation_id,
                name="node:context_loader",
                duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
                attributes={"report_id": report_id, "mode": "resume", "depth": req.depth},
                state=resume_state,
            )
            return Event(output=plan_obj.model_dump(), route="resume", state=resume_state)

        effective_require_approval = bool(req.require_plan_approval and req.mode == "new")
        store.init_run(
            report_id=report_id,
            user_id=req.user_id,
            session_id=session_id,
            topic=req.topic,
            depth=req.depth,
            focus_areas=req.focus_areas,
            target_version=req.target_version,
            require_plan_approval=effective_require_approval,
        )

        amendment_block = ""
        if req.mode == "amend" and req.amendment_instruction:
            prior_title = ""
            if isinstance(req.prior_report, dict):
                prior_title = str(req.prior_report.get("title") or "")
            amendment_block = (
                f"AMENDMENT MODE (target version v{req.target_version}):\n"
                f"Prior report title: {prior_title or req.topic}\n"
                f"User amendment instruction: {req.amendment_instruction}\n"
                "Preserve verified sections from the prior report while thoroughly researching "
                "and integrating the requested amendment."
            )

        focus_txt = ", ".join(req.focus_areas) if req.focus_areas else "Comprehensive balanced coverage"
        prelim_prompt = (
            f"Conduct a quick preliminary web search to map the landscape for this research topic:\n"
            f"Topic: {req.topic}\n"
            f"Depth: {req.depth}\n"
            f"Focus areas: {focus_txt}\n"
            f"{amendment_block}\n"
            "Summarize key themes, recent developments, major entities, and quantitative dimensions "
            "that should be broken into 3-5 parallel sub-topic tracks."
        )

        state_updates: dict[str, Any] = {
            "report_id": report_id,
            "user_id": req.user_id,
            "session_id": session_id,
            "topic": req.topic,
            "depth": req.depth,
            "focus_areas": req.focus_areas,
            "focus_areas_text": focus_txt,
            "mode": req.mode,
            "require_plan_approval": effective_require_approval,
            "hitl_interrupt_id": req.interrupt_id or (f"approve_plan_{report_id}" if report_id else ""),
            "cold_resume_payload": None,
            "approval_notes": "",
            "amendment_instruction": req.amendment_instruction or "",
            "amendment_context": amendment_block,
            "prior_report": req.prior_report,
            "target_version": req.target_version,
            "run_started_epoch": time.time(),
            "review_iteration": 0,
            "prelim_citations": [],
            "prelim_queries": [],
            "refiner_citations": [],
            "refiner_queries": [],
            "refinement_notes": [],
            "recalled_memories": [],
            "recalled_memories_text": "No prior user preferences recalled.",
        }

        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:context_loader",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={"report_id": report_id, "mode": req.mode, "depth": req.depth},
            state=state_updates,
        )
        store.update_delegation(
            report_id=report_id,
            set_active_nodes=["prelim_researcher", "memory_recaller"],
            stage="planning",
            progress_pct=12,
            message="Running preliminary Google Search & recalling Memory Bank...",
            events=[
                make_agent_event(
                    from_agent="context_loader",
                    to_agent="prelim_researcher",
                    node_id="prelim_researcher",
                    kind="search",
                    label="Preliminary Search",
                    detail="Scoping topic landscape via Google Search",
                    status="running",
                ),
                make_agent_event(
                    from_agent="context_loader",
                    to_agent="memory_recaller",
                    node_id="memory_recaller",
                    kind="memory",
                    label="Recall Memory Bank",
                    detail="Checking Vertex AI Memory Bank for user preferences",
                    status="running",
                ),
            ],
        )
        return Event(output=prelim_prompt, route="start", state=state_updates)

    # ------------------------------------------------------------------
    # Node 2a: prelim_researcher (grounded search-only LlmAgent)
    # ------------------------------------------------------------------
    async def _after_prelim_researcher(
        callback_context: CallbackContext,
    ) -> types.Content | None:
        rid = str(callback_context.state.get("report_id") or "")
        cits = list(callback_context.state.get("prelim_citations") or [])
        qrys = list(callback_context.state.get("prelim_queries") or [])
        store.update_delegation(
            report_id=rid,
            remove_active_nodes=["prelim_researcher"],
            stage="planning",
            progress_pct=16,
            message="Preliminary search complete — joining initial context...",
            events=[
                make_agent_event(
                    from_agent="prelim_researcher",
                    to_agent="initial_context_join",
                    node_id="prelim_researcher",
                    kind="search",
                    label="Prelim Search Complete",
                    detail=f"{len(qrys)} search query(ies) · {len(cits)} initial grounding source(s)",
                    status="completed",
                )
            ],
        )
        return None

    prelim_researcher = LlmAgent(
        name="prelim_researcher",
        model=llm,
        description="Performs preliminary Google Search grounding to map the topic landscape.",
        instruction=(
            "You are a senior research analyst performing a quick initial scoping search.\n"
            "Run 1-2 focused Google Searches to gather up-to-date facts, key entities, major milestones, "
            "and headline quantitative figures on the user's topic.\n"
            "Write a crisp 180-250 word scoping brief highlighting the 3-4 most important analytical "
            "dimensions worth parallel investigation."
        ),
        generate_content_config=fast_thinking_config,
        tools=list(search_tools),
        after_model_callback=make_grounding_capture_callback(
            state_prefix="prelim", use_branch_key=False
        ),
        after_agent_callback=_after_prelim_researcher,
    )

    # ------------------------------------------------------------------
    # Node 2b: memory_recaller (@node — runs in parallel with prelim_researcher!)
    # ------------------------------------------------------------------
    @node(name="memory_recaller")
    async def memory_recaller(ctx: Context, node_input: Any) -> Event:
        started_ns = time.monotonic_ns()
        topic = str(ctx.state.get("topic") or _extract_text(node_input))
        report_id = str(ctx.state.get("report_id") or "")
        recalled: list[str] = []
        try:
            response = await ctx.search_memory(topic)
            recalled = _extract_memory_texts(response)
        except Exception as exc:
            logger.debug("Memory search skipped or unavailable: %s", exc)

        store.set_recalled_memories(report_id, recalled)
        mem_text = (
            "\n".join(f"- {m}" for m in recalled)
            if recalled
            else "No prior user preferences recalled."
        )
        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:memory_recaller",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={"recalled_count": len(recalled)},
            state=ctx.state,
        )
        return Event(
            output=recalled,
            state={
                "recalled_memories": recalled,
                "recalled_memories_text": mem_text,
            },
        )

    # Static Diamond Fan-In using ADK v2 JoinNode
    initial_context_join = JoinNode(name="initial_context_join")

    # ------------------------------------------------------------------
    # Node 3: prepare_plan (@node) -> planner (LlmAgent with ResearchPlan)
    # ------------------------------------------------------------------
    @node(name="prepare_plan")
    async def prepare_plan(ctx: Context, node_input: dict[str, Any]) -> str:
        prelim_notes = _extract_text(node_input.get("prelim_researcher", ""))
        recalled = node_input.get("memory_recaller") or ctx.state.get("recalled_memories") or []
        report_id = str(ctx.state.get("report_id") or "")
        topic = str(ctx.state.get("topic") or "")
        depth = str(ctx.state.get("depth") or "standard")
        focus_txt = str(ctx.state.get("focus_areas_text") or "")
        amendment_ctx = str(ctx.state.get("amendment_context") or "")

        store.update_delegation(
            report_id=report_id,
            set_active_nodes=["planner"],
            stage="planning",
            progress_pct=20,
            message="Orchestrator decomposing topic into parallel research tracks...",
            events=[
                make_agent_event(
                    from_agent="initial_context_join",
                    to_agent="planner",
                    node_id="planner",
                    kind="join",
                    label="Orchestrator Planning",
                    detail="Joined scoping search & Memory Bank; designing parallel sub-agent plan",
                    status="running",
                )
            ],
        )

        target_tracks = "4 to 5" if depth == "comprehensive" else "exactly 3"
        recalled_str = "\n".join(f"- {m}" for m in recalled) if recalled else "None"
        return (
            f"Design a focused, non-overlapping research plan with {target_tracks} parallel sub-topics.\n\n"
            f"Topic: {topic}\n"
            f"Depth: {depth}\n"
            f"Focus Areas: {focus_txt}\n"
            f"Recalled User Preferences (Memory Bank):\n{recalled_str}\n\n"
            f"{amendment_ctx}\n\n"
            f"Preliminary Search Landscape:\n{prelim_notes}\n\n"
            "Ensure sub-topics collectively cover quantitative trends (for charts), key comparisons "
            "(for tables), and historical/strategic milestones (for timeline)."
        )

    planner = LlmAgent(
        name="planner",
        model=llm,
        description="Creates a structured multi-angle research plan with 3-5 parallel sub-topics.",
        instruction=(
            "You are a principal research architect.\n"
            "Produce a sharp, non-overlapping ResearchPlan matching the requested subtopic count (3 for standard, 4-5 for comprehensive).\n"
            "Each subtopic MUST specify 2-3 concrete research_questions, a suggested_visual_type "
            "(choose diverse visual types across subtopics: bar, line, area, pie, composed, timeline, table), "
            "and specific key_metrics_to_find so downstream researchers collect real numeric data."
        ),
        generate_content_config=fast_thinking_config,
        tools=[PreloadMemoryTool()],
        output_schema=ResearchPlan,
        output_key="research_plan",
    )

    # ------------------------------------------------------------------
    # Node 3b: plan_approval_gate (ADK v2 HITL RequestInput pause & resume)
    # ------------------------------------------------------------------
    @node(name="plan_approval_gate", rerun_on_resume=True)
    async def plan_approval_gate(ctx: Context, node_input: Any):
        started_ns = time.monotonic_ns()
        report_id = str(ctx.state.get("report_id") or "")
        session_id = str(ctx.state.get("session_id") or (ctx.session.id if ctx.session else ""))
        topic = str(ctx.state.get("topic") or "")
        depth = str(ctx.state.get("depth") or "standard")
        mode = str(ctx.state.get("mode") or "new")
        require_approval = bool(ctx.state.get("require_plan_approval", False))

        plan = (
            node_input
            if isinstance(node_input, ResearchPlan)
            else ResearchPlan.model_validate(node_input)
        )
        max_tracks = 5 if depth == "comprehensive" else 3
        trimmed_subtopics = list(plan.subtopics[:max_tracks])
        if not trimmed_subtopics:
            trimmed_subtopics = [
                SubTopicPlan(
                    id="core-overview",
                    title=f"Core Analysis: {topic}",
                    research_questions=[f"What are the key facts and metrics for {topic}?"],
                    suggested_visual_type="bar",
                    key_metrics_to_find=["Key quantitative benchmarks"],
                )
            ]
        plan = plan.model_copy(update={"subtopics": trimmed_subtopics})

        interrupt_id = (
            str(ctx.state.get("hitl_interrupt_id") or "").strip()
            or (f"approve_plan_{report_id}" if report_id else f"approve_plan_{session_id or 'default'}")
        )

        # Check native ADK v2 ctx.resume_inputs first, then cold-container resume fallback
        resume_decision: Any = None
        if ctx.resume_inputs:
            resume_decision = ctx.resume_inputs.get(interrupt_id)
            if resume_decision is None:
                resume_decision = next(iter(ctx.resume_inputs.values()), None)
        if resume_decision is None and ctx.state.get("cold_resume_payload") is not None:
            resume_decision = ctx.state.get("cold_resume_payload")

        # Pause for human confirmation if enabled and no decision received yet
        if require_approval and mode == "new" and resume_decision is None:
            pending_plan_dict = {
                "title_idea": topic,
                "research_angle": plan.research_angle,
                "category": plan.category,
                "subtopics": [s.model_dump() for s in plan.subtopics],
            }
            store.pause_for_approval(
                report_id=report_id,
                session_id=session_id,
                interrupt_id=interrupt_id,
                invocation_id=ctx.invocation_id,
                pending_plan=pending_plan_dict,
            )
            obs.record_node_span(
                invocation_id=ctx.invocation_id,
                name="node:plan_approval_gate",
                duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
                attributes={
                    "hitl_action": "paused",
                    "interrupt_id": interrupt_id,
                    "subtopics_count": len(plan.subtopics),
                },
                state=ctx.state,
            )
            yield Event(
                state={
                    "hitl_interrupt_id": interrupt_id,
                    "hitl_invocation_id": ctx.invocation_id,
                    "pending_plan": pending_plan_dict,
                }
            )
            yield RequestInput(
                interrupt_id=interrupt_id,
                message=(
                    f"Please review and confirm (or edit) the proposed {len(plan.subtopics)}-track "
                    f"research plan for '{topic}' before launching parallel sub-agents."
                ),
                payload=pending_plan_dict,
            )
            return

        # Process human decision (approved, edited, or cancelled)
        if resume_decision is not None:
            decision_dict = (
                resume_decision
                if isinstance(resume_decision, dict)
                else {"approved": bool(resume_decision)}
            )
            approved = bool(decision_dict.get("approved", True))
            notes = str(decision_dict.get("notes") or "").strip()

            if not approved:
                store.cancel_run(report_id=report_id, notes=notes)
                obs.record_node_span(
                    invocation_id=ctx.invocation_id,
                    name="node:plan_approval_gate",
                    duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
                    attributes={"hitl_action": "cancelled", "interrupt_id": interrupt_id},
                    state=ctx.state,
                )
                yield Event(
                    output={
                        "status": "cancelled",
                        "report_id": report_id,
                        "session_id": session_id,
                        "notes": notes,
                    },
                    route="cancel",
                    state={"cancelled": True, "pending_plan": None},
                )
                return

            edited = False
            user_subtopics = decision_dict.get("subtopics")
            if isinstance(user_subtopics, list) and len(user_subtopics) > 0:
                normalized_subs: list[SubTopicPlan] = []
                for idx, item in enumerate(user_subtopics[:5], start=1):
                    if isinstance(item, SubTopicPlan):
                        normalized_subs.append(item)
                    elif isinstance(item, dict) and str(item.get("title") or "").strip():
                        normalized_subs.append(
                            SubTopicPlan(
                                id=str(item.get("id") or _slugify(str(item.get("title")), f"track-{idx}")),
                                title=str(item.get("title")).strip(),
                                research_questions=[
                                    str(q).strip()
                                    for q in (item.get("research_questions") or [])
                                    if str(q).strip()
                                ]
                                or [f"Investigate {item.get('title')}"],
                                suggested_visual_type=(
                                    item.get("suggested_visual_type")
                                    if item.get("suggested_visual_type")
                                    in {"bar", "line", "area", "pie", "composed", "timeline", "table"}
                                    else "bar"
                                ),
                                key_metrics_to_find=[
                                    str(m).strip()
                                    for m in (item.get("key_metrics_to_find") or [])
                                    if str(m).strip()
                                ],
                            )
                        )
                if normalized_subs:
                    orig_dump = [s.model_dump() for s in plan.subtopics]
                    new_dump = [s.model_dump() for s in normalized_subs]
                    edited = orig_dump != new_dump
                    plan = plan.model_copy(update={"subtopics": normalized_subs})

            store.record_plan_approved(
                report_id=report_id,
                notes=notes,
                edited=edited,
                subtopics_count=len(plan.subtopics),
            )
            obs.record_node_span(
                invocation_id=ctx.invocation_id,
                name="node:plan_approval_gate",
                duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
                attributes={
                    "hitl_action": "approved",
                    "edited": edited,
                    "subtopics_count": len(plan.subtopics),
                },
                state=ctx.state,
            )
            yield Event(
                output=plan.model_dump(),
                route="approved",
                state={
                    "approval_notes": notes,
                    "plan_edited_by_user": edited,
                    "pending_plan": None,
                    "cold_resume_payload": None,
                },
            )
            return

        # Auto-approved (require_plan_approval=False or amend mode)
        yield Event(output=plan.model_dump(), route="approved")

    @node(name="cancel_handler")
    async def cancel_handler(ctx: Context, node_input: Any):
        payload = (
            node_input
            if isinstance(node_input, dict)
            else {
                "status": "cancelled",
                "report_id": str(ctx.state.get("report_id") or ""),
                "session_id": str(ctx.state.get("session_id") or ""),
            }
        )
        yield Event(
            author="cancel_handler",
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(text=json.dumps(payload, default=str))],
            ),
        )
        yield Event(author="cancel_handler", output=payload)

    # ------------------------------------------------------------------
    # Node 4: split_subtopics (@node)
    # ------------------------------------------------------------------
    @node(name="split_subtopics")
    async def split_subtopics(ctx: Context, node_input: Any) -> Event:
        started_ns = time.monotonic_ns()
        plan = (
            node_input
            if isinstance(node_input, ResearchPlan)
            else ResearchPlan.model_validate(node_input)
        )
        report_id = str(ctx.state.get("report_id") or "")
        topic = str(ctx.state.get("topic") or "")
        depth = str(ctx.state.get("depth") or "standard")
        recalled = list(ctx.state.get("recalled_memories") or [])
        amendment_instruction = str(ctx.state.get("amendment_instruction") or "") or None
        approval_notes = str(ctx.state.get("approval_notes") or "").strip()
        if approval_notes:
            amendment_instruction = (
                f"{amendment_instruction}\nUser steering notes: {approval_notes}".strip()
                if amendment_instruction
                else f"User steering notes: {approval_notes}"
            )

        max_tracks = 5 if (depth == "comprehensive" or ctx.state.get("plan_edited_by_user")) else 3
        subtopics = plan.subtopics[:max_tracks]
        if not subtopics:
            subtopics = [
                SubTopicPlan(
                    id="core-overview",
                    title=f"Core Analysis: {topic}",
                    research_questions=[f"What are the key facts and metrics for {topic}?"],
                    suggested_visual_type="bar",
                    key_metrics_to_find=["Key quantitative benchmarks"],
                )
            ]

        tasks: list[dict[str, Any]] = []
        progress_cards: list[SubTopicProgress] = []
        seen_ids: set[str] = set()
        for idx, st in enumerate(subtopics, start=1):
            sid = _slugify(st.id or st.title, f"track-{idx}")
            if sid in seen_ids:
                sid = f"{sid}-{idx}"
            seen_ids.add(sid)
            task = SubTopicTask(
                report_id=report_id,
                topic=topic,
                depth="comprehensive" if depth == "comprehensive" else "standard",
                subtopic_id=sid,
                title=st.title,
                research_questions=st.research_questions,
                suggested_visual_type=st.suggested_visual_type,
                key_metrics_to_find=st.key_metrics_to_find,
                recalled_memories=recalled,
                amendment_instruction=amendment_instruction,
            )
            tasks.append(task.model_dump())
            progress_cards.append(SubTopicProgress(id=sid, title=st.title, status="pending"))

        delegation_events = [
            make_agent_event(
                from_agent="planner",
                to_agent="planner",
                node_id="planner",
                kind="delegate",
                label="Research Plan Finalized",
                detail=f"{len(tasks)} parallel sub-topics planned ({plan.category})",
                status="completed",
            )
        ]
        for t in tasks:
            delegation_events.append(
                make_agent_event(
                    from_agent="planner",
                    to_agent=f"subtopic:{t['subtopic_id']}",
                    node_id=f"subtopic:{t['subtopic_id']}",
                    kind="delegate",
                    label=f"Delegate: {t['title'][:46]}",
                    detail=f"{len(t['research_questions'])} question(s) · {t['suggested_visual_type']} visual",
                    status="running",
                )
            )

        store.transition_stage(
            report_id=report_id,
            completed_stage="planning",
            next_stage="researching",
            progress_pct=25,
            message=f"Launching {len(tasks)} parallel sub-topic researchers...",
            detail=f"Researching {len(tasks)} parallel tracks",
            subtopics=progress_cards,
            active_nodes=[f"subtopic:{t['subtopic_id']}" for t in tasks],
            events=delegation_events,
        )

        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:split_subtopics",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={"subtopics_count": len(tasks), "category": plan.category},
            state=ctx.state,
        )
        return Event(
            output=tasks,
            state={
                "plan_category": plan.category,
                "plan_angle": plan.research_angle,
                "planned_subtopics_count": len(tasks),
            },
        )

    # ------------------------------------------------------------------
    # Node 5: subtopic_researcher_worker (ParallelWorker wrapping sub-Workflow)
    # ------------------------------------------------------------------
    @node(name="subtopic_init")
    async def subtopic_init(ctx: Context, node_input: Any) -> Event:
        task = (
            node_input
            if isinstance(node_input, SubTopicTask)
            else SubTopicTask.model_validate(node_input)
        )
        suffix = _safe_branch_suffix(ctx)
        store.update_subtopic(
            report_id=task.report_id,
            subtopic_id=task.subtopic_id,
            title=task.title,
            status="running",
            event=make_agent_event(
                from_agent=f"subtopic:{task.subtopic_id}",
                to_agent="google_search",
                node_id=f"subtopic:{task.subtopic_id}",
                kind="search",
                label=f"Searching: {task.title[:44]}",
                detail=f"Running grounded search for {len(task.research_questions)} research question(s)",
                status="running",
            ),
        )
        questions_md = "\n".join(f"- {q}" for q in task.research_questions)
        metrics_md = "\n".join(f"- {m}" for m in task.key_metrics_to_find)
        memories_md = "\n".join(f"- {m}" for m in task.recalled_memories) if task.recalled_memories else "None"
        amend_line = (
            f"\nAmendment priority: {task.amendment_instruction}\n"
            if task.amendment_instruction
            else ""
        )

        search_prompt = (
            f"Overall Research Topic: {task.topic}\n"
            f"Assigned Sub-Topic ID: {task.subtopic_id}\n"
            f"Assigned Sub-Topic Title: {task.title}\n"
            f"Target Visual Type: {task.suggested_visual_type}\n"
            f"Depth: {task.depth}\n"
            f"{amend_line}\n"
            f"Research Questions to Answer:\n{questions_md}\n\n"
            f"Key Quantitative Metrics / Dates to Find:\n{metrics_md}\n\n"
            f"User Preferences:\n{memories_md}\n\n"
            "Use Google Search thoroughly to find authoritative, dated, quantitative facts, "
            "multi-period numbers suitable for charting, chronological milestones, and competitive/comparative details."
        )

        return Event(
            output=search_prompt,
            state={
                f"subtopic_task_{suffix}": task.model_dump(),
                f"subtopic_citations_{suffix}": [],
                f"subtopic_queries_{suffix}": [],
            },
        )

    subtopic_searcher = LlmAgent(
        name="subtopic_searcher",
        model=llm,
        description="Dedicated grounded web researcher for a single sub-topic.",
        instruction=(
            "You are a rigorous investigative researcher with live Google Search.\n"
            "Investigate ONLY your assigned sub-topic using 2-4 concise, high-precision Google Searches.\n"
            "Prioritize primary filings, official statistics, reputable financial/historical sources, "
            "and concrete numbers (years, percentages, dollar figures, dates) that can be plotted in charts "
            "or displayed on timelines and comparison tables.\n"
            "Write a focused, high-density evidence dossier (~400-550 words) with exact numbers, dates, and attribution."
        ),
        generate_content_config=fast_thinking_config,
        tools=list(search_tools),
        after_model_callback=make_grounding_capture_callback(
            state_prefix="subtopic", use_branch_key=True
        ),
    )

    subtopic_extractor = LlmAgent(
        name="subtopic_extractor",
        model=llm,
        description="Extracts structured SubTopicFindingsDraft JSON from grounded search notes.",
        instruction=(
            "Convert the preceding grounded research dossier into clean structured SubTopicFindingsDraft JSON.\n"
            "Extract:\n"
            "- Accurate subtopic_id and subtopic_title\n"
            "- Concise analytical summary\n"
            "- Concrete key_facts (claim, detail, source_hint)\n"
            "- Clean numeric quantitative_data points (metric, label, numeric value, unit, series, context) suitable for charts\n"
            "- Key chronological timeline_events (date, title, description, significance)\n"
            "- Structured comparison_notes\n"
            "Never fabricate numbers; include only facts and figures present in the search dossier."
        ),
        generate_content_config=fast_thinking_config,
        output_schema=SubTopicFindingsDraft,
    )

    @node(name="subtopic_finalize")
    async def subtopic_finalize(ctx: Context, node_input: Any) -> dict[str, Any]:
        suffix = _safe_branch_suffix(ctx)
        task_dict = ctx.state.get(f"subtopic_task_{suffix}") or {}
        raw_cits = list(ctx.state.get(f"subtopic_citations_{suffix}") or [])
        queries = list(ctx.state.get(f"subtopic_queries_{suffix}") or [])

        draft = (
            node_input
            if isinstance(node_input, SubTopicFindingsDraft)
            else SubTopicFindingsDraft.model_validate(node_input)
        )
        subtopic_id = str(task_dict.get("subtopic_id") or draft.subtopic_id)
        subtopic_title = str(task_dict.get("title") or draft.subtopic_title)
        report_id = str(task_dict.get("report_id") or ctx.state.get("report_id") or "")

        deduped_cits = select_top_citations(
            deduplicate_and_number_citations(raw_cits),
            max_citations=min(18, cfg.max_citations),
        )
        findings = SubTopicFindings(
            subtopic_id=subtopic_id,
            subtopic_title=subtopic_title,
            summary=draft.summary,
            key_facts=draft.key_facts,
            quantitative_data=draft.quantitative_data,
            timeline_events=draft.timeline_events,
            comparison_notes=draft.comparison_notes,
            search_queries=queries,
            citations=deduped_cits,
        )

        query_preview = ", ".join(queries[:2]) if queries else "grounded web search"
        store.update_subtopic(
            report_id=report_id,
            subtopic_id=subtopic_id,
            title=subtopic_title,
            status="completed",
            queries=queries,
            sources_count=len(deduped_cits),
            event=make_agent_event(
                from_agent=f"subtopic:{subtopic_id}",
                to_agent="collect_findings",
                node_id=f"subtopic:{subtopic_id}",
                kind="search",
                label=f"Completed: {subtopic_title[:44]}",
                detail=f"{len(deduped_cits)} grounded source(s) · {query_preview[:100]}",
                status="completed",
            ),
        )
        return findings.model_dump()

    subtopic_research_flow = Workflow(
        name="subtopic_researcher",
        description="Isolated grounded search and structured extraction workflow for one sub-topic.",
        edges=[
            ("START", subtopic_init),
            (subtopic_init, subtopic_searcher),
            (subtopic_searcher, subtopic_extractor),
            (subtopic_extractor, subtopic_finalize),
        ],
    )

    subtopic_researcher_worker = node(
        subtopic_research_flow,
        parallel_worker=True,
        max_parallel_workers=cfg.max_parallel_subtopics,
        retry_config=RetryConfig(
            max_attempts=3,
            initial_delay=1.0,
            max_delay=15.0,
            backoff_factor=2.0,
        ),
    )

    # ------------------------------------------------------------------
    # Node 6: collect_findings (@node fan-in)
    # ------------------------------------------------------------------
    @node(name="collect_findings")
    async def collect_findings(ctx: Context, node_input: list[Any]) -> Event:
        started_ns = time.monotonic_ns()
        report_id = str(ctx.state.get("report_id") or "")
        topic = str(ctx.state.get("topic") or "")
        category = str(ctx.state.get("plan_category") or "Deep Research")
        angle = str(ctx.state.get("plan_angle") or "")
        recalled_txt = str(ctx.state.get("recalled_memories_text") or "")
        amendment_ctx = str(ctx.state.get("amendment_context") or "")
        prior_report = ctx.state.get("prior_report")

        findings_list = [
            item if isinstance(item, SubTopicFindings) else SubTopicFindings.model_validate(item)
            for item in (node_input or [])
        ]

        # Merge preliminary + subtopic + prior report citations and deduplicate globally
        all_raw_citations: list[dict[str, Any] | CitationSource] = list(
            ctx.state.get("prelim_citations") or []
        )
        for f in findings_list:
            all_raw_citations.extend(f.citations)
        if isinstance(prior_report, dict) and isinstance(prior_report.get("sources"), list):
            for src in prior_report["sources"]:
                if isinstance(src, dict) and src.get("url"):
                    all_raw_citations.append(src)

        catalog = select_top_citations(
            deduplicate_and_number_citations(all_raw_citations),
            max_citations=cfg.max_citations,
        )
        dossier_text = _format_findings_dossier(findings_list)
        citations_text = _format_citations_catalog(catalog)

        prior_block = ""
        if isinstance(prior_report, dict) and amendment_ctx:
            prior_compact = json.dumps(prior_report, default=str)[:8000]
            prior_block = f"\n\nPRIOR REPORT JSON (for amendment continuity):\n{prior_compact}\n"

        consolidator_prompt = (
            f"Synthesize a publication-grade InfographicReport on: {topic}\n"
            f"Category: {category}\n"
            f"Analytical Angle: {angle}\n"
            f"User Preferences (Memory Bank):\n{recalled_txt}\n"
            f"{amendment_ctx}"
            f"{prior_block}\n\n"
            f"=== PARALLEL RESEARCH DOSSIER ===\n{dossier_text}\n\n"
            f"=== VERIFIED CITATIONS CATALOG (cite ONLY these [id] numbers!) ===\n{citations_text}\n\n"
            "Requirements:\n"
            "1. Produce 4-6 headline KPIs, 3-5 key_takeaways (positive/neutral/risk), 2-4 quantitative charts "
            "with diverse chart_type values (bar, line, area, pie, composed) grounded strictly in the dossier numbers, "
            "a chronological timeline (4-8 milestones), 1-2 comparison_tables, and 3-5 rich markdown sections "
            "with inline [n] citations, callout boxes, and linked chart_ids / table_ids.\n"
            "2. Every citation_ids list MUST reference valid IDs from the Verified Citations Catalog above.\n"
            "3. Never fabricate numbers or URLs."
        )

        store.transition_stage(
            report_id=report_id,
            completed_stage="researching",
            next_stage="consolidating",
            progress_pct=66,
            message=f"Consolidating {len(findings_list)} tracks & {len(catalog)} verified citations...",
            detail=f"Synthesizing {len(catalog)} verified sources into infographic report",
            active_nodes=["consolidator"],
            events=[
                make_agent_event(
                    from_agent="subtopics",
                    to_agent="collect_findings",
                    node_id="collect_findings",
                    kind="join",
                    label="Fan-In & Deduplicate Citations",
                    detail=f"Joined {len(findings_list)} parallel dossiers into {len(catalog)} top verified sources",
                    status="completed",
                ),
                make_agent_event(
                    from_agent="collect_findings",
                    to_agent="consolidator",
                    node_id="consolidator",
                    kind="synthesize",
                    label="Consolidate Infographic Report",
                    detail=f"Synthesizing KPIs, charts, timeline & tables from {len(catalog)} citations",
                    status="running",
                ),
            ],
        )

        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:collect_findings",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={
                "findings_count": len(findings_list),
                "citations_count": len(catalog),
            },
            state=ctx.state,
        )

        return Event(
            output=consolidator_prompt,
            state={
                "findings_dossier": dossier_text,
                "citations_catalog": [c.model_dump() for c in catalog],
                "consolidator_base_prompt": consolidator_prompt,
            },
        )

    # ------------------------------------------------------------------
    # Node 7: consolidator (LlmAgent -> ConsolidatorReportDraft) + normalize_report
    # ------------------------------------------------------------------
    consolidator = LlmAgent(
        name="consolidator",
        model=llm,
        description="Synthesizes parallel research findings and numbered citations into an InfographicReport.",
        instruction=(
            "You are the chief research editor at a premier analytical publication.\n"
            "Synthesize the grounded research dossier into a complete, visually rich ConsolidatorReportDraft.\n"
            "Chart rules:\n"
            "- Generate 2 to 4 charts grounded strictly in numeric data from the dossier.\n"
            "- For every chart, define clear `series` (with `key`, `label`, and hex `color` from "
            "#2563EB, #0D9488, #7C3AED, #D97706, #E11D48) and `rows` where each row has `x_value` "
            "and `values: [{key, value}]` matching the series keys.\n"
            "- Include an analytical `insight` explaining the takeaway of each chart.\n"
            "Editorial rules:\n"
            "- Write crisp, objective, high-signal markdown prose with inline [n] citation markers.\n"
            "- Link relevant chart_ids and table_ids inside sections.\n"
            "- Populate methodology_and_limitations transparently."
        ),
        tools=[PreloadMemoryTool()],
        output_schema=ConsolidatorReportDraft,
        output_key="draft_report_raw",
        after_agent_callback=_make_memory_persist_callback(active_pii_plugin),
    )

    @node(name="normalize_report")
    async def normalize_report(ctx: Context, node_input: Any) -> Event:
        started_ns = time.monotonic_ns()
        report_id = str(ctx.state.get("report_id") or "")
        topic = str(ctx.state.get("topic") or "")
        amendment_ctx = str(ctx.state.get("amendment_context") or "")
        review_iter = int(ctx.state.get("review_iteration") or 0)

        draft = (
            node_input
            if isinstance(node_input, ConsolidatorReportDraft)
            else ConsolidatorReportDraft.model_validate(node_input)
        )
        raw_catalog = ctx.state.get("citations_catalog") or []
        sources = [
            s if isinstance(s, CitationSource) else CitationSource.model_validate(s)
            for s in raw_catalog
        ]

        report = materialize_infographic_report(draft, sources)
        report_dict = report.model_dump()

        store.transition_stage(
            report_id=report_id,
            completed_stage="consolidating",
            next_stage="reviewing",
            progress_pct=78 + min(8, review_iter * 4),
            message=f"Running holistic quality review (pass {review_iter + 1})...",
            detail=f"Evaluating grounding, visual diversity, and citation coverage (pass {review_iter + 1})",
            active_nodes=["reviewer"],
            review_iteration=review_iter,
            events=[
                make_agent_event(
                    from_agent="consolidator",
                    to_agent="reviewer",
                    node_id="reviewer",
                    kind="review",
                    label=f"Holistic Review (Pass {review_iter + 1})",
                    detail=f"Checking {len(report.charts)} charts, {len(report.kpis)} KPIs & {len(report.sources)} sources",
                    status="running",
                )
            ],
        )

        review_prompt = (
            f"Perform a rigorous holistic editorial review of this draft InfographicReport.\n"
            f"Original Topic: {topic}\n"
            f"{amendment_ctx}\n"
            f"Review Pass: {review_iter + 1} (max loops: {cfg.max_review_iterations})\n"
            f"Verified Citations Available: {len(sources)}\n\n"
            f"DRAFT REPORT JSON:\n{json.dumps(report_dict, default=str)}\n\n"
            "Evaluate against:\n"
            "1. Factual grounding and quantitative depth\n"
            "2. Visual chart richness (2-4 meaningful charts with non-empty quantitative data)\n"
            "3. Citation coverage across KPIs, charts, tables, and sections\n"
            "4. Analytical balance and responsiveness to user / amendment instructions\n"
            "Return verdict='approve' if score >= 8.0 and no major gaps exist; otherwise "
            "verdict='revise' with concrete gaps, 1-3 targeted_search_queries, and actionable revision_instructions."
        )

        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:normalize_report",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={
                "charts_count": len(report.charts),
                "kpis_count": len(report.kpis),
                "sources_count": len(report.sources),
                "review_iteration": review_iter,
            },
            state=ctx.state,
        )

        return Event(
            output=review_prompt,
            state={"current_report": report_dict},
        )

    # ------------------------------------------------------------------
    # Node 8: reviewer (LlmAgent -> ReviewDecision)
    # ------------------------------------------------------------------
    reviewer = LlmAgent(
        name="reviewer",
        model=llm,
        description="Holistically reviews the draft InfographicReport for accuracy, visual richness, and balance.",
        instruction=(
            "You are an independent peer reviewer and fact-checking editor.\n"
            "Critically evaluate the draft InfographicReport for factual grounding, quantitative chart quality, "
            "citation coverage, narrative depth, and fulfillment of user or amendment instructions.\n"
            "Be decisive and pragmatic: return verdict='approve' when score >= 8.0 and the report already has "
            "solid charts, KPIs, and grounded citations. Request 'revise' ONLY for major missing facts or broken visuals."
        ),
        generate_content_config=fast_thinking_config,
        output_schema=ReviewDecision,
        output_key="review_decision",
    )

    # ------------------------------------------------------------------
    # Node 9: route_review (@node returning Event with route='revise'|'approve')
    # ------------------------------------------------------------------
    @node(name="route_review")
    async def route_review(ctx: Context, node_input: Any) -> Event:
        started_ns = time.monotonic_ns()
        decision = (
            node_input
            if isinstance(node_input, ReviewDecision)
            else ReviewDecision.model_validate(node_input)
        )
        review_iter = int(ctx.state.get("review_iteration") or 0)
        report_id = str(ctx.state.get("report_id") or "")
        depth = str(ctx.state.get("depth") or "standard")
        run_started_epoch = float(ctx.state.get("run_started_epoch") or time.time())
        elapsed_seconds = max(0.0, time.time() - run_started_epoch)

        effective_max_loops = (
            min(cfg.max_review_iterations, 1)
            if depth == "standard"
            else cfg.max_review_iterations
        )
        within_time_budget = elapsed_seconds < cfg.max_review_elapsed_seconds

        should_revise = (
            decision.verdict == "revise"
            and review_iter < effective_max_loops
            and within_time_budget
        )
        route = "revise" if should_revise else "approve"
        next_iter = review_iter + 1 if should_revise else review_iter

        emit_structured_log(
            f"Holistic review decision: {decision.verdict} (score={decision.score:.1f}, route={route})",
            trace_id=str(ctx.state.get("trace_id") or "") or None,
            project_id=cfg.gcp_project_id,
            report_id=report_id,
            extra={
                "verdict": decision.verdict,
                "score": decision.score,
                "route": route,
                "review_iteration": next_iter,
                "elapsed_seconds": round(elapsed_seconds, 1),
                "within_time_budget": within_time_budget,
            },
        )

        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:route_review",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={
                "verdict": decision.verdict,
                "score": decision.score,
                "route": route,
                "review_iteration": next_iter,
            },
            state=ctx.state,
        )

        if route == "revise":
            store.update_delegation(
                report_id=report_id,
                set_active_nodes=["refiner"],
                review_iteration=next_iter,
                stage="reviewing",
                progress_pct=81,
                message=f"Reviewer requested refinement (score {decision.score:.1f}/10, loop {next_iter})...",
                events=[
                    make_agent_event(
                        from_agent="reviewer",
                        to_agent="refiner",
                        node_id="refiner",
                        kind="review",
                        label=f"Revise Requested ({decision.score:.1f}/10)",
                        detail=f"Loop {next_iter}: {len(decision.gaps)} gap(s) -> targeted follow-up search",
                        status="completed",
                    )
                ],
            )
        else:
            store.update_delegation(
                report_id=report_id,
                set_active_nodes=["publisher"],
                review_iteration=next_iter,
                stage="reviewing",
                progress_pct=90,
                message=f"Holistic review approved ({decision.score:.1f}/10) — preparing PDF...",
                events=[
                    make_agent_event(
                        from_agent="reviewer",
                        to_agent="publisher",
                        node_id="publisher",
                        kind="review",
                        label=f"Review Approved ({decision.score:.1f}/10)",
                        detail="Met grounding, visual diversity & citation quality standards",
                        status="completed",
                    )
                ],
            )

        return Event(
            output=decision.model_dump(),
            route=route,
            state={
                "review_iteration": next_iter,
                "latest_review": decision.model_dump(),
            },
        )

    # ------------------------------------------------------------------
    # Node 10: refiner (nested ADK v2 Workflow with grounded LlmAgent -> loops back!)
    # ------------------------------------------------------------------
    @node(name="prepare_refinement_search")
    async def prepare_refinement_search(ctx: Context, node_input: Any) -> str:
        decision = (
            node_input
            if isinstance(node_input, ReviewDecision)
            else ReviewDecision.model_validate(node_input)
        )
        topic = str(ctx.state.get("topic") or "")
        report_id = str(ctx.state.get("report_id") or "")
        review_iter = int(ctx.state.get("review_iteration") or 1)

        queries = decision.targeted_search_queries or [f"{topic} latest quantitative statistics"]
        store.transition_stage(
            report_id=report_id,
            completed_stage=None,
            next_stage="reviewing",
            progress_pct=82,
            message=f"Refining report with targeted follow-up searches (loop {review_iter}/{cfg.max_review_iterations})...",
            detail=f"Closing {len(decision.gaps)} reviewer gap(s)",
            active_nodes=["refiner"],
            review_iteration=review_iter,
            events=[
                make_agent_event(
                    from_agent="refiner",
                    to_agent="google_search",
                    node_id="refiner",
                    kind="refine",
                    label=f"Targeted Follow-Up Search (Loop {review_iter})",
                    detail=", ".join(queries[:3])[:160],
                    status="running",
                )
            ],
        )

        gaps_md = "\n".join(f"- {g}" for g in decision.gaps)
        queries_md = "\n".join(f"- {q}" for q in queries)
        return (
            f"Run targeted follow-up Google Searches for topic: {topic}\n\n"
            f"Reviewer Gaps to Close:\n{gaps_md}\n\n"
            f"Targeted Search Queries:\n{queries_md}\n\n"
            f"Revision Instructions:\n{decision.revision_instructions}\n\n"
            "Provide concrete new numbers, dates, and verified evidence addressing every gap."
        )

    refiner_searcher = LlmAgent(
        name="refiner_searcher",
        model=llm,
        description="Executes targeted follow-up Google Search queries requested by the reviewer.",
        instruction=(
            "You are a precision fact-finder closing specific gaps flagged by a peer reviewer.\n"
            "Run 1-3 focused Google Searches for the requested queries and return concise (~250-350 words) "
            "concrete, dated quantitative metrics and verified evidence."
        ),
        generate_content_config=fast_thinking_config,
        tools=list(search_tools),
        after_model_callback=make_grounding_capture_callback(
            state_prefix="refiner", use_branch_key=False
        ),
    )

    @node(name="merge_refinement")
    async def merge_refinement(ctx: Context, node_input: Any) -> Event:
        started_ns = time.monotonic_ns()
        new_evidence = _extract_text(node_input)
        latest_review = ctx.state.get("latest_review") or {}
        existing_catalog = list(ctx.state.get("citations_catalog") or [])
        new_refiner_cits = list(ctx.state.get("refiner_citations") or [])

        merged_catalog = select_top_citations(
            deduplicate_and_number_citations(existing_catalog + new_refiner_cits),
            max_citations=cfg.max_citations,
        )
        prior_notes = list(ctx.state.get("refinement_notes") or [])
        prior_notes.append(new_evidence)

        topic = str(ctx.state.get("topic") or "")
        dossier = str(ctx.state.get("findings_dossier") or "")
        current_report_json = json.dumps(ctx.state.get("current_report") or {}, default=str)[:9000]
        revision_instructions = str(latest_review.get("revision_instructions") or "")
        gaps = latest_review.get("gaps") or []

        updated_prompt = (
            f"Revise and strengthen the InfographicReport on: {topic}\n\n"
            f"=== REVIEWER GAPS TO FIX ===\n"
            + "\n".join(f"- {g}" for g in gaps)
            + f"\n\n=== REVISION INSTRUCTIONS ===\n{revision_instructions}\n\n"
            f"=== NEW TARGETED FOLLOW-UP EVIDENCE ===\n{new_evidence}\n\n"
            f"=== PREVIOUS DRAFT REPORT ===\n{current_report_json}\n\n"
            f"=== ORIGINAL RESEARCH DOSSIER ===\n{dossier}\n\n"
            f"=== UPDATED VERIFIED CITATIONS CATALOG ===\n{_format_citations_catalog(merged_catalog)}\n\n"
            "Produce an improved, fully grounded ConsolidatorReportDraft fixing every flagged gap."
        )

        report_id = str(ctx.state.get("report_id") or "")
        review_iter = int(ctx.state.get("review_iteration") or 1)
        store.update_delegation(
            report_id=report_id,
            set_active_nodes=["consolidator"],
            review_iteration=review_iter,
            stage="consolidating",
            progress_pct=85,
            message=f"Re-synthesizing infographic draft with follow-up evidence (pass {review_iter + 1})...",
            events=[
                make_agent_event(
                    from_agent="refiner",
                    to_agent="consolidator",
                    node_id="consolidator",
                    kind="synthesize",
                    label=f"Re-Synthesize Draft (Pass {review_iter + 1})",
                    detail=f"Merged follow-up grounding ({len(merged_catalog)} verified sources)",
                    status="running",
                )
            ],
        )

        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:merge_refinement",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={"merged_citations_count": len(merged_catalog)},
            state=ctx.state,
        )

        return Event(
            output=updated_prompt,
            state={
                "citations_catalog": [c.model_dump() for c in merged_catalog],
                "refinement_notes": prior_notes,
            },
        )

    refiner = Workflow(
        name="refiner",
        description="Targeted follow-up search and evidence merger for holistic review revision loops.",
        edges=[
            ("START", prepare_refinement_search),
            (prepare_refinement_search, refiner_searcher),
            (refiner_searcher, merge_refinement),
        ],
    )

    # ------------------------------------------------------------------
    # Node 11: publisher (@node — PDF generation, GCS upload, Firestore, Memory Bank)
    # ------------------------------------------------------------------
    @node(name="publisher")
    async def publisher(ctx: Context, node_input: Any):
        started_ns = time.monotonic_ns()
        report_id = str(ctx.state.get("report_id") or "")
        session_id = str(ctx.state.get("session_id") or (ctx.session.id if ctx.session else ""))
        version = int(ctx.state.get("target_version") or 1)
        amendment_prompt = str(ctx.state.get("amendment_instruction") or "") or None
        recalled_memories = list(ctx.state.get("recalled_memories") or [])
        review_iterations = int(ctx.state.get("review_iteration") or 0)

        store.transition_stage(
            report_id=report_id,
            completed_stage="reviewing",
            next_stage="publishing",
            progress_pct=92,
            message="Generating editorial infographic PDF & publishing report...",
            detail="Rendering SVG charts and multi-page PDF",
            active_nodes=["publisher"],
            review_iteration=review_iterations,
            events=[
                make_agent_event(
                    from_agent="publisher",
                    to_agent="publisher",
                    node_id="publisher",
                    kind="publish",
                    label="Generate WeasyPrint PDF & Publish",
                    detail="Rendering editorial SVG charts, uploading PDF to GCS & updating Memory Bank",
                    status="running",
                )
            ],
        )

        report_dict = ctx.state.get("current_report")
        if not report_dict:
            raise ValueError("publisher reached without current_report in workflow state")
        report = InfographicReport.model_validate(report_dict)

        latest_review_raw = ctx.state.get("latest_review") or node_input
        if isinstance(latest_review_raw, dict) and "verdict" in latest_review_raw:
            decision = ReviewDecision.model_validate(latest_review_raw)
        else:
            decision = ReviewDecision(
                verdict="approve",
                score=9.0,
                strengths=["Grounded multi-agent synthesis"],
                gaps=[],
                targeted_search_queries=[],
                revision_instructions="",
            )
        review_summary = ReviewSummary(
            **decision.model_dump(),
            iterations=review_iterations,
        )

        # Generate multi-page infographic PDF (WeasyPrint primary, ReportLab fallback)
        pdf_bytes, pdf_engine = generate_report_pdf(
            report,
            review_summary=review_summary,
            version=version,
        )
        pdf_gcs_uri, pdf_local_path = store.upload_pdf(
            report_id=report_id or f"rep_{uuid.uuid4().hex[:12]}",
            version=version,
            pdf_bytes=pdf_bytes,
        )
        pdf_available = bool(pdf_bytes and pdf_bytes.startswith(b"%PDF"))

        obs.record_node_span(
            invocation_id=ctx.invocation_id,
            name="node:publisher",
            duration_ms=(time.monotonic_ns() - started_ns) // 1_000_000,
            attributes={
                "pdf_engine": pdf_engine,
                "pdf_bytes": len(pdf_bytes),
                "pdf_gcs_uri": pdf_gcs_uri or "",
            },
            state=ctx.state,
        )

        telemetry = obs.get_telemetry(
            invocation_id=ctx.invocation_id,
            report_id=report_id or None,
        )
        # Scrub PII from session events BEFORE Vertex AI Memory Bank persistence
        try:
            if ctx.session is not None:
                cnt, fnd, eng = sanitize_session_for_memory(
                    ctx.session, redactor=active_pii_plugin.redactor
                )
                active_pii_plugin.record_external_redactions(
                    ctx.invocation_id, count=cnt, findings=fnd, engine=eng
                )
            await ctx.add_session_to_memory()
        except Exception as exc:
            logger.debug("Skipping publisher add_session_to_memory: %s", exc)

        pii_stats = active_pii_plugin.get_stats(ctx.invocation_id)
        telemetry = telemetry.model_copy(
            update={
                "review_iterations": review_iterations,
                "pii_redactions_count": max(
                    telemetry.pii_redactions_count, int(pii_stats["pii_redactions_count"])
                ),
                "dlp_engine": str(pii_stats["dlp_engine"] or telemetry.dlp_engine),
            }
        )

        store.complete_run(
            report_id=report_id,
            version=version,
            amendment_prompt=amendment_prompt,
            report=report,
            review_summary=review_summary,
            telemetry=telemetry,
            pdf_gcs_uri=pdf_gcs_uri,
            pdf_local_path=pdf_local_path,
            pdf_available=pdf_available,
            recalled_memories=recalled_memories,
        )

        publish_result = PublishResult(
            report_id=report_id,
            session_id=session_id,
            version=version,
            status="completed",
            trace_id=telemetry.trace_id,
            report=report,
            review_summary=review_summary,
            telemetry=telemetry,
            pdf_gcs_uri=pdf_gcs_uri,
            pdf_local_path=pdf_local_path,
            pdf_available=pdf_available,
            recalled_memories=recalled_memories,
        )
        result_dict = publish_result.model_dump()

        # Emit final user-facing Event(content=...) for ADK :streamQuery / /run_sse callers
        yield Event(
            author="publisher",
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(text=json.dumps(result_dict, default=str))],
            ),
            state={
                "publish_result": result_dict,
                "telemetry": telemetry.model_dump(),
            },
        )
        yield Event(author="publisher", output=result_dict)

    # ------------------------------------------------------------------
    # Assemble the ADK v2 Graph Workflow
    # ------------------------------------------------------------------
    workflow = Workflow(
        name="deep_research_workflow",
        description=(
            "ADK v2 graph workflow performing preliminary search, Memory Bank recall, "
            "HITL plan confirmation gate, parallel sub-topic grounded research, infographic "
            "consolidation, iterative holistic quality review, and editorial PDF publishing."
        ),
        max_concurrency=cfg.max_parallel_subtopics + 2,
        edges=[
            ("START", context_loader),
            (
                context_loader,
                {"start": (prelim_researcher, memory_recaller), "resume": plan_approval_gate},
            ),
            ((prelim_researcher, memory_recaller), initial_context_join),
            (initial_context_join, prepare_plan),
            (prepare_plan, planner),
            (planner, plan_approval_gate),
            (plan_approval_gate, {"approved": split_subtopics, "cancel": cancel_handler}),
            (split_subtopics, subtopic_researcher_worker),
            (subtopic_researcher_worker, collect_findings),
            (collect_findings, consolidator),
            (consolidator, normalize_report),
            (normalize_report, reviewer),
            (reviewer, route_review),
            (route_review, {"revise": refiner, "approve": publisher}),
            (refiner, consolidator),
        ],
    )
    return workflow, store, obs, active_pii_plugin, active_recovery_plugin


def build_research_app(
    *,
    settings: AgentSettings | None = None,
    model: str | BaseLlm | None = None,
    progress_store: ProgressStore | None = None,
    observability_plugin: ObservabilityPlugin | None = None,
    pii_plugin: PiiRedactionPlugin | None = None,
    tool_recovery_plugin: GuidedToolErrorRecoveryPlugin | None = None,
    include_search_tools: bool = True,
    app_name: str = "app",
) -> tuple[App, Workflow, ProgressStore, ObservabilityPlugin]:
    """Construct the ADK ``App`` wrapping the resumable multi-agent research ``Workflow``."""
    cfg = settings or AgentSettings.from_env()
    llm = model if model is not None else build_gemini_model(cfg)
    workflow, store, obs, active_pii, active_recovery = build_research_workflow(
        settings=cfg,
        model=llm,
        progress_store=progress_store,
        observability_plugin=observability_plugin,
        pii_plugin=pii_plugin,
        tool_recovery_plugin=tool_recovery_plugin,
        include_search_tools=include_search_tools,
    )
    context_cache = (
        ContextCacheConfig(
            min_tokens=2048,
            ttl_seconds=1800,
            cache_intervals=10,
        )
        if cfg.enable_context_cache
        else None
    )
    reflect_retry = ReflectAndRetryToolPlugin(
        max_retries=3,
        throw_exception_if_retry_exceeded=False,
    )
    adk_app = App(
        name=app_name,
        root_agent=workflow,
        plugins=[active_recovery, reflect_retry, active_pii, obs],
        resumability_config=ResumabilityConfig(is_resumable=True),
        context_cache_config=context_cache,
        events_compaction_config=EventsCompactionConfig(
            token_threshold=32000,
            event_retention_size=5,
            summarizer=LlmEventSummarizer(llm=llm),
        ),
    )
    return adk_app, workflow, store, obs


# Default module-level exports discovered by ADK CLI / Agent Runtime
_default_settings = AgentSettings.from_env()
app, root_agent, progress_store, observability_plugin = build_research_app(
    settings=_default_settings,
    app_name="app",
)
