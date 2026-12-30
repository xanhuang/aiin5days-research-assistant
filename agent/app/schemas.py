"""Canonical Pydantic v2 schemas for the ADK v2 multi-agent research pipeline."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

CHART_PALETTE = ["#2563EB", "#0D9488", "#7C3AED", "#D97706", "#E11D48", "#0284C7"]


class ResearchRunRequest(BaseModel):
    """Input payload for starting a new research run, amending, or resuming HITL approval."""

    report_id: str = ""
    user_id: str = "default-researcher"
    session_id: str = ""
    topic: str
    depth: Literal["standard", "comprehensive"] = "standard"
    focus_areas: list[str] = Field(default_factory=list)
    mode: Literal["new", "amend", "resume"] = "new"
    amendment_instruction: str | None = None
    prior_report: dict[str, Any] | None = None
    target_version: int = Field(default=1, ge=1)
    require_plan_approval: bool = True
    interrupt_id: str | None = None
    resume_payload: dict[str, Any] | None = None


class PendingPlan(BaseModel):
    """Proposed research plan paused at the HITL confirmation gate."""

    title_idea: str
    research_angle: str
    category: str = "Deep Research"
    subtopics: list[SubTopicPlan] = Field(default_factory=list)


class ApprovalDecision(BaseModel):
    """User's HITL confirmation decision on a proposed research plan."""

    approved: bool
    notes: str = ""
    edited: bool = False
    decided_at: str = ""


class SubTopicPlan(BaseModel):
    """A single parallel research track emitted by the planner."""

    id: str = Field(description="Short URL-safe slug ID, e.g. 'revenue-growth'.")
    title: str = Field(description="Clear editorial sub-topic title.")
    research_questions: list[str] = Field(
        default_factory=list,
        description="2-4 concrete questions this sub-agent must answer with facts and numbers.",
    )
    suggested_visual_type: Literal[
        "bar", "line", "area", "pie", "composed", "timeline", "table"
    ] = Field(
        default="bar",
        description="Best visual representation for this sub-topic's evidence.",
    )
    key_metrics_to_find: list[str] = Field(
        default_factory=list,
        description="Specific metrics, dates, or quantitative benchmarks to collect.",
    )


class ResearchPlan(BaseModel):
    """Structured multi-angle research plan produced by the planner LlmAgent."""

    research_angle: str = Field(description="Framing thesis and analytical scope for the report.")
    category: str = Field(
        description="Concise report category such as 'Equity Research', 'Historical Analysis', 'Market Intelligence', or 'Technology Deep Dive'."
    )
    subtopics: list[SubTopicPlan] = Field(
        description="3 to 5 non-overlapping sub-topics to research in parallel."
    )


class SubTopicTask(BaseModel):
    """Work item dispatched to each ParallelWorker sub-topic researcher."""

    report_id: str = ""
    topic: str
    depth: Literal["standard", "comprehensive"] = "standard"
    subtopic_id: str
    title: str
    research_questions: list[str] = Field(default_factory=list)
    suggested_visual_type: str = "bar"
    key_metrics_to_find: list[str] = Field(default_factory=list)
    recalled_memories: list[str] = Field(default_factory=list)
    amendment_instruction: str | None = None


class QuantitativePoint(BaseModel):
    """A numeric data point extracted from grounded search results for charting."""

    metric: str = Field(description="Name of the metric or dataset, e.g. 'Annual Revenue'.")
    label: str = Field(description="X-axis category or date label, e.g. '2024' or 'Q4 2025'.")
    value: float = Field(description="Numeric value (no symbols).")
    unit: str = Field(default="", description="Unit such as 'USD B', '%', 'GW', 'M users'.")
    series: str = Field(default="value", description="Series key for multi-series datasets.")
    context: str = Field(default="", description="Brief source/period note.")


class ExtractedFact(BaseModel):
    """A grounded factual claim extracted by a sub-topic researcher."""

    claim: str
    detail: str
    source_hint: str = Field(default="", description="Domain or title referencing the evidence.")


class ExtractedTimelineEvent(BaseModel):
    """A chronological milestone discovered during research."""

    date: str
    title: str
    description: str
    significance: Literal["high", "medium"] = "medium"


