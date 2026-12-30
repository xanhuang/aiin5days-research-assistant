"""End-to-end unit tests for the ADK v2 Workflow graph, parallel workers, review loop, memory, and observability."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from google.adk.memory import InMemoryMemoryService
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService, Session
from google.genai import types
from pydantic import PrivateAttr

from app.agent import build_research_app
from app.config import AgentSettings
from app.observability import ObservabilityPlugin
from app.progress_store import ProgressStore
from app.schemas import (
    ChartDataRowDraft,
    ChartPointValue,
    ChartSeries,
    ChartSpecDraft,
    ConsolidatorReportDraft,
    ExtractedFact,
    ExtractedTimelineEvent,
    KeyTakeaway,
    KpiMetric,
    QuantitativePoint,
    ReportSection,
    ResearchPlan,
    ResearchRunRequest,
    ReviewDecision,
    SectionCallout,
    SubTopicFindingsDraft,
    SubTopicPlan,
    TimelineEvent,
    ComparisonTable,
)


class ScriptedResearchLlm(BaseLlm):
    """Deterministic mocked BaseLlm driving all ADK v2 workflow nodes without live Vertex AI calls."""

    model: str = "gemini-helium-mock"
    force_revise_count: int = 0
    _call_log: list[str] = PrivateAttr(default_factory=list)
    _review_calls: int = PrivateAttr(default=0)
    _subtopic_search_calls: int = PrivateAttr(default=0)

    def _detect_role(self, llm_request: LlmRequest) -> str:
        sys_inst = ""
        if llm_request.config and llm_request.config.system_instruction:
            si = llm_request.config.system_instruction
            sys_inst = si if isinstance(si, str) else str(si)
        if "principal research architect" in sys_inst:
            return "planner"
        if "initial scoping search" in sys_inst:
            return "prelim_researcher"
        if "rigorous investigative researcher" in sys_inst:
            return "subtopic_searcher"
        if "SubTopicFindingsDraft JSON" in sys_inst:
            return "subtopic_extractor"
        if "chief research editor" in sys_inst:
            return "consolidator"
        if "independent peer reviewer" in sys_inst:
            return "reviewer"
        if "precision fact-finder" in sys_inst:
            return "refiner_searcher"
        return "other"

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        role = self._detect_role(llm_request)
        self._call_log.append(role)
        usage = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=120,
            candidates_token_count=80,
            total_token_count=200,
        )

        if role == "prelim_researcher":
            grounding = types.GroundingMetadata(
                web_search_queries=["Alphabet overview 2025"],
                grounding_chunks=[
                    types.GroundingChunk(
                        web=types.GroundingChunkWeb(
                            uri="https://abc.xyz/investor/overview",
                            title="Alphabet Investor Overview",
                        )
                    )
                ],
            )
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Preliminary landscape: Search, Cloud, AI CapEx.")],
                ),
                usage_metadata=usage,
                grounding_metadata=grounding,
            )
            return

        if role == "planner":
            plan = ResearchPlan(
                research_angle="Evaluate Alphabet's earnings durability and AI cloud margin inflection.",
                category="Equity Research",
                subtopics=[
                    SubTopicPlan(
                        id="revenue-growth",
                        title="Revenue & Segment Mix",
                        research_questions=["How fast did Search, YouTube, and Cloud grow?"],
                        suggested_visual_type="bar",
                        key_metrics_to_find=["FY2024 revenue", "Cloud YoY growth"],
                    ),
                    SubTopicPlan(
                        id="ai-capex",
                        title="AI Infrastructure & CapEx",
                        research_questions=["How much is Alphabet investing in AI TPUs & data centers?"],
                        suggested_visual_type="line",
                        key_metrics_to_find=["Annual CapEx USD B"],
                    ),
                    SubTopicPlan(
                        id="regulatory-risk",
                        title="Antitrust & Competitive Landscape",
                        research_questions=["What are the primary antitrust risks?"],
                        suggested_visual_type="table",
                        key_metrics_to_find=["Key legal milestones"],
                    ),
                ],
            )
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=plan.model_dump_json())],
                ),
                usage_metadata=usage,
            )
            return

        if role == "subtopic_searcher":
            self._subtopic_search_calls += 1
            idx = self._subtopic_search_calls
            grounding = types.GroundingMetadata(
                web_search_queries=[f"Alphabet subtopic query {idx}"],
                grounding_chunks=[
                    types.GroundingChunk(
                        web=types.GroundingChunkWeb(
                            uri=f"https://example.org/alphabet/source-{idx}",
                            title=f"Verified Financial Source {idx}",
                        )
                    )
                ],
            )
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_text(
                            text=f"Grounded evidence dossier #{idx}: revenue $350B, Cloud margin 17%."
                        )
                    ],
                ),
                usage_metadata=usage,
                grounding_metadata=grounding,
            )
            return

        if role == "subtopic_extractor":
            draft = SubTopicFindingsDraft(
                subtopic_id="track",
                subtopic_title="Track Title",
                summary="Strong quantitative growth supported by filings.",
                key_facts=[
                    ExtractedFact(
                        claim="Revenue reached $350B",
                        detail="Alphabet grew 14% YoY across core segments.",
                        source_hint="abc.xyz",
                    )
                ],
                quantitative_data=[
                    QuantitativePoint(
                        metric="Revenue",
                        label="2024",
                        value=350.0,
                        unit="USD B",
                        series="revenue",
                    )
                ],
                timeline_events=[
                    ExtractedTimelineEvent(
                        date="2024-10",
                        title="Cloud Margin Expansion",
                        description="Cloud operating margin reached 17%.",
                        significance="high",
                    )
                ],
                comparison_notes=["Outpaced peers on operating cash conversion."],
            )
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=draft.model_dump_json())],
                ),
                usage_metadata=usage,
            )
            return

        if role == "consolidator":
            report_draft = ConsolidatorReportDraft(
                title="Fundamental Analysis of Alphabet Inc.",
                subtitle="AI Scale, Search Durability, and Cloud Operating Leverage",
                category="Equity Research",
                generated_date="2026-03-01",
                reading_time_minutes=6,
                executive_summary="Alphabet delivers compounding free cash flow alongside accelerating Cloud profitability.",
                key_takeaways=[
                    KeyTakeaway(
                        title="Cloud Operating Leverage",
                        detail="Cloud margins expanded rapidly as AI workloads scaled.",
                        impact="positive",
                    ),
                    KeyTakeaway(
                        title="Regulatory Scrutiny",
                        detail="Search distribution remedies remain an overhang.",
                        impact="risk",
                    ),
                ],
                kpis=[
                    KpiMetric(
                        label="Consolidated Revenue",
                        value="$350.0B",
                        delta="+13.9% YoY",
                        trend="up",
                        context="FY2024 GAAP revenue",
                        citation_ids=[1, 2],
                    ),
                    KpiMetric(
                        label="Cloud Margin",
                        value="17.1%",
                        delta="+920 bps",
                        trend="up",
                        context="Q4 operating margin",
                        citation_ids=[2],
                    ),
                ],
                charts=[
                    ChartSpecDraft(
                        id="rev-trend",
                        title="Annual Revenue Growth",
                        subtitle="Consolidated revenue ($B)",
                        chart_type="bar",
                        x_key="year",
                        series=[ChartSeries(key="revenue", label="Revenue ($B)", color="#2563EB")],
                        rows=[
                            ChartDataRowDraft(x_value="2022", values=[ChartPointValue(key="revenue", value=282.8)]),
                            ChartDataRowDraft(x_value="2023", values=[ChartPointValue(key="revenue", value=307.4)]),
                            ChartDataRowDraft(x_value="2024", values=[ChartPointValue(key="revenue", value=350.0)]),
                        ],
                        unit="USD B",
                        insight="Top-line growth re-accelerated in 2024.",
                        citation_ids=[1, 2],
                    ),
                    ChartSpecDraft(
                        id="capex-line",
                        title="AI CapEx Expansion",
                        subtitle="Annual capital expenditure ($B)",
                        chart_type="line",
                        x_key="year",
                        series=[ChartSeries(key="capex", label="CapEx ($B)", color="#0D9488")],
                        rows=[
                            ChartDataRowDraft(x_value="2022", values=[ChartPointValue(key="capex", value=31.5)]),
                            ChartDataRowDraft(x_value="2023", values=[ChartPointValue(key="capex", value=32.3)]),
                            ChartDataRowDraft(x_value="2024", values=[ChartPointValue(key="capex", value=52.5)]),
                        ],
                        unit="USD B",
                        insight="Infrastructure investment surged to meet Gemini and Cloud demand.",
                        citation_ids=[3],
                    ),
                ],
                timeline=[
                    TimelineEvent(
                        date="2024-Q4",
                        title="Cloud Profitability Inflection",
                        description="Google Cloud delivered record operating income.",
                        significance="high",
                        citation_ids=[2],
                    )
                ],
                comparison_tables=[
                    ComparisonTable(
                        id="hyperscalers",
                        title="Hyperscaler Benchmarks",
                        columns=["Company", "Revenue", "Operating Margin"],
                        rows=[["Alphabet", "$350B", "32%"], ["Microsoft", "$245B", "44%"]],
                        citation_ids=[1, 2],
                    )
                ],
                sections=[
                    ReportSection(
                        id="segment-analysis",
                        heading="Segment Growth & AI Monetization",
                        summary="Search resilience paired with high-margin Cloud scaling.",
                        body_markdown="Alphabet generated **$350B** in revenue [1] while investing $52.5B in AI infrastructure [3].",
                        callout=SectionCallout(
                            type="insight",
                            title="Cash Conversion",
                            text="Operating cash flow funds AI CapEx internally without balance-sheet leverage.",
                        ),
                        chart_ids=["rev-trend", "capex-line"],
                        table_ids=["hyperscalers"],
                        citation_ids=[1, 2, 3],
                    )
                ],
                methodology_and_limitations="Grounded in primary SEC filings and live web search.",
            )
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=report_draft.model_dump_json())],
                ),
                usage_metadata=usage,
            )
            return

        if role == "reviewer":
            self._review_calls += 1
            should_revise = self._review_calls <= self.force_revise_count
            decision = ReviewDecision(
                verdict="revise" if should_revise else "approve",
                score=7.4 if should_revise else 9.3,
                strengths=["Strong quantitative charts", "Verified citations"],
                gaps=["Add 2025 CapEx guidance"] if should_revise else [],
                targeted_search_queries=["Alphabet 2025 CapEx guidance"] if should_revise else [],
                revision_instructions="Incorporate 2025 CapEx guidance." if should_revise else "",
            )
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=decision.model_dump_json())],
                ),
                usage_metadata=usage,
            )
            return

        if role == "refiner_searcher":
            grounding = types.GroundingMetadata(
                web_search_queries=["Alphabet 2025 CapEx guidance"],
                grounding_chunks=[
                    types.GroundingChunk(
                        web=types.GroundingChunkWeb(
                            uri="https://abc.xyz/investor/2025-guidance",
                            title="Alphabet 2025 CapEx Guidance Release",
                        )
                    )
                ],
            )
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Alphabet guided ~$75B CapEx for 2025.")],
                ),
                usage_metadata=usage,
                grounding_metadata=grounding,
            )
            return

        yield LlmResponse(
            content=types.Content(role="model", parts=[types.Part.from_text(text="ok")]),
            usage_metadata=usage,
        )


def _test_settings(tmp_path: Path, max_review_iterations: int = 2) -> AgentSettings:
    return AgentSettings(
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
        max_review_iterations=max_review_iterations,
        max_parallel_subtopics=5,
    )


@pytest.mark.asyncio
async def test_workflow_happy_path_parallel_memory_pdf_and_observability(tmp_path: Path) -> None:
    cfg = _test_settings(tmp_path)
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

    session_svc = InMemorySessionService()
    memory_svc = InMemoryMemoryService()

    # Seed long-term memory for default-researcher so memory_recaller finds it!
    prior_session = Session(
        id="prior-sess",
        app_name="app",
        user_id="analyst-1",
        events=[],
    )
    from google.adk.events.event import Event

    prior_session.events.append(
        Event(
            author="user",
            content=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text="Alphabet analysis preference: always include CapEx and operating margin charts."
                    )
                ],
            ),
        )
    )
    await memory_svc.add_session_to_memory(prior_session)

    runner = Runner(app=adk_app, session_service=session_svc, memory_service=memory_svc)
    session = await session_svc.create_session(app_name="app", user_id="analyst-1", session_id="s1")

    req = ResearchRunRequest(
        report_id="rep_test000001",
        user_id="analyst-1",
        session_id="s1",
        topic="Fundamental analysis of Alphabet Inc.",
        depth="standard",
        require_plan_approval=False,
    )

    final_output: dict[str, Any] | None = None
    final_content_text: str | None = None
    async for ev in runner.run_async(
        user_id="analyst-1",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=req.model_dump_json())]),
    ):
        if isinstance(ev.output, dict) and "report" in ev.output:
            final_output = ev.output
        node_path = getattr(getattr(ev, "node_info", None), "path", "") or ""
        if "publisher" in node_path and ev.content and ev.content.parts:
            final_content_text = ev.content.parts[0].text

    assert final_output is not None
    assert final_content_text is not None
    assert json.loads(final_content_text)["report_id"] == "rep_test000001"
    assert final_output["status"] == "completed"
    assert final_output["version"] == 1
    assert final_output["pdf_available"] is True
    assert final_output["pdf_local_path"] is not None
    pdf_path = Path(final_output["pdf_local_path"])
    assert pdf_path.exists()
    assert pdf_path.read_bytes().startswith(b"%PDF-")

    # Verify parallel sub-topic researchers ran all 3 tracks
    assert llm._call_log.count("subtopic_searcher") == 3
    assert llm._call_log.count("subtopic_extractor") == 3
    assert llm._call_log.count("refiner_searcher") == 0

    # Verify deduplicated real grounding citations (1 prelim + 3 distinct subtopic sources = 4)
    report_data = final_output["report"]
    assert len(report_data["sources"]) == 4
    assert [s["id"] for s in report_data["sources"]] == [1, 2, 3, 4]
    assert len(report_data["charts"]) == 2
    assert report_data["charts"][0]["data"][0] == {"year": "2022", "revenue": 282.8}

    # Verify recalled Memory Bank preference
    assert len(final_output["recalled_memories"]) >= 1
    assert any("CapEx" in m for m in final_output["recalled_memories"])

    # Verify ObservabilityPlugin telemetry
    telemetry = final_output["telemetry"]
    assert len(telemetry["trace_id"]) == 32
    assert telemetry["llm_calls"] == 10  # 1 prelim + 1 plan + 3*2 subtopics + 1 consol + 1 review + 0 refiner -> wait: 1+1+6+1+1=10
    assert telemetry["total_input_tokens"] == 10 * 120
    assert telemetry["total_output_tokens"] == 10 * 80
    assert telemetry["total_tokens"] == 10 * 200
    assert telemetry["search_queries_count"] == 4  # 1 prelim + 3 subtopics
    assert telemetry["review_iterations"] == 0
    assert len(telemetry["spans"]) >= 12


@pytest.mark.asyncio
async def test_workflow_review_revision_loop_enforces_hard_cap(tmp_path: Path) -> None:
    cfg = _test_settings(tmp_path, max_review_iterations=2)
    # Force reviewer to ALWAYS return 'revise' (99 > 2) to prove hard cap at 2 loops!
    llm = ScriptedResearchLlm(force_revise_count=99)
    adk_app, _, store, _ = build_research_app(
        settings=cfg,
        model=llm,
        include_search_tools=False,
    )
    session_svc = InMemorySessionService()
    runner = Runner(app=adk_app, session_service=session_svc)
    session = await session_svc.create_session(app_name="app", user_id="u2", session_id="s2")

    req = ResearchRunRequest(
        report_id="rep_loopcap01",
        user_id="u2",
        session_id="s2",
        topic="Alphabet Inc.",
        depth="comprehensive",
        require_plan_approval=False,
    )
    final_output: dict[str, Any] | None = None
    async for ev in runner.run_async(
        user_id="u2",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=req.model_dump_json())]),
    ):
        if isinstance(ev.output, dict) and "report" in ev.output:
            final_output = ev.output

    assert final_output is not None
    # Initial consolidation + 2 revision loops = 3 consolidations, 3 reviews, 2 refiner searches!
    assert llm._call_log.count("consolidator") == 3
    assert llm._call_log.count("reviewer") == 3
    assert llm._call_log.count("refiner_searcher") == 2
    assert final_output["review_summary"]["iterations"] == 2
    assert final_output["telemetry"]["review_iterations"] == 2
    # Newly discovered refiner citation was merged into citations catalog (4 base + 1 refiner = 5)
    assert len(final_output["report"]["sources"]) == 5

    # Verify delegation state recorded review_iteration=2 and refiner/review events
    delegation = store.get_delegation_state("rep_loopcap01")
    assert delegation["active_nodes"] == []
    assert delegation["review_iteration"] == 2
    kinds = {e["kind"] for e in delegation["agent_events"]}
    assert {"delegate", "search", "join", "synthesize", "review", "refine", "publish"}.issubset(kinds)


@pytest.mark.asyncio
async def test_workflow_standard_depth_caps_at_one_loop_and_emits_info_logs(
    tmp_path: Path, capsys
) -> None:
    cfg = _test_settings(tmp_path, max_review_iterations=2)
    llm = ScriptedResearchLlm(force_revise_count=99)
    adk_app, _, _, _ = build_research_app(
        settings=cfg,
        model=llm,
        include_search_tools=False,
    )
    session_svc = InMemorySessionService()
    runner = Runner(app=adk_app, session_service=session_svc)
    session = await session_svc.create_session(app_name="app", user_id="u-std", session_id="s-std")

    req = ResearchRunRequest(
        report_id="rep_stdcap01",
        user_id="u-std",
        session_id="s-std",
        topic="Alphabet Inc.",
        depth="standard",
        require_plan_approval=False,
    )
    final_output: dict[str, Any] | None = None
    async for ev in runner.run_async(
        user_id="u-std",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=req.model_dump_json())]),
    ):
        if isinstance(ev.output, dict) and "report" in ev.output:
            final_output = ev.output

    assert final_output is not None
    # Standard depth caps at 1 revision loop (2 consolidations, 2 reviews, 1 refiner)
    assert llm._call_log.count("refiner_searcher") == 1
    assert final_output["review_summary"]["iterations"] == 1

    # Verify INFO structured JSON logs reached stdout (including research_completed metric event!)
    captured = capsys.readouterr().out
    json_lines = []
    for line in captured.splitlines():
        if line.strip().startswith("{"):
            try:
                json_lines.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    assert any(
        entry.get("severity") == "INFO"
        and entry.get("event") == "research_completed"
        and entry.get("report_id") == "rep_stdcap01"
        for entry in json_lines
    )


@pytest.mark.asyncio
async def test_workflow_wall_clock_guard_skips_revision_when_budget_exceeded(tmp_path: Path) -> None:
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
        max_review_elapsed_seconds=0,
    )
    llm = ScriptedResearchLlm(force_revise_count=99)
    adk_app, _, _, _ = build_research_app(
        settings=cfg,
        model=llm,
        include_search_tools=False,
    )
    session_svc = InMemorySessionService()
    runner = Runner(app=adk_app, session_service=session_svc)
    session = await session_svc.create_session(app_name="app", user_id="u-wc", session_id="s-wc")

    req = ResearchRunRequest(
        report_id="rep_wallclock01",
        user_id="u-wc",
        session_id="s-wc",
        topic="Alphabet Inc.",
        depth="comprehensive",
        require_plan_approval=False,
    )
    final_output: dict[str, Any] | None = None
    async for ev in runner.run_async(
        user_id="u-wc",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=req.model_dump_json())]),
    ):
        if isinstance(ev.output, dict) and "report" in ev.output:
            final_output = ev.output

    assert final_output is not None
    # Wall-clock guard forced immediate approve -> 0 refiner runs!
    assert llm._call_log.count("refiner_searcher") == 0
    assert final_output["review_summary"]["iterations"] == 0


@pytest.mark.asyncio
async def test_workflow_amendment_mode_preserves_prior_sources_and_increments_version(tmp_path: Path) -> None:
    cfg = _test_settings(tmp_path)
    llm = ScriptedResearchLlm(force_revise_count=0)
    adk_app, _, _, _ = build_research_app(
        settings=cfg,
        model=llm,
        include_search_tools=False,
    )
    session_svc = InMemorySessionService()
    runner = Runner(app=adk_app, session_service=session_svc)
    session = await session_svc.create_session(app_name="app", user_id="u3", session_id="s3")

    req = ResearchRunRequest(
        report_id="rep_amend01",
        user_id="u3",
        session_id="s3",
        topic="Fundamental analysis of Alphabet Inc.",
        mode="amend",
        amendment_instruction="Add 5-year DCF valuation sensitivity table",
        target_version=2,
        prior_report={
            "title": "Fundamental Analysis of Alphabet Inc.",
            "sources": [
                {
                    "id": 1,
                    "title": "Prior Valuation Benchmark",
                    "url": "https://prior.example.com/dcf",
                    "domain": "prior.example.com",
                    "snippet": "WACC 9.0% baseline.",
                    "accessed_at": "2026-02-01T00:00:00Z",
                }
            ],
        },
    )

    final_output: dict[str, Any] | None = None
    async for ev in runner.run_async(
        user_id="u3",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=req.model_dump_json())]),
    ):
        if isinstance(ev.output, dict) and "report" in ev.output:
            final_output = ev.output

    assert final_output is not None
    assert final_output["version"] == 2
    urls = [s["url"] for s in final_output["report"]["sources"]]
    assert "https://prior.example.com/dcf" in urls
    assert Path(final_output["pdf_local_path"]).name == "report.pdf"
    assert "/v2/" in final_output["pdf_local_path"]
