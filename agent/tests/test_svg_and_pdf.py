"""Unit tests for inline SVG chart rendering and multi-page infographic PDF generation."""

from __future__ import annotations

import sys
import types

from app.pdf_generator import generate_report_pdf, render_report_html
from app.schemas import (
    ChartSeries,
    ChartSpec,
    CitationSource,
    ComparisonTable,
    InfographicReport,
    KeyTakeaway,
    KpiMetric,
    ReportSection,
    ReviewSummary,
    SectionCallout,
    TimelineEvent,
)
from app.svg_charts import render_chart_svg


def _sample_report() -> InfographicReport:
    return InfographicReport(
        title="Singapore's Road to Independence (1945–1965)",
        subtitle="Constitutional milestones, Merger tensions, and economic foundations",
        category="Historical Analysis",
        generated_date="2026-03-01",
        reading_time_minutes=7,
        executive_summary=(
            "Between 1945 and August 9, 1965, Singapore transitioned from British Crown Colony "
            "to self-governance, briefly merged into Malaysia, and emerged as a sovereign republic."
        ),
        key_takeaways=[
            KeyTakeaway(
                title="Rapid Constitutional Evolution",
                detail="Self-government in 1959 laid institutional foundations for sovereignty.",
                impact="positive",
            ),
            KeyTakeaway(
                title="Fiscal & Political Friction in Merger",
                detail="Disagreements over common market access and federal taxation accelerated separation.",
                impact="risk",
            ),
            KeyTakeaway(
                title="Export-Oriented Pivot",
                detail="Post-1965 industrialization rapidly diversified beyond entrepot trade.",
                impact="neutral",
            ),
        ],
        kpis=[
            KpiMetric(
                label="Independence Date",
                value="Aug 9, 1965",
                delta="23 months in Merger",
                trend="flat",
                context="Proclamation of Singapore",
                citation_ids=[1],
            ),
            KpiMetric(
                label="1965 GDP per Capita",
                value="$516",
                delta="+14% avg 1965–70",
                trend="up",
                context="Nominal USD at independence",
                citation_ids=[2],
            ),
        ],
        charts=[
            ChartSpec(
                id="gdp-bar",
                title="Early Economic Output",
                subtitle="GDP growth across transition years",
                chart_type="bar",
                x_key="year",
                series=[
                    ChartSeries(key="gdp", label="GDP ($M)", color="#2563EB"),
                    ChartSeries(key="exports", label="Exports ($M)", color="#0D9488"),
                ],
                data=[
                    {"year": "1960", "gdp": 704, "exports": 520},
                    {"year": "1963", "gdp": 917, "exports": 640},
                    {"year": "1965", "gdp": 974, "exports": 710},
                    {"year": "1970", "gdp": 1920, "exports": 1540},
                ],
                unit="USD M",
                insight="Output nearly doubled within five years of independence.",
                citation_ids=[2],
            ),
            ChartSpec(
                id="trade-line",
                title="Industrial Share Trajectory",
                subtitle="Manufacturing share of GDP (%)",
                chart_type="line",
                x_key="year",
                series=[ChartSeries(key="share", label="Manufacturing %", color="#7C3AED")],
                data=[
                    {"year": "1960", "share": 11.4},
                    {"year": "1965", "share": 15.2},
                    {"year": "1970", "share": 20.1},
                ],
                unit="%",
                insight="Manufacturing doubled its share within a decade.",
                citation_ids=[2],
            ),
            ChartSpec(
                id="pop-area",
                title="Urban Housing Expansion",
                subtitle="HDB units built (thousands)",
                chart_type="area",
                x_key="period",
                series=[ChartSeries(key="units", label="Units (K)", color="#0D9488")],
                data=[
                    {"period": "1960", "units": 1.7},
                    {"period": "1963", "units": 31.0},
                    {"period": "1965", "units": 54.4},
                ],
                unit="K units",
                insight="Public housing addressed acute post-war overcrowding.",
                citation_ids=[1],
            ),
            ChartSpec(
                id="sector-pie",
                title="1965 Economic Composition",
                subtitle="Sector share (%)",
                chart_type="pie",
                x_key="sector",
                series=[ChartSeries(key="pct", label="Share", color="#2563EB")],
                data=[
                    {"sector": "Commerce & Trade", "pct": 34},
                    {"sector": "Services", "pct": 31},
                    {"sector": "Manufacturing", "pct": 15},
                    {"sector": "Other", "pct": 20},
                ],
                unit="%",
                insight="Trade dominated GDP in 1965 prior to industrialization.",
                citation_ids=[2],
            ),
            ChartSpec(
                id="composed-trade",
                title="Trade Volume vs Growth Rate",
                subtitle="Combined volume and growth view",
                chart_type="composed",
                x_key="year",
                series=[
                    ChartSeries(key="volume", label="Volume", color="#2563EB"),
                    ChartSeries(key="growth", label="Growth %", color="#D97706"),
                ],
                data=[
                    {"year": "1963", "volume": 100, "growth": 6.5},
                    {"year": "1964", "volume": 96, "growth": -3.5},
                    {"year": "1965", "volume": 105, "growth": 7.4},
                ],
                unit="Index",
                insight="Confrontation dipped trade in 1964 before recovery in 1965.",
                citation_ids=[1, 2],
            ),
        ],
        timeline=[
            TimelineEvent(
                date="1959-06-03",
                title="Internal Self-Government",
                description="Singapore achieved full internal self-governance under a new constitution.",
                significance="high",
                citation_ids=[1],
            ),
            TimelineEvent(
                date="1963-09-16",
                title="Formation of Malaysia",
                description="Singapore merged with Malaya, Sabah, and Sarawak.",
                significance="high",
                citation_ids=[1],
            ),
            TimelineEvent(
                date="1965-08-09",
                title="Proclamation of Independence",
                description="Singapore became an independent sovereign republic.",
                significance="high",
                citation_ids=[1],
            ),
        ],
        comparison_tables=[
            ComparisonTable(
                id="const-table",
                title="Constitutional Phases (1955–1965)",
                columns=["Phase", "Years", "Defense & Foreign Affairs"],
                rows=[
                    ["Rendel Constitution", "1955–1959", "United Kingdom"],
                    ["Self-Government", "1959–1963", "United Kingdom"],
                    ["Federation of Malaysia", "1963–1965", "Federal Government (KL)"],
                    ["Republic of Singapore", "1965–Present", "Sovereign Singapore"],
                ],
                citation_ids=[1],
            )
        ],
        sections=[
            ReportSection(
                id="sec-merger",
                heading="From Self-Governance to Merger & Separation",
                summary="Constitutional negotiations and structural divergences between Singapore and Kuala Lumpur.",
                body_markdown=(
                    "Following the 1959 general election, Singapore pursued merger to secure a common market [1]. "
                    "However, political & economic tensions escalated through 1964–1965 [2]."
                ),
                callout=SectionCallout(
                    type="quote",
                    title="August 9, 1965",
                    text="Singapore shall forever be a sovereign democratic and independent nation.",
                ),
                chart_ids=["gdp-bar", "trade-line"],
                table_ids=["const-table"],
                citation_ids=[1, 2],
            )
        ],
        methodology_and_limitations="Compiled from historical archives and economic statistics.",
        sources=[
            CitationSource(
                id=1,
                title="National Archives of Singapore — Independence",
                url="https://www.nas.gov.sg/archivesonline/independence",
                domain="nas.gov.sg",
                snippet="Primary documents on the 1965 Separation Agreement.",
                accessed_at="2026-03-01T00:00:00Z",
            ),
            CitationSource(
                id=2,
                title="Department of Statistics Singapore — Historical Series",
                url="https://www.singstat.gov.sg/historical-gdp",
                domain="singstat.gov.sg",
                snippet="Historical national accounts series from 1960.",
                accessed_at="2026-03-01T00:00:00Z",
            ),
        ],
    )