class CitationSource(BaseModel):
    """Verified web citation grounded from Google Search metadata."""

    id: int = Field(ge=1)
    title: str
    url: str
    domain: str
    snippet: str = ""
    accessed_at: str = ""


class SubTopicFindingsDraft(BaseModel):
    """Gemini-safe structured extraction emitted by subtopic_extractor."""

    subtopic_id: str
    subtopic_title: str
    summary: str
    key_facts: list[ExtractedFact] = Field(default_factory=list)
    quantitative_data: list[QuantitativePoint] = Field(default_factory=list)
    timeline_events: list[ExtractedTimelineEvent] = Field(default_factory=list)
    comparison_notes: list[str] = Field(default_factory=list)


class SubTopicFindings(SubTopicFindingsDraft):
    """Complete sub-topic findings enriched with verified grounding citations."""

    search_queries: list[str] = Field(default_factory=list)
    citations: list[CitationSource] = Field(default_factory=list)


class KeyTakeaway(BaseModel):
    """Executive takeaway card."""

    title: str
    detail: str
    impact: Literal["positive", "neutral", "risk"]


class KpiMetric(BaseModel):
    """Headline KPI stat card."""

    label: str
    value: str
    delta: str
    trend: Literal["up", "down", "flat"]
    context: str
    citation_ids: list[int] = Field(default_factory=list)


class ChartSeries(BaseModel):
    """Series metadata for Recharts and inline SVG rendering."""

    key: str
    label: str
    color: str = "#2563EB"


class ChartPointValue(BaseModel):
    """Key-value pair for Gemini-safe structured chart rows."""

    key: str = Field(description="Matches one of the ChartSeries.key values.")
    value: float = Field(description="Numeric value for this series at this x_value.")


class ChartDataRowDraft(BaseModel):
    """Gemini-safe row representing one x-axis bucket across one or more series."""

    x_value: str = Field(description="X-axis category or period label (e.g. '2024', 'Google Cloud').")
    values: list[ChartPointValue] = Field(default_factory=list)


class ChartSpecDraft(BaseModel):
    """Gemini-safe chart specification (avoids open dict[str, Any] in response_schema)."""

    id: str
    title: str
    subtitle: str
    chart_type: Literal["bar", "line", "area", "pie", "composed"]
    x_key: str = Field(default="label")
    series: list[ChartSeries] = Field(default_factory=list)
    rows: list[ChartDataRowDraft] = Field(default_factory=list)
    unit: str = ""
    insight: str = ""
    citation_ids: list[int] = Field(default_factory=list)


class ChartSpec(BaseModel):
    """Canonical Recharts-ready & SVG-ready chart specification."""

    id: str
    title: str
    subtitle: str
    chart_type: Literal["bar", "line", "area", "pie", "composed"]
    x_key: str
    series: list[ChartSeries] = Field(default_factory=list)
    data: list[dict[str, Any]] = Field(default_factory=list)
    unit: str = ""
    insight: str = ""
    citation_ids: list[int] = Field(default_factory=list)


class TimelineEvent(BaseModel):
    """Chronological milestone for the interactive visual timeline."""

    date: str
    title: str
    description: str
    significance: Literal["high", "medium"]
    citation_ids: list[int] = Field(default_factory=list)


class ComparisonTable(BaseModel):
    """Structured multi-column comparison table."""

    id: str
    title: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    citation_ids: list[int] = Field(default_factory=list)


class SectionCallout(BaseModel):
    """Editorial callout box attached to a report section."""

    type: Literal["insight", "warning", "quote", "stat"]
    title: str
    text: str


class ReportSection(BaseModel):
    """Deep-dive editorial section with markdown body and visual links."""

    id: str
    heading: str
    summary: str
    body_markdown: str
    callout: SectionCallout | None = None
    chart_ids: list[str] = Field(default_factory=list)
    table_ids: list[str] = Field(default_factory=list)
    citation_ids: list[int] = Field(default_factory=list)


