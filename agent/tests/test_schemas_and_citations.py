"""Unit tests for canonical schemas, Gemini-safe schema validation, config, and citations."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.citations import (
    canonicalize_url,
    deduplicate_and_number_citations,
    extract_domain,
    extract_grounding_payload,
    select_top_citations,
)
from app.config import AgentSettings, build_gemini_model
from app.schemas import (
    ChartDataRowDraft,
    ChartPointValue,
    ChartSeries,
    ChartSpecDraft,
    CitationSource,
    ComparisonTable,
    ConsolidatorReportDraft,
    KeyTakeaway,
    KpiMetric,
    ReportSection,
    ResearchPlan,
    ReviewDecision,
    SectionCallout,
    SubTopicFindingsDraft,
    TimelineEvent,
    materialize_infographic_report,
)


def _assert_no_open_objects(schema: dict[str, Any], path: str = "$") -> None:
    """Ensure a Pydantic JSON schema contains no free-form dict[str, Any] objects for Gemini."""
    if not isinstance(schema, dict):
        return
    if schema.get("type") == "object":
        has_props = bool(schema.get("properties"))
        assert has_props, f"Open/empty object type found at {path}: {schema}"
    for key, val in schema.items():
        if isinstance(val, dict):
            _assert_no_open_objects(val, f"{path}.{key}")
        elif isinstance(val, list):
            for idx, item in enumerate(val):
                if isinstance(item, dict):
                    _assert_no_open_objects(item, f"{path}.{key}[{idx}]")


def test_llm_output_schemas_are_gemini_compatible() -> None:
    for model_cls in (
        ResearchPlan,
        SubTopicFindingsDraft,
        ConsolidatorReportDraft,
        ReviewDecision,
    ):
        json_schema = model_cls.model_json_schema()
        _assert_no_open_objects(json_schema, model_cls.__name__)


def test_config_keeps_helium_global_while_runtime_is_regional(monkeypatch) -> None:
    monkeypatch.setenv("GCP_PROJECT_ID", "example-gcp-project")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    monkeypatch.setenv("GEMINI_MODEL_ID", "gemini-helium")
    monkeypatch.setenv("GEMINI_MODEL_LOCATION", "global")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "TRUE")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "1234567890")

    cfg = AgentSettings.from_env()
    assert cfg.gcp_project_id == "example-gcp-project"
    assert cfg.gcp_region == "us-central1"
    assert cfg.gemini_model_id == "gemini-helium"
    assert cfg.gemini_model_location == "global"
    assert (
        cfg.agent_engine_resource_name
        == "projects/example-gcp-project/locations/us-central1/reasoningEngines/1234567890"
    )

    gemini_model = build_gemini_model(cfg)
    assert gemini_model.model == "gemini-helium"
    assert gemini_model.client_kwargs == {
        "vertexai": True,
        "location": "global",
        "project": "example-gcp-project",
    }
    assert gemini_model.retry_options is not None
    assert gemini_model.retry_options.attempts == 6
    assert gemini_model.retry_options.initial_delay == 5.0
    assert gemini_model.retry_options.max_delay == 60.0
    assert gemini_model.retry_options.http_status_codes == [429, 500, 502, 503, 504]


def test_citation_extraction_and_deduplication() -> None:
    grounding_obj = SimpleNamespace(
        web_search_queries=["Alphabet 2025 revenue", "Google Cloud operating margin"],
        grounding_chunks=[
            SimpleNamespace(
                web=SimpleNamespace(
                    uri="https://www.sec.gov/ix?doc=/Archives/edgar/10k.htm&utm_source=google",
                    title="Alphabet Inc. Form 10-K",
                    domain="sec.gov",
                )
            ),
            SimpleNamespace(
                web=SimpleNamespace(
                    uri="https://sec.gov/ix?doc=/Archives/edgar/10k.htm",
                    title="SEC Filing",
                    domain="sec.gov",
                )
            ),
            SimpleNamespace(
                web=SimpleNamespace(
                    uri="https://abc.xyz/investor/earnings/",
                    title="Alphabet Investor Relations",
                    domain="abc.xyz",
                )
            ),
        ],
        grounding_supports=[
            SimpleNamespace(
                segment=SimpleNamespace(text="Alphabet reported strong cloud expansion."),
                grounding_chunk_indices=[0, 2],
            )
        ],
    )

    raw_citations, queries = extract_grounding_payload(grounding_obj)
    assert queries == ["Alphabet 2025 revenue", "Google Cloud operating margin"]
    assert len(raw_citations) == 3
    assert canonicalize_url(raw_citations[0]["url"]).startswith("https://www.sec.gov")
    assert extract_domain("https://www.sec.gov/test") == "sec.gov"

    # Normalize www duplicate via same host
    raw_citations[0]["url"] = "https://sec.gov/ix?doc=/Archives/edgar/10k.htm&utm_source=google"
    deduped = deduplicate_and_number_citations(raw_citations)
    assert len(deduped) == 2
    assert [c.id for c in deduped] == [1, 2]
    assert deduped[0].title == "Alphabet Inc. Form 10-K"
    assert "cloud expansion" in deduped[0].snippet
    assert deduped[1].domain == "abc.xyz"


def test_select_top_citations_caps_and_diversifies_domains() -> None:
    many = [
        CitationSource(
            id=i + 1,
            title=f"High Signal Source Article {i + 1}" if i % 2 == 0 else f"S{i}",
            url=f"https://domain{i % 10}.example.com/article-{i}",
            domain=f"domain{i % 10}.example.com",
            snippet="Detailed factual evidence snippet supporting key quantitative trend."
            if i % 2 == 0
            else "",
            accessed_at="2026-03-01T00:00:00Z",
        )
        for i in range(60)
    ]
    capped = select_top_citations(many, max_citations=25, max_per_domain=3)
    assert len(capped) == 25
    assert [c.id for c in capped] == list(range(1, 26))
    # 5 even domains have snippets x max_per_domain=3 -> top 15 slots all have snippets
    assert all(len(c.snippet) >= 20 for c in capped[:15])
    # Domain diversity enforced
    from collections import Counter

    counts = Counter(c.domain for c in capped)
    assert max(counts.values()) <= 3


def test_materialize_infographic_report_converts_charts_and_clamps_citations() -> None:
    sources = [
        CitationSource(
            id=1,
            title="Alphabet 10-K",
            url="https://abc.xyz/10k",
            domain="abc.xyz",
            snippet="Revenue reached $350B.",
            accessed_at="2026-01-15T00:00:00Z",
        ),
        CitationSource(
            id=2,
            title="Cloud Report",
            url="https://cloud.google.com/report",
            domain="cloud.google.com",
            snippet="Cloud grew 30% YoY.",
            accessed_at="2026-01-15T00:00:00Z",
        ),
    ]

    draft = ConsolidatorReportDraft(
        title="Alphabet Inc. Fundamental Analysis",
        subtitle="AI scale, Search resilience, and Cloud operating leverage",
        category="Equity Research",
        generated_date="2026-03-01",
        reading_time_minutes=4,
        executive_summary="Alphabet maintains durable cash generation while scaling Cloud margins.",
        key_takeaways=[
            KeyTakeaway(title="Cloud Inflection", detail="Operating margin expanded rapidly.", impact="positive"),
            KeyTakeaway(title="Antitrust Overhang", detail="Regulatory remedies remain an active risk.", impact="risk"),
        ],
        kpis=[
            KpiMetric(
                label="Annual Revenue",
                value="$350.0B",
                delta="+13.9% YoY",
                trend="up",
                context="FY2024 consolidated revenue",
                citation_ids=[1, 99, 1],  # 99 invalid, 1 duplicated -> should clamp to [1]
            )
        ],
        charts=[
            ChartSpecDraft(
                id="rev-chart",
                title="Consolidated Revenue Trajectory",
                subtitle="Annual revenue ($B)",
                chart_type="bar",
                x_key="year",
                series=[ChartSeries(key="revenue", label="Revenue ($B)", color="")],
                rows=[
                    ChartDataRowDraft(x_value="2022", values=[ChartPointValue(key="revenue", value=282.8)]),
                    ChartDataRowDraft(x_value="2023", values=[ChartPointValue(key="revenue", value=307.4)]),
                    ChartDataRowDraft(x_value="2024", values=[ChartPointValue(key="revenue", value=350.0)]),
                ],
                unit="USD B",
                insight="Revenue accelerated in 2024 on Search and Cloud strength.",
                citation_ids=[1, 2, 42],
            )
        ],
        timeline=[
            TimelineEvent(
                date="2024-Q4",
                title="Cloud Run-Rate Milestone",
                description="Google Cloud crossed $48B annualized run rate.",
                significance="high",
                citation_ids=[2],
            )
        ],
        comparison_tables=[
            ComparisonTable(
                id="peer-table",
                title="Hyperscaler Peer Comparison",
                columns=["Company", "Revenue", "Operating Margin"],
                rows=[["Alphabet", "$350B", "32%"], ["Microsoft", "$245B", "44%"]],
                citation_ids=[1, 2],
            )
        ],
        sections=[
            ReportSection(
                id="sec-1",
                heading="Revenue & Segment Dynamics",
                summary="Broad-based growth across Search, YouTube, and Cloud.",
                body_markdown="Alphabet delivered **$350B** in revenue [1] with Cloud margins expanding [2].",
                callout=SectionCallout(type="insight", title="Margin Expansion", text="Cloud profitability inflected."),
                chart_ids=["rev-chart", "missing-chart"],
                table_ids=["peer-table", "missing-table"],
                citation_ids=[1, 2, 50],
            )
        ],
        methodology_and_limitations="Synthesized from verified filings and web grounding.",
    )

    report = materialize_infographic_report(draft, sources)
    assert report.kpis[0].citation_ids == [1]
    assert report.charts[0].citation_ids == [1, 2]
    assert report.charts[0].series[0].color.startswith("#")
    assert report.charts[0].data == [
        {"year": "2022", "revenue": 282.8},
        {"year": "2023", "revenue": 307.4},
        {"year": "2024", "revenue": 350.0},
    ]
    assert report.sections[0].chart_ids == ["rev-chart"]
    assert report.sections[0].table_ids == ["peer-table"]
    assert report.sections[0].citation_ids == [1, 2]
    assert len(report.sources) == 2
