"""Publication-quality multi-page infographic PDF generator.

Uses WeasyPrint (clean light-theme editorial HTML/CSS + crisp inline SVG charts) as the
primary engine. If native Pango/GLib C libraries are unavailable on a local development
machine without system packages, transparently falls back to a styled ReportLab vector PDF
renderer so PDF generation works in every environment.
"""

from __future__ import annotations

import html
import io
import logging
import re
from typing import Any

import markdown as md_lib

from .schemas import CHART_PALETTE, ChartSpec, InfographicReport, ReviewSummary
from .svg_charts import render_chart_svg

logger = logging.getLogger("research_agent.pdf_generator")


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _format_citations(citation_ids: list[int]) -> str:
    if not citation_ids:
        return ""
    pills = "".join(f'<span class="cite-pill">[{cid}]</span>' for cid in citation_ids)
    return f'<span class="cite-group">{pills}</span>'


def _markdown_to_html(body_markdown: str) -> str:
    rendered = md_lib.markdown(
        body_markdown or "",
        extensions=["tables", "fenced_code", "nl2br"],
    )
    # Turn inline [1], [2] markers into subtle styled citation badges
    return re.sub(r"\[(\d{1,3})\]", r'<span class="cite-pill">[\1]</span>', rendered)


def render_report_html(
    report: InfographicReport,
    *,
    review_summary: ReviewSummary | None = None,
    version: int = 1,
) -> str:
    """Render an InfographicReport into complete light-theme editorial HTML with inline SVG charts."""
    charts_by_id = {c.id: c for c in report.charts}
    tables_by_id = {t.id: t for t in report.comparison_tables}
    rendered_chart_ids: set[str] = set()
    rendered_table_ids: set[str] = set()

    review_badge = ""
    if review_summary is not None:
        review_badge = (
            f'<span class="meta-pill meta-score">'
            f"Quality Review: {review_summary.score:.1f}/10</span>"
        )

    # KPI Cards
    kpi_html = ""
    if report.kpis:
        cards = []
        for kpi in report.kpis[:6]:
            trend_symbol = {"up": "▲", "down": "▼", "flat": "●"}.get(kpi.trend, "●")
            trend_cls = f"trend-{kpi.trend}"
            cards.append(
                f"""
                <div class="kpi-card">
                  <div class="kpi-label">{_esc(kpi.label)}</div>
                  <div class="kpi-value">{_esc(kpi.value)}</div>
                  <div class="kpi-delta {trend_cls}">{trend_symbol} {_esc(kpi.delta)}</div>
                  <div class="kpi-context">{_esc(kpi.context)} {_format_citations(kpi.citation_ids)}</div>
                </div>
                """
            )
        kpi_html = f'<section class="kpi-grid">{"".join(cards)}</section>'

    # Key Takeaways
    takeaways_html = ""
    if report.key_takeaways:
        items = []
        for t in report.key_takeaways:
            impact_cls = f"impact-{t.impact}"
            impact_label = t.impact.upper()
            items.append(
                f"""
                <div class="takeaway-card {impact_cls}">
                  <div class="takeaway-header">
                    <span class="impact-badge">{_esc(impact_label)}</span>
                    <span class="takeaway-title">{_esc(t.title)}</span>
                  </div>
                  <p class="takeaway-detail">{_esc(t.detail)}</p>
                </div>
                """
            )
        takeaways_html = (
            '<section class="block">'
            '<h2 class="section-eyebrow">Key Takeaways</h2>'
            f'<div class="takeaway-grid">{"".join(items)}</div>'
            "</section>"
        )

    def _chart_block(chart: ChartSpec) -> str:
        rendered_chart_ids.add(chart.id)
        svg = render_chart_svg(chart)
        insight_html = (
            f'<div class="chart-insight"><strong>Analytical Insight:</strong> {_esc(chart.insight)} '
            f"{_format_citations(chart.citation_ids)}</div>"
            if chart.insight
            else ""
        )
        return f"""
        <figure class="visual-card">
          <div class="visual-header">
            <div>
              <h3 class="visual-title">{_esc(chart.title)}</h3>
              <p class="visual-subtitle">{_esc(chart.subtitle)}</p>
            </div>
            <span class="visual-type">{_esc(chart.chart_type.upper())}</span>
          </div>
          <div class="svg-wrap">{svg}</div>
          {insight_html}
        </figure>
        """

    def _table_block(table_id: str) -> str:
        tbl = tables_by_id.get(table_id)
        if tbl is None:
            return ""
        rendered_table_ids.add(tbl.id)
        ths = "".join(f"<th>{_esc(col)}</th>" for col in tbl.columns)
        trs = []
        for row in tbl.rows:
            tds = "".join(f"<td>{_esc(cell)}</td>" for cell in row)
            trs.append(f"<tr>{tds}</tr>")
        return f"""
        <div class="table-card">
          <div class="table-title">{_esc(tbl.title)} {_format_citations(tbl.citation_ids)}</div>
          <table class="data-table">
            <thead><tr>{ths}</tr></thead>
            <tbody>{"".join(trs)}</tbody>
          </table>
        </div>
        """

    # Sections
    sections_html_parts: list[str] = []
    for sec in report.sections:
        callout_html = ""
        if sec.callout is not None:
            callout_html = f"""
            <div class="callout callout-{_esc(sec.callout.type)}">
              <div class="callout-title">{_esc(sec.callout.title)}</div>
              <div class="callout-text">{_esc(sec.callout.text)}</div>
            </div>
            """
        sec_charts = "".join(
            _chart_block(charts_by_id[cid]) for cid in sec.chart_ids if cid in charts_by_id
        )
        sec_tables = "".join(_table_block(tid) for tid in sec.table_ids if tid in tables_by_id)
        sections_html_parts.append(
            f"""
            <section class="report-section">
              <h2 class="section-heading">{_esc(sec.heading)} {_format_citations(sec.citation_ids)}</h2>
              <p class="section-summary">{_esc(sec.summary)}</p>
              {callout_html}
              <div class="section-body">{_markdown_to_html(sec.body_markdown)}</div>
              {sec_charts}
              {sec_tables}
            </section>
            """
        )

    # Render any remaining charts/tables not explicitly referenced inside sections
    orphan_charts = "".join(
        _chart_block(c) for c in report.charts if c.id not in rendered_chart_ids
    )
    orphan_tables = "".join(
        _table_block(t.id) for t in report.comparison_tables if t.id not in rendered_table_ids
    )
    visuals_appendix = ""
    if orphan_charts or orphan_tables:
        visuals_appendix = (
            '<section class="report-section">'
            '<h2 class="section-heading">Data Visualizations & Comparisons</h2>'
            f"{orphan_charts}{orphan_tables}"
            "</section>"
        )

    # Chronological Timeline
    timeline_html = ""
    if report.timeline:
        t_items = []
        for ev in report.timeline:
            sig_cls = "sig-high" if ev.significance == "high" else "sig-medium"
            t_items.append(
                f"""
                <div class="timeline-item {sig_cls}">
                  <div class="timeline-date">{_esc(ev.date)}</div>
                  <div class="timeline-content">
                    <div class="timeline-title">{_esc(ev.title)} {_format_citations(ev.citation_ids)}</div>
                    <p class="timeline-desc">{_esc(ev.description)}</p>
                  </div>
                </div>
                """
            )
        timeline_html = (
            '<section class="report-section">'
            '<h2 class="section-heading">Chronological Timeline</h2>'
            f'<div class="timeline">{"".join(t_items)}</div>'
            "</section>"
        )

    # Methodology
    methodology_html = ""
    if report.methodology_and_limitations:
        methodology_html = (
            '<section class="methodology-box">'
            '<h2 class="section-eyebrow">Methodology & Limitations</h2>'
            f"<p>{_esc(report.methodology_and_limitations)}</p>"
            "</section>"
        )

    # Sources Appendix
    sources_html = ""
    if report.sources:
        src_rows = []
        for src in report.sources:
            snippet_part = (
                f'<div class="source-snippet">{_esc(src.snippet[:220])}</div>'
                if src.snippet
                else ""
            )
            src_rows.append(
                f"""
                <div class="source-row">
                  <span class="source-num">[{src.id}]</span>
                  <div class="source-info">
                    <div class="source-title">{_esc(src.title)}</div>
                    <div class="source-url">{_esc(src.domain)} · {_esc(src.url)}</div>
                    {snippet_part}
                  </div>
                </div>
                """
            )
        sources_html = (
            '<section class="sources-section">'
            '<h2 class="section-heading">Verified Sources & Citations</h2>'
            f'<div class="sources-list">{"".join(src_rows)}</div>'
            "</section>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{_esc(report.title)}</title>
<style>
  @page {{
    size: A4;
    margin: 18mm 16mm 20mm 16mm;
    @top-left {{
      content: "DeepResearch AI · {_esc(report.category)}";
      font-family: Inter, "Liberation Sans", sans-serif;
      font-size: 8.5pt;
      color: #64748B;
    }}
    @top-right {{
      content: "v{version} · {_esc(report.generated_date)}";
      font-family: Inter, "Liberation Sans", sans-serif;
      font-size: 8.5pt;
      color: #64748B;
    }}
    @bottom-left {{
      content: "Grounded with Vertex AI Gemini 4 Helium & Google Search";
      font-family: Inter, "Liberation Sans", sans-serif;
      font-size: 8pt;
      color: #94A3B8;
    }}
    @bottom-right {{
      content: "Page " counter(page) " of " counter(pages);
      font-family: Inter, "Liberation Sans", sans-serif;
      font-size: 8.5pt;
      color: #475569;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: Inter, "Liberation Sans", -apple-system, sans-serif;
    color: #0F172A;
    background: #FFFFFF;
    margin: 0;
    padding: 0;
    line-height: 1.55;
    font-size: 10pt;
  }}
  .hero {{
    background: linear-gradient(135deg, #F8FAFC 0%, #EFF6FF 100%);
    border: 1px solid #E2E8F0;
    border-top: 4px solid #2563EB;
    border-radius: 10px;
    padding: 20px 24px;
    margin-bottom: 18px;
  }}
  .category-pill {{
    display: inline-block;
    background: #DBEAFE;
    color: #1D4ED8;
    font-size: 8pt;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    padding: 3px 9px;
    border-radius: 999px;
    margin-bottom: 8px;
  }}
  .hero h1 {{
    margin: 0 0 6px 0;
    font-size: 20pt;
    line-height: 1.2;
    color: #0F172A;
    letter-spacing: -0.02em;
  }}
  .hero-subtitle {{
    margin: 0 0 12px 0;
    font-size: 11pt;
    color: #475569;
  }}
  .meta-bar {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    font-size: 8.5pt;
    color: #475569;
  }}
  .meta-pill {{
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 6px;
    padding: 2px 8px;
  }}
  .meta-score {{
    background: #ECFDF5;
    border-color: #A7F3D0;
    color: #047857;
    font-weight: 600;
  }}
  .exec-summary {{
    background: #F8FAFC;
    border-left: 3px solid #2563EB;
    border-radius: 0 8px 8px 0;
    padding: 14px 18px;
    margin-bottom: 16px;
  }}
  .section-eyebrow {{
    font-size: 9pt;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #2563EB;
    margin: 0 0 8px 0;
    font-weight: 700;
  }}
  .kpi-grid {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 18px;
  }}
  .kpi-card {{
    flex: 1 1 30%;
    min-width: 160px;
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 11px 13px;
    break-inside: avoid;
  }}
  .kpi-label {{ font-size: 8.5pt; color: #64748B; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; }}
  .kpi-value {{ font-size: 16pt; font-weight: 700; color: #0F172A; margin: 3px 0; }}
  .kpi-delta {{ font-size: 8.5pt; font-weight: 600; margin-bottom: 3px; }}
  .trend-up {{ color: #059669; }}
  .trend-down {{ color: #DC2626; }}
  .trend-flat {{ color: #475569; }}
  .kpi-context {{ font-size: 8pt; color: #64748B; }}
  .takeaway-grid {{
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-bottom: 18px;
  }}
  .takeaway-card {{
    border: 1px solid #E2E8F0;
    border-left-width: 4px;
    border-radius: 6px;
    padding: 9px 12px;
    break-inside: avoid;
    background: #FFFFFF;
  }}
  .impact-positive {{ border-left-color: #0D9488; }}
  .impact-neutral {{ border-left-color: #64748B; }}
  .impact-risk {{ border-left-color: #E11D48; }}
  .takeaway-header {{ display: flex; align-items: center; gap: 8px; margin-bottom: 3px; }}
  .impact-badge {{
    font-size: 7pt;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 4px;
    background: #F1F5F9;
    color: #334155;
  }}
  .takeaway-title {{ font-weight: 700; font-size: 9.5pt; color: #0F172A; }}
  .takeaway-detail {{ margin: 0; font-size: 9pt; color: #334155; }}
  .report-section {{ margin-top: 18px; }}
  .section-heading {{
    font-size: 13.5pt;
    color: #0F172A;
    border-bottom: 1.5px solid #E2E8F0;
    padding-bottom: 5px;
    margin: 0 0 8px 0;
    page-break-after: avoid;
  }}
  .section-summary {{
    font-size: 10pt;
    color: #475569;
    font-style: italic;
    margin: 0 0 10px 0;
  }}
  .section-body p {{ margin: 0 0 8px 0; color: #1E293B; }}
  .section-body ul, .section-body ol {{ margin: 4px 0 10px 18px; padding: 0; }}
  .section-body li {{ margin-bottom: 4px; }}
  .callout {{
    border-radius: 8px;
    padding: 10px 14px;
    margin: 10px 0 12px 0;
    border: 1px solid #E2E8F0;
    break-inside: avoid;
  }}
  .callout-insight {{ background: #EFF6FF; border-color: #BFDBFE; }}
  .callout-warning {{ background: #FFFBEB; border-color: #FDE68A; }}
  .callout-quote {{ background: #F5F3FF; border-color: #DDD6FE; }}
  .callout-stat {{ background: #ECFDF5; border-color: #A7F3D0; }}
  .callout-title {{ font-weight: 700; font-size: 9pt; margin-bottom: 3px; color: #0F172A; }}
  .callout-text {{ font-size: 9pt; color: #334155; }}
  .visual-card {{
    margin: 14px 0;
    padding: 14px 16px;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    background: #FFFFFF;
    break-inside: avoid;
  }}
  .visual-header {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 8px;
  }}
  .visual-title {{ margin: 0; font-size: 11pt; color: #0F172A; }}
  .visual-subtitle {{ margin: 2px 0 0 0; font-size: 8.5pt; color: #64748B; }}
  .visual-type {{
    font-size: 7pt;
    font-weight: 700;
    color: #2563EB;
    background: #EFF6FF;
    padding: 2px 7px;
    border-radius: 4px;
  }}
  .svg-wrap {{ margin: 4px 0; }}
  .chart-insight {{
    margin-top: 8px;
    padding-top: 8px;
    border-top: 1px solid #F1F5F9;
    font-size: 8.8pt;
    color: #475569;
    font-style: italic;
  }}
  .table-card {{
    margin: 14px 0;
    break-inside: avoid;
  }}
  .table-title {{ font-weight: 700; font-size: 10pt; margin-bottom: 6px; color: #0F172A; }}
  .data-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 8.5pt;
    border: 1px solid #E2E8F0;
  }}
  .data-table th {{
    background: #F8FAFC;
    color: #0F172A;
    font-weight: 700;
    text-align: left;
    padding: 7px 9px;
    border-bottom: 1.5px solid #CBD5E1;
  }}
  .data-table td {{
    padding: 6px 9px;
    border-bottom: 1px solid #E2E8F0;
    color: #334155;
  }}
  .data-table tbody tr:nth-child(even) {{ background: #F8FAFC; }}
  .timeline {{
    border-left: 2px solid #CBD5E1;
    margin-left: 8px;
    padding-left: 16px;
  }}
  .timeline-item {{
    position: relative;
    margin-bottom: 12px;
    break-inside: avoid;
  }}
  .timeline-date {{
    font-size: 8.5pt;
    font-weight: 700;
    color: #2563EB;
  }}
  .sig-high .timeline-date {{ color: #0D9488; }}
  .timeline-title {{ font-weight: 700; font-size: 9.5pt; color: #0F172A; }}
  .timeline-desc {{ margin: 2px 0 0 0; font-size: 8.8pt; color: #475569; }}
  .methodology-box {{
    margin-top: 18px;
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 12px 15px;
    font-size: 8.8pt;
    color: #475569;
    break-inside: avoid;
  }}
  .sources-section {{ margin-top: 20px; page-break-before: auto; }}
  .source-row {{
    display: flex;
    gap: 8px;
    margin-bottom: 7px;
    font-size: 8.3pt;
    break-inside: avoid;
  }}
  .source-num {{ font-weight: 700; color: #2563EB; min-width: 26px; }}
  .source-title {{ font-weight: 600; color: #0F172A; }}
  .source-url {{ color: #64748B; word-break: break-all; font-size: 7.8pt; }}
  .source-snippet {{ color: #475569; margin-top: 2px; }}
  .cite-pill {{
    display: inline-block;
    font-size: 7.5pt;
    font-weight: 700;
    color: #1D4ED8;
    background: #EFF6FF;
    border-radius: 3px;
    padding: 0 3px;
    margin-left: 2px;
    vertical-align: baseline;
  }}
</style>
</head>
<body>
  <header class="hero">
    <div class="category-pill">{_esc(report.category)}</div>
    <h1>{_esc(report.title)}</h1>
    <p class="hero-subtitle">{_esc(report.subtitle)}</p>
    <div class="meta-bar">
      <span class="meta-pill">Date: {_esc(report.generated_date)}</span>
      <span class="meta-pill">{report.reading_time_minutes} min read</span>
      <span class="meta-pill">{len(report.sources)} verified sources</span>
      <span class="meta-pill">{len(report.charts)} charts</span>
      <span class="meta-pill">Version v{version}</span>
      {review_badge}
    </div>
  </header>

  <section class="exec-summary">
    <h2 class="section-eyebrow">Executive Summary</h2>
    <p style="margin:0;color:#1E293B;">{_esc(report.executive_summary)}</p>
  </section>

  {kpi_html}
  {takeaways_html}
  {"".join(sections_html_parts)}
  {visuals_appendix}
  {timeline_html}
  {methodology_html}
  {sources_html}
</body>
</html>
"""


def _render_pdf_with_reportlab(
    report: InfographicReport,
    *,
    review_summary: ReviewSummary | None = None,
    version: int = 1,
) -> bytes:
    """Pure-Python vector PDF fallback when WeasyPrint native Pango libraries are unavailable."""
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.charts.lineplots import LinePlot
    from reportlab.graphics.charts.piecharts import Pie
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=report.title,
    )
    styles = getSampleStyleSheet()
    slate_900 = colors.HexColor("#0F172A")
    slate_600 = colors.HexColor("#475569")
    blue_600 = colors.HexColor("#2563EB")
    border_col = colors.HexColor("#E2E8F0")
    bg_light = colors.HexColor("#F8FAFC")

    title_style = ParagraphStyle(
        "HeroTitle", parent=styles["Title"], textColor=slate_900, fontSize=18, leading=22, alignment=0
    )
    subtitle_style = ParagraphStyle(
        "HeroSub", parent=styles["Normal"], textColor=slate_600, fontSize=10.5, leading=14, spaceAfter=8
    )
    h2_style = ParagraphStyle(
        "SectionH2",
        parent=styles["Heading2"],
        textColor=slate_900,
        fontSize=13,
        leading=16,
        spaceBefore=12,
        spaceAfter=4,
    )
    eyebrow_style = ParagraphStyle(
        "Eyebrow", parent=styles["Normal"], textColor=blue_600, fontSize=8.5, leading=11, fontName="Helvetica-Bold"
    )
    body_style = ParagraphStyle(
        "Body", parent=styles["Normal"], textColor=slate_900, fontSize=9.5, leading=14, spaceAfter=6
    )
    small_style = ParagraphStyle(
        "Small", parent=styles["Normal"], textColor=slate_600, fontSize=8.2, leading=11
    )

    story: list[Any] = []
    meta_bits = [
        f"{report.category.upper()}",
        f"v{version}",
        report.generated_date,
        f"{report.reading_time_minutes} min read",
        f"{len(report.sources)} sources",
    ]
    if review_summary is not None:
        meta_bits.append(f"Review {review_summary.score:.1f}/10")

    story.append(Paragraph(" · ".join(_esc(b) for b in meta_bits), eyebrow_style))
    story.append(Paragraph(_esc(report.title), title_style))
    story.append(Paragraph(_esc(report.subtitle), subtitle_style))
    story.append(Spacer(1, 6))

    story.append(Paragraph("EXECUTIVE SUMMARY", eyebrow_style))
    story.append(Paragraph(_esc(report.executive_summary), body_style))

    # KPIs table
    if report.kpis:
        kpi_rows = [["Metric", "Value", "Delta", "Context"]]
        for k in report.kpis[:6]:
            kpi_rows.append([k.label, k.value, f"{k.trend.upper()} {k.delta}", k.context])
        tbl = Table(kpi_rows, colWidths=[115, 70, 75, 220])
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), bg_light),
                    ("TEXTCOLOR", (0, 0), (-1, 0), slate_900),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.2),
                    ("GRID", (0, 0), (-1, -1), 0.5, border_col),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(Spacer(1, 6))
        story.append(tbl)

    # Takeaways
    if report.key_takeaways:
        story.append(Spacer(1, 8))
        story.append(Paragraph("KEY TAKEAWAYS", eyebrow_style))
        for t in report.key_takeaways:
            story.append(
                Paragraph(f"<b>[{_esc(t.impact.upper())}] {_esc(t.title)}:</b> {_esc(t.detail)}", body_style)
            )

    # Vector charts via ReportLab Graphics
    for chart in report.charts:
        story.append(Spacer(1, 8))
        story.append(Paragraph(_esc(chart.title), h2_style))
        if chart.subtitle:
            story.append(Paragraph(_esc(chart.subtitle), small_style))
        drawing = Drawing(460, 175)
        series_list = chart.series or []
        if chart.data and series_list:
            if chart.chart_type == "pie":
                pie = Pie()
                pie.x = 140
                pie.y = 20
                pie.width = 130
                pie.height = 130
                key = series_list[0].key
                vals = [float(r.get(key, 0) or 0) for r in chart.data]
                labels = [str(r.get(chart.x_key, ""))[:18] for r in chart.data]
                if any(v > 0 for v in vals):
                    pie.data = vals
                    pie.labels = labels
                    for i in range(len(vals)):
                        pie.slices[i].fillColor = colors.HexColor(CHART_PALETTE[i % len(CHART_PALETTE)])
                    drawing.add(pie)
            elif chart.chart_type in ("line", "area"):
                lp = LinePlot()
                lp.x = 45
                lp.y = 25
                lp.width = 390
                lp.height = 130
                lp_data = []
                for s_idx, s in enumerate(series_list[:4]):
                    pts = [(float(i), float(r.get(s.key, 0) or 0)) for i, r in enumerate(chart.data)]
                    lp_data.append(pts)
                    lp.lines[s_idx].strokeColor = colors.HexColor(
                        s.color if s.color.startswith("#") else CHART_PALETTE[s_idx % len(CHART_PALETTE)]
                    )
                lp.data = lp_data
                drawing.add(lp)
            else:
                bc = VerticalBarChart()
                bc.x = 45
                bc.y = 25
                bc.width = 390
                bc.height = 130
                bc.data = [
                    [float(r.get(s.key, 0) or 0) for r in chart.data]
                    for s in series_list[:4]
                ]
                bc.categoryAxis.categoryNames = [str(r.get(chart.x_key, ""))[:12] for r in chart.data]
                for s_idx, s in enumerate(series_list[:4]):
                    bc.bars[s_idx].fillColor = colors.HexColor(
                        s.color if s.color.startswith("#") else CHART_PALETTE[s_idx % len(CHART_PALETTE)]
                    )
                drawing.add(bc)
        else:
            drawing.add(String(120, 80, "No quantitative chart data"))
        story.append(drawing)
        if chart.insight:
            story.append(Paragraph(f"<i>Insight: {_esc(chart.insight)}</i>", small_style))

    # Sections
    for sec in report.sections:
        story.append(Paragraph(_esc(sec.heading), h2_style))
        if sec.summary:
            story.append(Paragraph(f"<i>{_esc(sec.summary)}</i>", small_style))
        for para in (sec.body_markdown or "").split("\n\n"):
            cleaned = para.strip().replace("#", "").strip()
            if cleaned:
                story.append(Paragraph(_esc(cleaned), body_style))

    # Comparison Tables
    for tbl_spec in report.comparison_tables:
        if not tbl_spec.columns:
            continue
        story.append(Paragraph(_esc(tbl_spec.title), h2_style))
        data = [tbl_spec.columns, *tbl_spec.rows]
        col_w = 480.0 / max(1, len(tbl_spec.columns))
        t = Table(data, colWidths=[col_w] * len(tbl_spec.columns))
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), bg_light),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.5, border_col),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(t)

    # Timeline
    if report.timeline:
        story.append(Paragraph("Chronological Timeline", h2_style))
        for ev in report.timeline:
            story.append(
                Paragraph(f"<b>{_esc(ev.date)} — {_esc(ev.title)}:</b> {_esc(ev.description)}", body_style)
            )

    # Sources
    if report.sources:
        story.append(Paragraph("Verified Sources & Citations", h2_style))
        for src in report.sources:
            story.append(
                Paragraph(f"<b>[{src.id}] {_esc(src.title)}</b> ({_esc(src.domain)}) — {_esc(src.url)}", small_style)
            )

    doc.build(story)
    return buf.getvalue()


def generate_report_pdf(
    report: InfographicReport,
    *,
    review_summary: ReviewSummary | None = None,
    version: int = 1,
) -> tuple[bytes, str]:
    """Generate a publication-quality multi-page infographic PDF.

    Returns ``(pdf_bytes, engine_used)`` where ``engine_used`` is ``"weasyprint"``
    or ``"reportlab_fallback"``.
    """
    html_doc = render_report_html(report, review_summary=review_summary, version=version)
    try:
        import weasyprint  # type: ignore[import-untyped]

        pdf_bytes = weasyprint.HTML(string=html_doc).write_pdf()
        if pdf_bytes and pdf_bytes.startswith(b"%PDF"):
            return pdf_bytes, "weasyprint"
    except (ImportError, OSError) as exc:
        logger.warning(
            "WeasyPrint native libraries unavailable (%s); using pure-Python ReportLab PDF fallback.",
            exc,
        )
    except Exception as exc:
        logger.warning("WeasyPrint rendering failed (%s); falling back to ReportLab.", exc)

    pdf_bytes = _render_pdf_with_reportlab(report, review_summary=review_summary, version=version)
    return pdf_bytes, "reportlab_fallback"