class ConsolidatorReportDraft(BaseModel):
    """Gemini-safe structured draft emitted by the consolidator LlmAgent."""

    title: str
    subtitle: str
    category: str
    generated_date: str = ""
    reading_time_minutes: int = Field(default=6, ge=1)
    executive_summary: str
    key_takeaways: list[KeyTakeaway] = Field(default_factory=list)
    kpis: list[KpiMetric] = Field(default_factory=list)
    charts: list[ChartSpecDraft] = Field(default_factory=list)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    comparison_tables: list[ComparisonTable] = Field(default_factory=list)
    sections: list[ReportSection] = Field(default_factory=list)
    methodology_and_limitations: str = ""


class InfographicReport(BaseModel):
    """Canonical InfographicReport JSON consumed by Backend, Frontend, and PDF generator."""

    title: str
    subtitle: str
    category: str
    generated_date: str
    reading_time_minutes: int = Field(ge=1)
    executive_summary: str
    key_takeaways: list[KeyTakeaway] = Field(default_factory=list)
    kpis: list[KpiMetric] = Field(default_factory=list)
    charts: list[ChartSpec] = Field(default_factory=list)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    comparison_tables: list[ComparisonTable] = Field(default_factory=list)
    sections: list[ReportSection] = Field(default_factory=list)
    methodology_and_limitations: str = ""
    sources: list[CitationSource] = Field(default_factory=list)


class ReviewDecision(BaseModel):
    """Holistic quality review verdict emitted by the reviewer LlmAgent."""

    verdict: Literal["approve", "revise"]
    score: float = Field(ge=0.0, le=10.0)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    targeted_search_queries: list[str] = Field(default_factory=list)
    revision_instructions: str = ""


class ReviewSummary(ReviewDecision):
    """Review decision enriched with total loop iterations."""

    iterations: int = Field(default=0, ge=0)


class SpanRecord(BaseModel):
    """Single span captured by ObservabilityPlugin for the trace waterfall."""

    span_id: str
    parent_span_id: str | None = None
    name: str
    kind: Literal["agent", "llm", "tool", "node"]
    start_offset_ms: int = Field(ge=0)
    duration_ms: int = Field(ge=0)
    status: Literal["ok", "error"] = "ok"
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    attributes: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class RunTelemetry(BaseModel):
    """Aggregated telemetry and trace waterfall persisted with each report version."""

    trace_id: str
    model: str
    model_location: str = "global"
    total_duration_ms: int = Field(default=0, ge=0)
    total_input_tokens: int = Field(default=0, ge=0)
    total_output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    llm_calls: int = Field(default=0, ge=0)
    search_queries_count: int = Field(default=0, ge=0)
    review_iterations: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    pii_redactions_count: int = Field(default=0, ge=0)
    dlp_engine: str = "regex_fallback"
    spans: list[SpanRecord] = Field(default_factory=list)


class PipelineStageStatus(BaseModel):
    """Progress status for one of the 5 top-level pipeline stages."""

    id: Literal["planning", "researching", "consolidating", "reviewing", "publishing"]
    label: str
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: int | None = None
    detail: str = ""


class SubTopicProgress(BaseModel):
    """Live progress card for one parallel sub-topic researcher."""

    id: str
    title: str
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    queries: list[str] = Field(default_factory=list)
    sources_count: int = 0
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: int | None = None


class AgentDelegationEvent(BaseModel):
    """Real-time handoff or execution event for the live agent delegation visualizer."""

    id: str
    timestamp: str
    from_agent: str
    to_agent: str
    node_id: str
    kind: Literal[
        "delegate",
        "search",
        "memory",
        "join",
        "synthesize",
        "review",
        "refine",
        "publish",
        "approval",
    ]
    label: str
    detail: str
    status: Literal["running", "completed", "failed"]


class PublishResult(BaseModel):
    """Final workflow output emitted by publisher."""

    report_id: str
    session_id: str = ""
    version: int = 1
    status: Literal["completed", "failed"] = "completed"
    trace_id: str = ""
    report: InfographicReport
    review_summary: ReviewSummary
    telemetry: RunTelemetry
    pdf_gcs_uri: str | None = None
    pdf_local_path: str | None = None
    pdf_available: bool = False
    recalled_memories: list[str] = Field(default_factory=list)