def test_svg_charts_render_all_five_chart_types_and_escape_xml() -> None:
    report = _sample_report()
    for chart in report.charts:
        svg = render_chart_svg(chart)
        assert svg.startswith("<svg ")
        assert svg.endswith("</svg>")
        assert 'viewBox="0 0 680 275"' in svg

    empty_chart = ChartSpec(
        id="empty",
        title="A & B <Test>",
        subtitle="None",
        chart_type="bar",
        x_key="x",
        series=[],
        data=[],
    )
    svg_empty = render_chart_svg(empty_chart)
    assert "A &amp; B &lt;Test&gt;" in svg_empty


def test_render_report_html_embeds_svg_charts_and_editorial_blocks() -> None:
    report = _sample_report()
    review = ReviewSummary(
        verdict="approve",
        score=9.4,
        strengths=["Strong historical rigor"],
        gaps=[],
        targeted_search_queries=[],
        revision_instructions="",
        iterations=1,
    )
    html_doc = render_report_html(report, review_summary=review, version=2)
    assert "<!DOCTYPE html>" in html_doc
    assert html_doc.count("<svg ") == 5
    assert "Quality Review: 9.4/10" in html_doc
    assert "Version v2" in html_doc
    assert "National Archives of Singapore" in html_doc
    assert "Constitutional Phases" in html_doc
    assert "Chronological Timeline" in html_doc


def test_generate_report_pdf_produces_valid_pdf_binary() -> None:
    report = _sample_report()
    review = ReviewSummary(
        verdict="approve",
        score=9.2,
        strengths=["Comprehensive visuals"],
        gaps=[],
        targeted_search_queries=[],
        revision_instructions="",
        iterations=0,
    )
    pdf_bytes, engine = generate_report_pdf(report, review_summary=review, version=1)
    assert engine in ("weasyprint", "reportlab_fallback")
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes[-128:]
    assert len(pdf_bytes) > 2000


def test_generate_report_pdf_uses_weasyprint_when_available(monkeypatch) -> None:
    report = _sample_report()
    captured_html: list[str] = []

    class FakeHTML:
        def __init__(self, *, string: str) -> None:
            captured_html.append(string)

        def write_pdf(self) -> bytes:
            return b"%PDF-1.7\n%weasyprint-mock\n%%EOF"

    fake_mod = types.ModuleType("weasyprint")
    fake_mod.HTML = FakeHTML  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "weasyprint", fake_mod)

    pdf_bytes, engine = generate_report_pdf(report, version=1)
    assert engine == "weasyprint"
    assert pdf_bytes.startswith(b"%PDF-1.7")
    assert len(captured_html) == 1
    assert "<svg " in captured_html[0]