def _clamp_citation_ids(citation_ids: list[int], max_id: int) -> list[int]:
    if max_id <= 0:
        return []
    seen: set[int] = set()
    cleaned: list[int] = []
    for cid in citation_ids:
        if 1 <= cid <= max_id and cid not in seen:
            seen.add(cid)
            cleaned.append(cid)
    return cleaned


def materialize_infographic_report(
    draft: ConsolidatorReportDraft,
    sources: list[CitationSource],
) -> InfographicReport:
    """Convert a Gemini-safe ConsolidatorReportDraft into canonical InfographicReport JSON."""
    max_source_id = len(sources)
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")
    generated_date = (draft.generated_date or today_iso).strip()

    # Convert ChartSpecDraft -> Recharts-ready ChartSpec
    charts: list[ChartSpec] = []
    valid_chart_ids: set[str] = set()
    for idx, chart_draft in enumerate(draft.charts):
        chart_id = chart_draft.id.strip() or f"chart-{idx + 1}"
        x_key = chart_draft.x_key.strip() or "label"

        series: list[ChartSeries] = []
        for s_idx, s in enumerate(chart_draft.series):
            color = s.color.strip() if s.color and s.color.startswith("#") else CHART_PALETTE[
                s_idx % len(CHART_PALETTE)
            ]
            series.append(ChartSeries(key=s.key, label=s.label, color=color))

        data_rows: list[dict[str, Any]] = []
        discovered_keys: list[str] = []
        for row in chart_draft.rows:
            entry: dict[str, Any] = {x_key: row.x_value}
            for pv in row.values:
                entry[pv.key] = pv.value
                if pv.key not in discovered_keys:
                    discovered_keys.append(pv.key)
            data_rows.append(entry)

        if not series and discovered_keys:
            for s_idx, key in enumerate(discovered_keys):
                series.append(
                    ChartSeries(
                        key=key,
                        label=key.replace("_", " ").title(),
                        color=CHART_PALETTE[s_idx % len(CHART_PALETTE)],
                    )
                )

        if data_rows:
            valid_chart_ids.add(chart_id)
            charts.append(
                ChartSpec(
                    id=chart_id,
                    title=chart_draft.title,
                    subtitle=chart_draft.subtitle,
                    chart_type=chart_draft.chart_type,
                    x_key=x_key,
                    series=series,
                    data=data_rows,
                    unit=chart_draft.unit,
                    insight=chart_draft.insight,
                    citation_ids=_clamp_citation_ids(chart_draft.citation_ids, max_source_id),
                )
            )

    kpis = [
        k.model_copy(update={"citation_ids": _clamp_citation_ids(k.citation_ids, max_source_id)})
        for k in draft.kpis
    ]
    timeline = [
        t.model_copy(update={"citation_ids": _clamp_citation_ids(t.citation_ids, max_source_id)})
        for t in draft.timeline
    ]
    comparison_tables = [
        tbl.model_copy(
            update={"citation_ids": _clamp_citation_ids(tbl.citation_ids, max_source_id)}
        )
        for tbl in draft.comparison_tables
    ]
    valid_table_ids = {t.id for t in comparison_tables}

    sections = [
        sec.model_copy(
            update={
                "chart_ids": [cid for cid in sec.chart_ids if cid in valid_chart_ids],
                "table_ids": [tid for tid in sec.table_ids if tid in valid_table_ids],
                "citation_ids": _clamp_citation_ids(sec.citation_ids, max_source_id),
            }
        )
        for sec in draft.sections
    ]

    # Compute realistic reading time from word count (~220 wpm)
    word_count = len(draft.executive_summary.split())
    for sec in sections:
        word_count += len(sec.summary.split()) + len(sec.body_markdown.split())
    computed_reading_time = max(2, math.ceil(word_count / 220))
    reading_time = max(draft.reading_time_minutes, computed_reading_time)

    return InfographicReport(
        title=draft.title,
        subtitle=draft.subtitle,
        category=draft.category,
        generated_date=generated_date,
        reading_time_minutes=reading_time,
        executive_summary=draft.executive_summary,
        key_takeaways=draft.key_takeaways,
        kpis=kpis,
        charts=charts,
        timeline=timeline,
        comparison_tables=comparison_tables,
        sections=sections,
        methodology_and_limitations=draft.methodology_and_limitations,
        sources=sources,
    )
