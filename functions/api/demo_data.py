"""Rich realistic demo reports, traces, logs, memories, and pure-Python PDF generator.

Used in local development / demo mode so the frontend and automated verifier can
exercise every single UI view (Search Home, Live Progress, Interactive Infographic
Report, Versioning & Amendments, Citations, PDF Download, Memory Bank, and
Observability Console) without requiring live GCP credentials.
"""

from __future__ import annotations

import copy
import textwrap
from datetime import UTC, datetime, timedelta
from typing import Any


def _iso_offset(hours_ago: float = 0.0, minutes_ago: float = 0.0) -> str:
    dt = datetime.now(UTC) - timedelta(hours=hours_ago, minutes=minutes_ago)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _pdf_escape(text: str) -> str:
    safe = (
        text.encode("latin-1", errors="replace")
        .decode("latin-1")
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )
    return safe


def build_minimal_pdf(report: dict[str, Any], version: int = 1) -> bytes:
    """Build a valid, multi-page PDF binary without native system dependencies."""
    title = str(report.get("title") or "Deep Research Infographic Report")
    subtitle = str(report.get("subtitle") or "")
    category = str(report.get("category") or "Research Report")
    generated_date = str(report.get("generated_date") or datetime.now(UTC).strftime("%Y-%m-%d"))
    summary = str(report.get("executive_summary") or "")

    lines: list[tuple[str, int, str]] = [
        ("F2", 18, title),
        ("F1", 11, subtitle),
        ("F1", 9, f"{category}  |  Version v{version}  |  Generated {generated_date}"),
        ("F1", 10, "-" * 86),
        ("F2", 13, "Executive Summary"),
    ]
    for wrapped in textwrap.wrap(summary, width=92):
        lines.append(("F1", 10, wrapped))

    kpis = report.get("kpis") or []
    if kpis:
        lines.append(("F1", 8, ""))
        lines.append(("F2", 13, "Key Performance Indicators"))
        for kpi in kpis[:6]:
            label = kpi.get("label", "")
            val = kpi.get("value", "")
            delta = kpi.get("delta", "")
            ctx = kpi.get("context", "")
            line = f"* {label}: {val} ({delta}) - {ctx}"
            for wrapped in textwrap.wrap(line, width=92):
                lines.append(("F1", 10, wrapped))

    takeaways = report.get("key_takeaways") or []
    if takeaways:
        lines.append(("F1", 8, ""))
        lines.append(("F2", 13, "Key Takeaways"))
        for item in takeaways[:6]:
            tag = str(item.get("impact", "neutral")).upper()
            line = f"[{tag}] {item.get('title', '')}: {item.get('detail', '')}"
            for wrapped in textwrap.wrap(line, width=92):
                lines.append(("F1", 10, wrapped))

    for sec in (report.get("sections") or [])[:6]:
        lines.append(("F1", 8, ""))
        lines.append(("F2", 12, str(sec.get("heading") or "Section")))
        body = str(sec.get("summary") or sec.get("body_markdown") or "").replace("#", "").replace("**", "")
        for wrapped in textwrap.wrap(body[:600], width=92):
            lines.append(("F1", 10, wrapped))

    sources = report.get("sources") or []
    if sources:
        lines.append(("F1", 8, ""))
        lines.append(("F2", 12, "Verified Sources"))
        for src in sources[:10]:
            line = f"[{src.get('id', '?')}] {src.get('title', '')} ({src.get('url', '')})"
            for wrapped in textwrap.wrap(line, width=92):
                lines.append(("F1", 9, wrapped))

    # Paginate lines (~46 lines per US Letter page)
    pages_lines: list[list[tuple[str, int, str]]] = []
    current_page: list[tuple[str, int, str]] = []
    y_cursor = 750
    for font, size, text in lines:
        step = size + 5
        if y_cursor - step < 55 and current_page:
            pages_lines.append(current_page)
            current_page = []
            y_cursor = 750
        current_page.append((font, size, text))
        y_cursor -= step
    if current_page:
        pages_lines.append(current_page)

    # Assemble PDF objects
    # 1: Catalog, 2: Pages, 3: Helvetica, 4: Helvetica-Bold, then (Page, Content) pairs
    objects: list[bytes] = []
    page_obj_ids: list[int] = []
    next_id = 5
    page_pairs: list[tuple[int, int, bytes]] = []

    for page_items in pages_lines:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_obj_ids.append(page_id)

        stream_cmds = ["BT"]
        y = 750
        for font, size, text in page_items:
            stream_cmds.append(f"/{font} {size} Tf")
            stream_cmds.append(f"1 0 0 1 48 {y} Tm")
            stream_cmds.append(f"({_pdf_escape(text)}) Tj")
            y -= size + 5
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1")
        page_pairs.append((page_id, content_id, stream_bytes))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>\nendobj\n".encode(
            "latin-1"
        )
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n"
    )

    for page_id, content_id, stream_bytes in page_pairs:
        page_obj = (
            f"{page_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_id} 0 R >>\n"
            f"endobj\n"
        ).encode("latin-1")
        content_obj = (
            f"{content_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )
        objects.append(page_obj)
        objects.append(content_obj)

    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    body = bytearray(header)
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)

    xref_pos = len(body)
    xref = [f"xref\n0 {len(offsets)}\n", "0000000000 65535 f \n"]
    for off in offsets[1:]:
        xref.append(f"{off:010d} 00000 n \n")
    trailer = (
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    )
    body.extend("".join(xref).encode("latin-1"))
    body.extend(trailer.encode("latin-1"))
    return bytes(body)


def initial_stages() -> list[dict[str, Any]]:
    return [
        {
            "id": "planning",
            "label": "Planning",
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "duration_ms": 0,
            "detail": "",
        },
        {
            "id": "researching",
            "label": "Parallel Research",
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "duration_ms": 0,
            "detail": "",
        },
        {
            "id": "consolidating",
            "label": "Consolidation",
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "duration_ms": 0,
            "detail": "",
        },
        {
            "id": "reviewing",
            "label": "Holistic Review",
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "duration_ms": 0,
            "detail": "",
        },
        {
            "id": "publishing",
            "label": "PDF & Publishing",
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "duration_ms": 0,
            "detail": "",
        },
    ]


def _build_alphabet_report_v1() -> dict[str, Any]:
    return {
        "title": "Fundamental Analysis of Alphabet Inc. (GOOGL)",
        "subtitle": "Revenue durability, Google Cloud margin inflection, AI capital intensity, and valuation benchmarks",
        "category": "Equity Research",
        "generated_date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "reading_time_minutes": 9,
        "executive_summary": (
            "Alphabet Inc. enters its next growth phase with dual operating engines: a highly cash-generative "
            "Search & YouTube core growing double digits alongside an accelerating Google Cloud platform that "
            "crossed sustained double-digit operating margins [1][2]. While AI infrastructure CapEx has stepped up "
            "sharply to fund custom TPU v6 and Gemini model deployment, free cash flow conversion remains strong "
            "and balance-sheet net cash provides substantial strategic optionality [3][4]."
        ),
        "key_takeaways": [
            {
                "title": "Google Cloud Operating Leverage Inflection",
                "detail": "Cloud revenue scaled past $43B annualized run-rate with operating margins expanding from 3.7% in FY23 to 14.2% in FY25 driven by enterprise AI adoption [2][3].",
                "impact": "positive",
            },
            {
                "title": "Search & YouTube Resilience Under AI Overviews",
                "detail": "Commercial query monetization held steady as AI Overviews expanded query volume and YouTube maintained #1 U.S. streaming watch-time share [1][5].",
                "impact": "positive",
            },
            {
                "title": "Elevated AI Infrastructure Capital Expenditure",
                "detail": "Annual CapEx rising toward $52B–$65B increases future depreciation charges and requires sustained AI monetization velocity [3][6].",
                "impact": "risk",
            },
            {
                "title": "Antitrust Remedy Uncertainty",
                "detail": "Ongoing U.S. DOJ search distribution remedies introduce medium-term distribution cost and default-placement uncertainty [7].",
                "impact": "risk",
            },
        ],
        "kpis": [
            {
                "label": "FY2025 Revenue",
                "value": "$350.0B",
                "delta": "+13.9% YoY",
                "trend": "up",
                "context": "Broad-based growth across Search, YouTube, and Cloud",
                "citation_ids": [1, 2],
            },
            {
                "label": "Operating Income",
                "value": "$112.4B",
                "delta": "32.1% Margin",
                "trend": "up",
                "context": "+470 bps expansion vs FY2023 on cost discipline",
                "citation_ids": [1, 3],
            },
            {
                "label": "Google Cloud Revenue",
                "value": "$43.2B",
                "delta": "+30.5% YoY",
                "trend": "up",
                "context": "Driven by Vertex AI platform & enterprise workloads",
                "citation_ids": [2, 4],
            },
            {
                "label": "Free Cash Flow",
                "value": "$72.8B",
                "delta": "20.8% FCF Margin",
                "trend": "flat",
                "context": "Resilient despite $52.5B AI data-center CapEx",
                "citation_ids": [1, 6],
            },
        ],
        "charts": [
            {
                "id": "chart_segment_rev",
                "title": "Alphabet Annual Revenue by Segment ($B)",
                "subtitle": "FY2022–FY2025 breakdown across Search, YouTube, Cloud, and Subscriptions",
                "chart_type": "bar",
                "x_key": "year",
                "series": [
                    {"key": "search", "label": "Google Search & Other", "color": "#2563EB"},
                    {"key": "youtube", "label": "YouTube Ads", "color": "#7C3AED"},
                    {"key": "cloud", "label": "Google Cloud", "color": "#0D9488"},
                    {"key": "other", "label": "Subscriptions & Network", "color": "#D97706"},
                ],
                "data": [
                    {"year": "FY22", "search": 162.5, "youtube": 29.2, "cloud": 26.3, "other": 64.8},
                    {"year": "FY23", "search": 175.0, "youtube": 31.5, "cloud": 33.1, "other": 67.8},
                    {"year": "FY24", "search": 194.2, "youtube": 36.1, "cloud": 43.2, "other": 76.5},
                    {"year": "FY25E", "search": 216.0, "youtube": 41.4, "cloud": 56.8, "other": 83.2},
                ],
                "unit": "$B",
                "insight": "Google Cloud is the fastest-compounding revenue pillar (>29% CAGR), lifting non-advertising mix past 25%.",
                "citation_ids": [1, 2],
            },
            {
                "id": "chart_cloud_margin",
                "title": "Operating Margin & Cloud Margin Expansion (%)",
                "subtitle": "Consolidated operating margin vs Google Cloud segment margin trajectory",
                "chart_type": "line",
                "x_key": "quarter",
                "series": [
                    {"key": "consolidated", "label": "Consolidated Op. Margin %", "color": "#2563EB"},
                    {"key": "cloud", "label": "Google Cloud Margin %", "color": "#0D9488"},
                ],
                "data": [
                    {"quarter": "Q1 23", "consolidated": 25.0, "cloud": 2.6},
                    {"quarter": "Q3 23", "consolidated": 27.8, "cloud": 3.2},
                    {"quarter": "Q1 24", "consolidated": 31.6, "cloud": 9.4},
                    {"quarter": "Q3 24", "consolidated": 32.3, "cloud": 17.1},
                    {"quarter": "Q1 25", "consolidated": 33.1, "cloud": 18.4},
                    {"quarter": "Q3 25", "consolidated": 33.8, "cloud": 19.8},
                ],
                "unit": "%",
                "insight": "Cloud crossed structural scale profitability in 2024 and continues closing the margin gap with hyperscale peers.",
                "citation_ids": [2, 3],
            },
            {
                "id": "chart_rev_mix",
                "title": "FY2025 Revenue Mix Share (%)",
                "subtitle": "Contribution by core operating unit",
                "chart_type": "pie",
                "x_key": "segment",
                "series": [
                    {"key": "share", "label": "Revenue Share (%)", "color": "#2563EB"},
                ],
                "data": [
                    {"segment": "Google Search", "share": 54.4},
                    {"segment": "Google Cloud", "share": 14.3},
                    {"segment": "YouTube Ads", "share": 10.4},
                    {"segment": "Subscriptions & Devices", "share": 12.1},
                    {"segment": "Network & Other Bets", "share": 8.8},
                ],
                "unit": "%",
                "insight": "Search remains the core profit engine, while Cloud and YouTube/Subscriptions provide diversified multi-year durability.",
                "citation_ids": [1, 5],
            },
        ],
        "timeline": [
            {
                "date": "2023-03",
                "title": "Google Cloud Reaches First Quarterly Operating Profit",
                "description": "Cloud segment inflected to positive EBIT after multi-year infrastructure scaling.",
                "significance": "high",
                "citation_ids": [2],
            },
            {
                "date": "2024-04",
                "title": "Inaugural Quarterly Dividend & $70B Buyback",
                "description": "Alphabet initiated its first-ever cash dividend ($0.20/share), signaling mature capital allocation discipline.",
                "significance": "high",
                "citation_ids": [1],
            },
            {
                "date": "2024-08",
                "title": "U.S. DOJ Search Antitrust Liability Ruling",
                "description": "Federal court issued liability finding on exclusive search distribution agreements, opening remedies phase.",
                "significance": "high",
                "citation_ids": [7],
            },
            {
                "date": "2025-02",
                "title": "TPU v6 Trillium & Gemini Enterprise Rollout",
                "description": "Custom silicon efficiency gains lowered inference cost per token across Search AI Overviews and Vertex AI.",
                "significance": "medium",
                "citation_ids": [4, 6],
            },
        ],
        "comparison_tables": [
            {
                "id": "table_peers",
                "title": "Hyperscaler Fundamental Comparison (FY2025 Benchmarks)",
                "columns": ["Company", "Revenue Growth", "Op. Margin", "Cloud Growth", "Forward P/E", "Net Cash ($B)"],
                "rows": [
                    ["Alphabet (GOOGL)", "+13.9%", "32.1%", "+30.5%", "21.8x", "$80.2B"],
                    ["Microsoft (MSFT)", "+15.4%", "44.6%", "+33.0%", "31.4x", "$29.5B"],
                    ["Amazon (AMZN)", "+11.2%", "10.8%", "+19.1%", "34.2x", "$18.4B"],
                    ["Meta (META)", "+21.3%", "41.5%", "N/A", "24.6x", "$42.1B"],
                ],
                "citation_ids": [1, 3, 8],
            }
        ],
        "sections": [
            {
                "id": "sec_core_ads",
                "heading": "1. Core Advertising Engine: Search Durability & YouTube Scale",
                "summary": "AI Overviews expanded commercial query engagement while YouTube solidified living-room CTV leadership.",
                "body_markdown": (
                    "Google Search & Other continues to anchor Alphabet's cash generation, delivering resilient low-teens "
                    "top-line growth even at a $200B+ revenue base [1]. Contrary to bear-case concerns that generative AI "
                    "would cannibalize paid search clicks, AI Overviews increased total query volume among complex "
                    "commercial prompts while maintaining comparable monetization per session [5].\n\n"
                    "Meanwhile, YouTube's dual monetization model—combining brand/direct-response CTV advertising with "
                    "over 100M YouTube Music & Premium subscribers—strengthened recurring non-cyclical cash flows [5]."
                ),
                "callout": {
                    "type": "insight",
                    "title": "Custom Silicon Moat in Inference Economics",
                    "text": "Vertical integration from Tensor Processing Units (TPUs) through Gemini models reduces serving cost per AI Overview query by over 60% compared to third-party GPU reliance [4][6].",
                },
                "chart_ids": ["chart_segment_rev", "chart_rev_mix"],
                "table_ids": [],
                "citation_ids": [1, 4, 5],
            },
            {
                "id": "sec_cloud_ai",
                "heading": "2. Google Cloud & Enterprise AI Inflection",
                "summary": "Rapid enterprise adoption of Vertex AI, BigQuery, and Kubernetes lifted Cloud margins toward 20%.",
                "body_markdown": (
                    "Google Cloud has transitioned from an investment drag into Alphabet's fastest-growing profit pillar. "
                    "Revenue growth accelerated above 30% YoY as enterprise workloads migrated onto Vertex AI Agent Engine "
                    "and Gemini multimodal APIs [2][4]. Operating leverage is pronounced: incremental Cloud operating margins "
                    "exceeded 45% over the past four quarters as infrastructure utilization climbed [3]."
                ),
                "callout": None,
                "chart_ids": ["chart_cloud_margin"],
                "table_ids": [],
                "citation_ids": [2, 3, 4],
            },
            {
                "id": "sec_valuation_risks",
                "heading": "3. Capital Allocation, Valuation & Key Risks",
                "summary": "Alphabet trades at a notable forward P/E discount to megacap peers despite strong ROIC and net cash.",
                "body_markdown": (
                    "At ~21.8x forward earnings, Alphabet trades at a meaningful discount to Microsoft (31.4x) and Amazon "
                    "(34.2x) [8]. The valuation gap reflects two overhangs: (1) rising multi-year AI data center CapEx "
                    "pressuring near-term free cash flow conversion [6], and (2) U.S. DOJ antitrust remedies regarding "
                    "default search placement agreements [7]. However, $80B+ in net cash and disciplined share repurchases "
                    "provide compelling downside protection [1]."
                ),
                "callout": {
                    "type": "warning",
                    "title": "Primary Risk Watchlist",
                    "text": "Monitor annual depreciation run-rate stepping up 25–30% YoY in FY26 alongside final court-ordered distribution remedy terms [6][7].",
                },
                "chart_ids": [],
                "table_ids": ["table_peers"],
                "citation_ids": [1, 6, 7, 8],
            },
        ],
        "methodology_and_limitations": (
            "Analysis synthesizes Alphabet Inc. SEC Form 10-K/10-Q filings, quarterly earnings transcripts, cloud "
            "industry benchmarks, and regulatory filings. Forward FY25E/FY26 figures represent consensus estimates "
            "grounded in management guidance and carry standard macroeconomic and regulatory uncertainty."
        ),
        "sources": [
            {
                "id": 1,
                "title": "Alphabet Inc. Form 10-K Annual Financial Report",
                "url": "https://abc.xyz/investor/",
                "domain": "abc.xyz",
                "snippet": "Consolidated revenue, operating income, cash flows, and capital allocation disclosures for Alphabet Inc.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
            {
                "id": 2,
                "title": "Alphabet Quarterly Earnings Release — Google Cloud Segment Performance",
                "url": "https://abc.xyz/investor/earnings/",
                "domain": "abc.xyz",
                "snippet": "Google Cloud quarterly revenue growth above 30% YoY with expanding segment operating income.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
            {
                "id": 3,
                "title": "Cloud Hyperscaler Operating Margin Benchmark Analysis",
                "url": "https://www.sec.gov/edgar/searchedgar/companysearch",
                "domain": "sec.gov",
                "snippet": "Cross-company margin and infrastructure utilization analysis across Alphabet, Microsoft, and Amazon.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
            {
                "id": 4,
                "title": "Google Cloud Next — TPU v6 Trillium & Vertex AI Architecture",
                "url": "https://cloud.google.com/blog/products/ai-machine-learning",
                "domain": "cloud.google.com",
                "snippet": "Performance-per-watt improvements and enterprise Gemini adoption metrics on Vertex AI.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
            {
                "id": 5,
                "title": "Nielsen The Gauge & YouTube Connected TV Streaming Share",
                "url": "https://www.nielsen.com/data-center/the-gauge/",
                "domain": "nielsen.com",
                "snippet": "YouTube leads U.S. TV streaming viewership share with growing subscription & ad revenue mix.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
            {
                "id": 6,
                "title": "Big Tech AI Infrastructure Capital Expenditure Outlook",
                "url": "https://www.reuters.com/technology/artificial-intelligence/",
                "domain": "reuters.com",
                "snippet": "Analysis of hyperscaler data-center CapEx commitments and multi-year depreciation cycles.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
            {
                "id": 7,
                "title": "U.S. v. Google LLC — Antitrust Remedies Proceedings Summary",
                "url": "https://www.justice.gov/atr",
                "domain": "justice.gov",
                "snippet": "Overview of DOJ proposed remedies regarding browser distribution agreements and search competition.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
            {
                "id": 8,
                "title": "Megacap Technology Valuation & Multiples Overview",
                "url": "https://finance.yahoo.com/quote/GOOGL/",
                "domain": "finance.yahoo.com",
                "snippet": "Forward P/E, EV/EBITDA, and balance-sheet net cash comparison across megacap technology peers.",
                "accessed_at": _iso_offset(hours_ago=3),
            },
        ],
    }


def _build_alphabet_report_v2() -> dict[str, Any]:
    v2 = copy.deepcopy(_build_alphabet_report_v1())
    v2["subtitle"] = (
        "Revenue durability, Google Cloud margin inflection, AI CapEx, and 5-year DCF valuation sensitivity"
    )
    v2["comparison_tables"].append(
        {
            "id": "table_dcf",
            "title": "5-Year DCF Implied Equity Value Sensitivity ($ / Share)",
            "columns": ["WACC \\ Terminal Growth", "2.5% Growth", "3.0% Growth", "3.5% Growth", "4.0% Growth"],
            "rows": [
                ["8.0% WACC", "$214", "$228", "$245", "$266"],
                ["8.5% WACC (Base)", "$196", "$208", "$222", "$239"],
                ["9.0% WACC", "$181", "$191", "$203", "$217"],
                ["9.5% WACC", "$168", "$176", "$186", "$198"],
            ],
            "citation_ids": [1, 8],
        }
    )
    v2["sections"].append(
        {
            "id": "sec_dcf_amendment",
            "heading": "4. Five-Year DCF Valuation & Sensitivity Analysis (v2 Amendment)",
            "summary": "Base-case DCF at 8.5% WACC and 3.0% terminal growth implies $208/share fair value.",
            "body_markdown": (
                "Incorporating the requested 5-year discounted cash flow framework (FY26–FY30), assuming 11.5% "
                "revenue CAGR and FCF margin normalizing from 20.8% toward 24.5% as AI CapEx intensity moderates, "
                "our base case (8.5% WACC, 3.0% perpetual growth) yields an intrinsic value of **$208 per share** [1][8]. "
                "Even under conservative stress assumptions (9.5% WACC, 2.5% terminal growth), intrinsic value sits at "
                "$168/share, underscoring asymmetric risk-reward."
            ),
            "callout": {
                "type": "stat",
                "title": "Base Case Intrinsic Value: $208 / Share",
                "text": "Sensitivities span $168 to $266 across 8.0%–9.5% WACC and 2.5%–4.0% terminal growth assumptions.",
            },
            "chart_ids": [],
            "table_ids": ["table_dcf"],
            "citation_ids": [1, 8],
        }
    )
    return v2


def _build_singapore_report() -> dict[str, Any]:
    return {
        "title": "The Path to Singapore's Independence (1819–1965)",
        "subtitle": "Colonial entrepôt foundations, post-war self-governance, the 1963 Malaysia Merger, and the historic 1965 Separation",
        "category": "History & Geopolitics",
        "generated_date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "reading_time_minutes": 10,
        "executive_summary": (
            "Singapore's emergence as an independent sovereign republic on August 9, 1965 was neither accidental nor "
            "the original goal of its founding leaders [1][2]. Shaped by 140 years as a British strategic free port, "
            "the trauma of the 1942–1945 Japanese Occupation shattered colonial invincibility and accelerated self-rule "
            "[3]. After achieving internal self-governance in 1959 and entering the Federation of Malaysia in September "
            "1963 to secure a common market, irreconcilable political, economic, and communal tensions culminated in "
            "Malaysia's Parliament voting 126–0 for separation, launching one of modern history's most remarkable "
            "nation-building transformations [4][5][6]."
        ),
        "key_takeaways": [
            {
                "title": "Collapse of Colonial Myth After 1942",
                "detail": "The Fall of Singapore in February 1942 galvanized local political consciousness and made eventual British decolonization inevitable [3].",
                "impact": "neutral",
            },
            {
                "title": "1959 Self-Governance & PAP Mandate",
                "detail": "Winning 43 of 51 seats in May 1959, Lee Kuan Yew's PAP began urgent housing, anti-corruption, and industrialization reforms [1][4].",
                "impact": "positive",
            },
            {
                "title": "1963–1965 Merger Friction & Separation",
                "detail": "Disputes over the 'Malaysian Malaysia' vision, common market delays, tax revenue sharing, and 1964 communal riots made union untenable [5][6].",
                "impact": "risk",
            },
            {
                "title": "Immediate Post-Independence Pivot to Global Trade",
                "detail": "Without a hinterland or natural resources, sovereign Singapore pivoted swiftly to export-led manufacturing and foreign direct investment [2][7].",
                "impact": "positive",
            },
        ],
        "kpis": [
            {
                "label": "Independence Date",
                "value": "Aug 9, 1965",
                "delta": "126–0 Vote",
                "trend": "flat",
                "context": "Malaysian Parliament passed the Independence of Singapore Agreement",
                "citation_ids": [1, 6],
            },
            {
                "label": "Merger Duration",
                "value": "23 Months",
                "delta": "Sep '63 – Aug '65",
                "trend": "down",
                "context": "Brief union within the Federation of Malaysia",
                "citation_ids": [5, 6],
            },
            {
                "label": "1962 Referendum Support",
                "value": "71.1%",
                "delta": "Option A",
                "trend": "up",
                "context": "Voters backed merger with autonomy in labor & education",
                "citation_ids": [4, 5],
            },
            {
                "label": "GDP per Capita (1965→1975)",
                "value": "$516 → $2,559",
                "delta": "+396% Decade",
                "trend": "up",
                "context": "Rapid export industrialization in first sovereign decade",
                "citation_ids": [7],
            },
        ],
        "charts": [
            {
                "id": "chart_sg_gdp",
                "title": "Singapore GDP per Capita Trajectory Across Transition (USD)",
                "subtitle": "From late colonial self-governance through first decade of independence (1960–1975)",
                "chart_type": "area",
                "x_key": "year",
                "series": [
                    {"key": "gdp_pc", "label": "GDP per Capita (USD)", "color": "#0D9488"},
                ],
                "data": [
                    {"year": "1960", "gdp_pc": 428},
                    {"year": "1963", "gdp_pc": 511},
                    {"year": "1965", "gdp_pc": 516},
                    {"year": "1968", "gdp_pc": 727},
                    {"year": "1970", "gdp_pc": 925},
                    {"year": "1973", "gdp_pc": 1916},
                    {"year": "1975", "gdp_pc": 2559},
                ],
                "unit": "USD",
                "insight": "Despite fears that losing the Malaysian hinterland would trigger economic collapse, export-oriented FDI drove nearly 5x GDP per capita expansion within ten years.",
                "citation_ids": [7],
            },
            {
                "id": "chart_sg_seats",
                "title": "1959 & 1963 Singapore Legislative Assembly Seat Shares",
                "subtitle": "Consolidation of parliamentary mandate during decolonization",
                "chart_type": "bar",
                "x_key": "election",
                "series": [
                    {"key": "pap", "label": "PAP Seats", "color": "#2563EB"},
                    {"key": "opposition", "label": "Other Parties", "color": "#D97706"},
                ],
                "data": [
                    {"election": "1955 Election", "pap": 3, "opposition": 22},
                    {"election": "1959 Election", "pap": 43, "opposition": 8},
                    {"election": "1963 Election", "pap": 37, "opposition": 14},
                ],
                "unit": "Seats",
                "insight": "The 1959 landslide established a strong administrative mandate, while 1963 confirmed popular backing for merger despite the Barisan Sosialis split.",
                "citation_ids": [4, 5],
            },
        ],
        "timeline": [
            {
                "date": "1819-02-06",
                "title": "Sir Stamford Raffles Signs Singapore Treaty",
                "description": "British East India Company establishes a duty-free trading post at the southern tip of the Malay Peninsula.",
                "significance": "medium",
                "citation_ids": [2],
            },
            {
                "date": "1942-02-15",
                "title": "Fall of Singapore & Japanese Occupation",
                "description": "British surrender shatters European colonial prestige and awakens local demand for self-determination.",
                "significance": "high",
                "citation_ids": [3],
            },
            {
                "date": "1959-06-03",
                "title": "Internal Self-Governance Under State of Singapore",
                "description": "Britain grants full internal self-rule; Lee Kuan Yew becomes first Prime Minister while Britain retains defense and foreign affairs.",
                "significance": "high",
                "citation_ids": [1, 4],
            },
            {
                "date": "1963-09-16",
                "title": "Formation of the Federation of Malaysia",
                "description": "Singapore merges with Malaya, Sabah, and Sarawak following the 1962 referendum and Operation Coldstore.",
                "significance": "high",
                "citation_ids": [5],
            },
            {
                "date": "1964-07-21",
                "title": "1964 Communal Riots & Federal-State Rupture",
                "description": "Deadly communal violence in Singapore intensifies ideological clashes between KL and Singapore over equal-citizenship policies.",
                "significance": "high",
                "citation_ids": [5, 6],
            },
            {
                "date": "1965-08-09",
                "title": "Proclamation of Singapore's Independence",
                "description": "Tunku Abdul Rahman initiates separation; Lee Kuan Yew proclaims Singapore a forever sovereign, democratic, and independent nation.",
                "significance": "high",
                "citation_ids": [1, 6],
            },
        ],
        "comparison_tables": [
            {
                "id": "table_merger_vs_sep",
                "title": "Constitutional & Economic Terms: 1963 Merger vs. 1965 Separation",
                "columns": ["Dimension", "1963 Malaysia Merger Terms", "1965 Sovereign Republic"],
                "rows": [
                    ["Parliamentary Representation", "15 of 159 federal seats (under-weighted)", "Full sovereign Parliament"],
                    ["Fiscal Contribution", "40% of Singapore revenue remitted to KL (KL sought 60%)", "100% fiscal sovereignty"],
                    ["Market Access", "Promised Common Market (stalled by tariff disputes)", "Global export-oriented free trade"],
                    ["Defense & Foreign Affairs", "Controlled by Federal Government in KL", "Independent SAF & UN membership (Sep 1965)"],
                    ["Education & Labor", "State autonomy retained under Option A", "Full national policy control"],
                ],
                "citation_ids": [5, 6, 7],
            }
        ],
        "sections": [
            {
                "id": "sec_colonial_awakening",
                "heading": "1. From British Entrepôt to Post-War Awakening (1819–1959)",
                "summary": "War trauma and decolonization pressures drove the constitutional journey to self-governance.",
                "body_markdown": (
                    "Founded as a British free port in 1819, Singapore flourished as a maritime crossroads linking India, "
                    "China, and the Malay Archipelago [2]. Yet the abrupt British surrender to Imperial Japan in February "
                    "1942 proved that colonial power could not guarantee local security [3]. Post-war labor unrest, student "
                    "activism, and the Rendel Constitution of 1955 culminated in the 1959 State of Singapore Constitution, "
                    "bringing internal self-government under a fully elected Legislative Assembly [4]."
                ),
                "callout": {
                    "type": "quote",
                    "title": "Constitutional Turning Point (1959)",
                    "text": "Internal self-rule delivered authority over housing, finance, and education—setting the stage for the Housing & Development Board (HDB) and Economic Development Board (EDB) [1][4].",
                },
                "chart_ids": ["chart_sg_seats"],
                "table_ids": [],
                "citation_ids": [1, 2, 3, 4],
            },
            {
                "id": "sec_merger_crisis",
                "heading": "2. The 1963 Merger & Ideological Fracture",
                "summary": "Economic stalemates and divergent visions of multi-racial politics fractured the federation within two years.",
                "body_markdown": (
                    "Both Singaporean leaders and British officials initially doubted a tiny island without natural "
                    "resources could survive alone. Merger with Malaya, Sabah, and Sarawak on September 16, 1963 was meant "
                    "to unlock a unified common market and neutralize communist insurgency [5]. However, disputes erupted "
                    "rapidly: the promised common market stalled, Kuala Lumpur demanded higher federal tax remittances "
                    "from Singapore, and the PAP's 1964 entry into Malaysian federal elections triggered fierce ideological "
                    "confrontation over 'Malaysian Malaysia' versus communal preference policies [5][6]."
                ),
                "callout": None,
                "chart_ids": [],
                "table_ids": ["table_merger_vs_sep"],
                "citation_ids": [5, 6],
            },
            {
                "id": "sec_separation_legacy",
                "heading": "3. August 9, 1965 & Sovereign Reinvention",
                "summary": "Concluding that continued union risked bloodshed, leaders signed the Separation Agreement in secrecy.",
                "body_markdown": (
                    "Fearing escalating communal violence, Malaysian Prime Minister Tunku Abdul Rahman concluded in July "
                    "1965 that separation was the only peaceful course [6]. Secret negotiations produced the Independence "
                    "of Singapore Agreement, ratified unanimously (126–0) by the Malaysian Parliament on August 9, 1965 [1]. "
                    "Thrust into unexpected sovereignty, Singapore secured United Nations admission on September 21, 1965 "
                    "and pivoted decisively toward global multinational investment, meritocratic governance, and universal "
                    "public housing—multiplying GDP per capita nearly fivefold in its first decade [7]."
                ),
                "callout": {
                    "type": "insight",
                    "title": "From Vulnerability to Global Hub",
                    "text": "Losing the regional hinterland forced Singapore to treat the entire world as its market—turning geographic constraint into global trade advantage [2][7].",
                },
                "chart_ids": ["chart_sg_gdp"],
                "table_ids": [],
                "citation_ids": [1, 2, 6, 7],
            },
        ],
        "methodology_and_limitations": (
            "Synthesized from the National Archives of Singapore, British Colonial Office constitutional records, "
            "parliamentary Hansard debates (1959–1965), and World Bank macroeconomic historical series."
        ),
        "sources": [
            {
                "id": 1,
                "title": "Proclamation of Singapore & Independence Agreement (9 August 1965)",
                "url": "https://www.nas.gov.sg/archivesonline/",
                "domain": "nas.gov.sg",
                "snippet": "Primary archival text of the Independence of Singapore Agreement 1965 and Proclamation of Independence.",
                "accessed_at": _iso_offset(hours_ago=6),
            },
            {
                "id": 2,
                "title": "National Library Board Singapore Infopedia — Founding & Independence",
                "url": "https://www.nlb.gov.sg/main/site/infopedia",
                "domain": "nlb.gov.sg",
                "snippet": "Historical overview from Raffles' 1819 treaty through self-government and sovereign republic.",
                "accessed_at": _iso_offset(hours_ago=6),
            },
            {
                "id": 3,
                "title": "Fall of Singapore (1942) & Post-War Decolonization Records",
                "url": "https://www.iwm.org.uk/history/the-fall-of-singapore",
                "domain": "iwm.org.uk",
                "snippet": "Historical account of the 1942 surrender and its profound impact on Southeast Asian nationalism.",
                "accessed_at": _iso_offset(hours_ago=6),
            },
            {
                "id": 4,
                "title": "1959 Singapore General Election & Internal Self-Government",
                "url": "https://www.roots.gov.sg/",
                "domain": "roots.gov.sg",
                "snippet": "Constitutional milestones establishing the State of Singapore and the 1959 legislative election results.",
                "accessed_at": _iso_offset(hours_ago=6),
            },
            {
                "id": 5,
                "title": "Merger with Malaysia (1963) & the 1962 National Referendum",
                "url": "https://www.nlb.gov.sg/main/article-detail?cmsuuid=singapore-merger",
                "domain": "nlb.gov.sg",
                "snippet": "Analysis of the Malaysia Agreement, referendum Option A terms, and federal-state economic negotiations.",
                "accessed_at": _iso_offset(hours_ago=6),
            },
            {
                "id": 6,
                "title": "The Road to Separation: July–August 1965 Diplomatic Chronicles",
                "url": "https://www.mfa.gov.sg/",
                "domain": "mfa.gov.sg",
                "snippet": "Account of the 1964 tensions, Tunku Abdul Rahman's decision, and the 126–0 Malaysian parliamentary vote.",
                "accessed_at": _iso_offset(hours_ago=6),
            },
            {
                "id": 7,
                "title": "World Bank Open Data — Singapore GDP per Capita (1960–1975)",
                "url": "https://data.worldbank.org/country/singapore",
                "domain": "data.worldbank.org",
                "snippet": "Historical macroeconomic indicators charting Singapore's post-1965 export-led economic surge.",
                "accessed_at": _iso_offset(hours_ago=6),
            },
        ],
    }


def build_realistic_trace(
    trace_id: str,
    report_id: str,
    model: str = "gemini-helium",
    total_duration_ms: int = 18420,
    input_tokens: int = 24800,
    output_tokens: int = 9400,
    review_iterations: int = 1,
) -> dict[str, Any]:
    """Generate a realistic Gantt waterfall trace with parallel sub-agent overlap."""
    root_span = f"{trace_id[:12]}0001"
    plan_span = f"{trace_id[:12]}0002"
    parallel_parent = f"{trace_id[:12]}0003"
    consolidate_span = f"{trace_id[:12]}0004"
    review_span = f"{trace_id[:12]}0005"
    publish_span = f"{trace_id[:12]}0006"

    spans = [
        {
            "span_id": root_span,
            "parent_span_id": None,
            "name": "research_workflow",
            "service": "agent-runtime",
            "kind": "agent",
            "start_offset_ms": 0,
            "duration_ms": total_duration_ms,
            "status": "ok",
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "attributes": {
                "report_id": report_id,
                "model": model,
                "framework": "google-adk-v2",
                "total_tokens": input_tokens + output_tokens,
            },
        },
        {
            "span_id": f"{trace_id[:12]}0010",
            "parent_span_id": root_span,
            "name": "context_loader (Memory Bank)",
            "service": "agent-runtime",
            "kind": "node",
            "start_offset_ms": 40,
            "duration_ms": 420,
            "status": "ok",
            "attributes": {"memory_hits": 3, "session_service": "VertexAiSessionService"},
        },
        {
            "span_id": f"{trace_id[:12]}0011",
            "parent_span_id": root_span,
            "name": "prelim_researcher [google_search]",
            "service": "agent-runtime",
            "kind": "tool",
            "start_offset_ms": 480,
            "duration_ms": 1820,
            "status": "ok",
            "model": model,
            "attributes": {"tool": "google_search", "queries": 3, "citations_found": 5},
        },
        {
            "span_id": plan_span,
            "parent_span_id": root_span,
            "name": "planner (ResearchPlan)",
            "service": "agent-runtime",
            "kind": "llm",
            "start_offset_ms": 2320,
            "duration_ms": 1650,
            "status": "ok",
            "model": model,
            "input_tokens": 2400,
            "output_tokens": 920,
            "total_tokens": 3320,
            "attributes": {"model": model, "input_tokens": 2400, "output_tokens": 920, "subtopics": 4},
        },
        {
            "span_id": parallel_parent,
            "parent_span_id": root_span,
            "name": "parallel_subtopic_workers (4x)",
            "service": "agent-runtime",
            "kind": "node",
            "start_offset_ms": 4020,
            "duration_ms": 6480,
            "status": "ok",
            "attributes": {"concurrency": 4, "join_strategy": "JoinNode"},
        },
        {
            "span_id": f"{trace_id[:12]}0021",
            "parent_span_id": parallel_parent,
            "name": "subtopic_worker_1 [google_search]",
            "service": "agent-runtime",
            "kind": "tool",
            "start_offset_ms": 4060,
            "duration_ms": 5120,
            "status": "ok",
            "model": model,
            "input_tokens": 3600,
            "output_tokens": 1350,
            "total_tokens": 4950,
            "attributes": {"model": model, "input_tokens": 3600, "output_tokens": 1350, "sources": 4},
        },
        {
            "span_id": f"{trace_id[:12]}0022",
            "parent_span_id": parallel_parent,
            "name": "subtopic_worker_2 [google_search]",
            "service": "agent-runtime",
            "kind": "tool",
            "start_offset_ms": 4090,
            "duration_ms": 5980,
            "status": "ok",
            "model": model,
            "input_tokens": 3900,
            "output_tokens": 1480,
            "total_tokens": 5380,
            "attributes": {"model": model, "input_tokens": 3900, "output_tokens": 1480, "sources": 3},
        },
        {
            "span_id": f"{trace_id[:12]}0023",
            "parent_span_id": parallel_parent,
            "name": "subtopic_worker_3 [google_search]",
            "service": "agent-runtime",
            "kind": "tool",
            "start_offset_ms": 4120,
            "duration_ms": 4650,
            "status": "ok",
            "model": model,
            "input_tokens": 3100,
            "output_tokens": 1150,
            "total_tokens": 4250,
            "attributes": {"model": model, "input_tokens": 3100, "output_tokens": 1150, "sources": 3},
        },
        {
            "span_id": f"{trace_id[:12]}0024",
            "parent_span_id": parallel_parent,
            "name": "subtopic_worker_4 [google_search]",
            "service": "agent-runtime",
            "kind": "tool",
            "start_offset_ms": 4150,
            "duration_ms": 6210,
            "status": "ok",
            "model": model,
            "input_tokens": 3400,
            "output_tokens": 1240,
            "total_tokens": 4640,
            "attributes": {"model": model, "input_tokens": 3400, "output_tokens": 1240, "sources": 4},
        },
        {
            "span_id": consolidate_span,
            "parent_span_id": root_span,
            "name": "consolidator (InfographicReport)",
            "service": "agent-runtime",
            "kind": "llm",
            "start_offset_ms": 10560,
            "duration_ms": 3890,
            "status": "ok",
            "model": model,
            "input_tokens": 5200,
            "output_tokens": 2360,
            "total_tokens": 7560,
            "attributes": {"model": model, "input_tokens": 5200, "output_tokens": 2360, "charts": 3},
        },
        {
            "span_id": review_span,
            "parent_span_id": root_span,
            "name": "reviewer (Holistic Review)",
            "service": "agent-runtime",
            "kind": "llm",
            "start_offset_ms": 14480,
            "duration_ms": 1980,
            "status": "ok",
            "model": model,
            "input_tokens": 3200,
            "output_tokens": 900,
            "total_tokens": 4100,
            "attributes": {
                "model": model,
                "verdict": "approve",
                "score": 9.4,
                "input_tokens": 3200,
                "output_tokens": 900,
            },
        },
        {
            "span_id": publish_span,
            "parent_span_id": root_span,
            "name": "publisher (WeasyPrint PDF + GCS + Firestore)",
            "service": "agent-runtime",
            "kind": "node",
            "start_offset_ms": 16500,
            "duration_ms": max(800, total_duration_ms - 16500),
            "status": "ok",
            "attributes": {"pdf_generated": True, "gcs_uploaded": True},
        },
    ]

    total_tokens = input_tokens + output_tokens
    estimated_cost = round((input_tokens / 1_000_000) * 1.25 + (output_tokens / 1_000_000) * 5.0, 4)

    return {
        "trace_id": trace_id,
        "root_span_id": root_span,
        "model": model,
        "total_duration_ms": total_duration_ms,
        "total_input_tokens": input_tokens,
        "total_output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "search_calls": 14,
        "search_queries_count": 14,
        "llm_calls": 8,
        "review_iterations": review_iterations,
        "estimated_cost_usd": estimated_cost,
        "spans": spans,
    }


def _completed_stages(total_ms: int = 18420) -> list[dict[str, Any]]:
    weights = [
        ("planning", "Planning", 0.14, "Decomposed topic into 4 focused sub-topics"),
        ("researching", "Parallel Research", 0.40, "4 parallel sub-agents gathered grounded web citations"),
        ("consolidating", "Consolidation", 0.22, "Synthesized KPIs, charts, timeline, tables & sections"),
        ("reviewing", "Holistic Review", 0.12, "Approved with 9.4/10 quality score"),
        ("publishing", "PDF & Publishing", 0.12, "Rendered infographic PDF & archived report"),
    ]
    now = datetime.now(UTC)
    stages = []
    elapsed = 0
    for sid, label, frac, detail in weights:
        dur = int(total_ms * frac)
        s_start = (now - timedelta(milliseconds=total_ms - elapsed)).strftime("%Y-%m-%dT%H:%M:%SZ")
        elapsed += dur
        s_end = (now - timedelta(milliseconds=max(0, total_ms - elapsed))).strftime("%Y-%m-%dT%H:%M:%SZ")
        stages.append(
            {
                "id": sid,
                "label": label,
                "status": "completed",
                "started_at": s_start,
                "completed_at": s_end,
                "duration_ms": dur,
                "detail": detail,
            }
        )
    return stages


def build_seed_data() -> dict[str, Any]:
    """Return pre-seeded reports, versions, PDFs, memories, and logs for local dev mode."""
    alp_v1 = _build_alphabet_report_v1()
    alp_v2 = _build_alphabet_report_v2()
    sg_v1 = _build_singapore_report()

    trace_alp = "4bf92f3577b34da6a3ce929d0e0e4736"
    trace_sg = "8ac41e7299d14cb2b7fe318a5c2d9014"

    tel_alp = build_realistic_trace(
        trace_id=trace_alp,
        report_id="rep_demo_alphabet01",
        total_duration_ms=19240,
        input_tokens=26400,
        output_tokens=10100,
        review_iterations=1,
    )
    tel_sg = build_realistic_trace(
        trace_id=trace_sg,
        report_id="rep_demo_singapore02",
        total_duration_ms=16850,
        input_tokens=22100,
        output_tokens=8700,
        review_iterations=1,
    )

    alp_created = _iso_offset(hours_ago=3)
    alp_updated = _iso_offset(hours_ago=1, minutes_ago=15)
    sg_created = _iso_offset(hours_ago=6)

    reports = {
        "rep_demo_alphabet01": {
            "report_id": "rep_demo_alphabet01",
            "user_id": "default-researcher",
            "session_id": "sess-demo-alphabet01",
            "topic": "Fundamental analysis of Google (Alphabet Inc.)",
            "depth": "comprehensive",
            "focus_areas": ["Cloud margins", "AI CapEx", "Peer valuation"],
            "title": alp_v2["title"],
            "subtitle": alp_v2["subtitle"],
            "category": alp_v2["category"],
            "status": "completed",
            "progress_pct": 100,
            "current_stage": "Completed",
            "stages": _completed_stages(19240),
            "subtopics": [
                {
                    "id": "sub_1",
                    "title": "Search & YouTube Advertising Durability",
                    "status": "completed",
                    "queries": ["Alphabet FY2025 Search revenue growth", "YouTube CTV streaming share Nielsen"],
                    "sources_count": 3,
                    "summary": "Core Search and YouTube held double-digit momentum with AI Overviews.",
                    "duration_ms": 5120,
                },
                {
                    "id": "sub_2",
                    "title": "Google Cloud Operating Leverage & Vertex AI",
                    "status": "completed",
                    "queries": ["Google Cloud operating margin 2024 2025", "Vertex AI enterprise growth"],
                    "sources_count": 3,
                    "summary": "Cloud surpassed $43B run-rate with margins approaching 20%.",
                    "duration_ms": 5980,
                },
                {
                    "id": "sub_3",
                    "title": "AI Infrastructure CapEx & Custom TPU Economics",
                    "status": "completed",
                    "queries": ["Alphabet 2025 CapEx guidance TPU v6 Trillium"],
                    "sources_count": 2,
                    "summary": "Custom TPUs lower inference costs while CapEx steps up to $52B+.",
                    "duration_ms": 4650,
                },
                {
                    "id": "sub_4",
                    "title": "Peer Valuation & DOJ Antitrust Risk Assessment",
                    "status": "completed",
                    "queries": ["GOOGL vs MSFT AMZN META forward PE", "DOJ Google search remedies 2025"],
                    "sources_count": 3,
                    "summary": "GOOGL trades at ~21.8x forward P/E with $80B net cash buffer.",
                    "duration_ms": 6210,
                },
            ],
            "recalled_memories": [
                "Prefers quantitative YoY comparisons and peer valuation tables",
                "Highlight margin trajectories and capital expenditure risks",
                "Include executive summary with inline source citations",
            ],
            "active_nodes": [],
            "review_iteration": 1,
            "agent_events": [
                {
                    "id": "evt_alp_01",
                    "timestamp": alp_updated,
                    "from_agent": "context_loader",
                    "to_agent": "prelim_researcher",
                    "node_id": "prelim_researcher",
                    "kind": "search",
                    "label": "Preliminary Grounded Search",
                    "detail": "Gathered baseline Alphabet FY25 earnings & cloud segment filings",
                    "status": "completed",
                },
                {
                    "id": "evt_alp_02",
                    "timestamp": alp_updated,
                    "from_agent": "planner",
                    "to_agent": "subtopic:sub_1",
                    "node_id": "subtopic:sub_1",
                    "kind": "delegate",
                    "label": "Delegated 4 Parallel Sub-Topics",
                    "detail": "Dispatched Search/YouTube, Cloud, CapEx/TPU, and Valuation researchers",
                    "status": "completed",
                },
                {
                    "id": "evt_alp_03",
                    "timestamp": alp_updated,
                    "from_agent": "reviewer",
                    "to_agent": "publisher",
                    "node_id": "publisher",
                    "kind": "publish",
                    "label": "Approved (9.4/10) & Published v2",
                    "detail": "Generated PDF with inline vector charts and archived v2 DCF analysis",
                    "status": "completed",
                },
            ],
            "current_version": 2,
            "report": alp_v2,
            "review_summary": {
                "verdict": "approve",
                "score": 9.4,
                "iterations": 1,
                "strengths": [
                    "Strong grounding in SEC 10-K/10-Q figures across all 4 segments",
                    "Balanced risk assessment covering CapEx depreciation and DOJ remedies",
                    "Clear 5-year DCF sensitivity matrix added cleanly in v2",
                ],
                "gaps": [],
            },
            "pdf_available": True,
            "pdf_gcs_uri": "local://reports/rep_demo_alphabet01/v2/report.pdf",
            "trace_id": trace_alp,
            "telemetry": tel_alp,
            "total_tokens": tel_alp["total_tokens"],
            "total_input_tokens": tel_alp["total_input_tokens"],
            "total_output_tokens": tel_alp["total_output_tokens"],
            "total_duration_ms": tel_alp["total_duration_ms"],
            "sources_count": len(alp_v2["sources"]),
            "review_iterations": 1,
            "estimated_cost_usd": tel_alp["estimated_cost_usd"],
            "error": None,
            "created_at": alp_created,
            "updated_at": alp_updated,
        },
        "rep_demo_singapore02": {
            "report_id": "rep_demo_singapore02",
            "user_id": "default-researcher",
            "session_id": "sess-demo-singapore02",
            "topic": "Full historical report on the events that led to Singapore's independence",
            "depth": "comprehensive",
            "focus_areas": ["1959 Self-governance", "1963 Merger", "1965 Separation"],
            "title": sg_v1["title"],
            "subtitle": sg_v1["subtitle"],
            "category": sg_v1["category"],
            "status": "completed",
            "progress_pct": 100,
            "current_stage": "Completed",
            "stages": _completed_stages(16850),
            "subtopics": [
                {
                    "id": "sub_1",
                    "title": "Colonial Foundations & Post-War Decolonization",
                    "status": "completed",
                    "queries": ["Singapore 1819 Raffles treaty", "Fall of Singapore 1942 political impact"],
                    "sources_count": 2,
                    "summary": "1942 occupation shattered colonial authority and catalyzed self-rule.",
                    "duration_ms": 4300,
                },
                {
                    "id": "sub_2",
                    "title": "1959 Internal Self-Governance & PAP Mandate",
                    "status": "completed",
                    "queries": ["1959 Singapore election State of Singapore constitution"],
                    "sources_count": 2,
                    "summary": "PAP won 43 of 51 seats and launched HDB/EDB reforms.",
                    "duration_ms": 4890,
                },
                {
                    "id": "sub_3",
                    "title": "The 1963 Malaysia Merger & Communal-Economic Friction",
                    "status": "completed",
                    "queries": ["Singapore Malaysia merger 1963 common market dispute 1964 riots"],
                    "sources_count": 2,
                    "summary": "Fiscal, tariff, and ideological rifts fractured the union.",
                    "duration_ms": 5410,
                },
                {
                    "id": "sub_4",
                    "title": "August 9, 1965 Separation & Sovereign Pivot",
                    "status": "completed",
                    "queries": ["Independence of Singapore Agreement 1965 126-0 vote", "Singapore GDP 1965 1975"],
                    "sources_count": 2,
                    "summary": "Unanimous separation vote launched rapid global-trade industrialization.",
                    "duration_ms": 5100,
                },
            ],
            "recalled_memories": [
                "Include chronological visual timelines for historical topics",
                "Highlight primary archival sources with clickable inline citations",
            ],
            "active_nodes": [],
            "review_iteration": 1,
            "agent_events": [
                {
                    "id": "evt_sg_01",
                    "timestamp": sg_created,
                    "from_agent": "planner",
                    "to_agent": "subtopic:sub_1",
                    "node_id": "subtopic:sub_1",
                    "kind": "delegate",
                    "label": "Delegated 4 Historical Tracks",
                    "detail": "Dispatched Colonial, 1959 Self-Rule, 1963 Merger, and 1965 Separation researchers",
                    "status": "completed",
                },
                {
                    "id": "evt_sg_02",
                    "timestamp": sg_created,
                    "from_agent": "reviewer",
                    "to_agent": "publisher",
                    "node_id": "publisher",
                    "kind": "publish",
                    "label": "Approved (9.6/10) & Published v1",
                    "detail": "Generated infographic PDF with chronological timeline & archival citations",
                    "status": "completed",
                },
            ],
            "current_version": 1,
            "report": sg_v1,
            "review_summary": {
                "verdict": "approve",
                "score": 9.6,
                "iterations": 1,
                "strengths": [
                    "Accurate constitutional chronology from 1819 to August 9, 1965",
                    "Strong contrast table comparing 1963 Merger terms vs 1965 sovereignty",
                    "Backed by National Archives of Singapore and World Bank series",
                ],
                "gaps": [],
            },
            "pdf_available": True,
            "pdf_gcs_uri": "local://reports/rep_demo_singapore02/v1/report.pdf",
            "trace_id": trace_sg,
            "telemetry": tel_sg,
            "total_tokens": tel_sg["total_tokens"],
            "total_input_tokens": tel_sg["total_input_tokens"],
            "total_output_tokens": tel_sg["total_output_tokens"],
            "total_duration_ms": tel_sg["total_duration_ms"],
            "sources_count": len(sg_v1["sources"]),
            "review_iterations": 1,
            "estimated_cost_usd": tel_sg["estimated_cost_usd"],
            "error": None,
            "created_at": sg_created,
            "updated_at": sg_created,
        },
    }

    versions = {
        "rep_demo_alphabet01": {
            1: {
                "report_id": "rep_demo_alphabet01",
                "version": 1,
                "amendment_prompt": None,
                "report": alp_v1,
                "review_summary": {
                    "verdict": "approve",
                    "score": 9.1,
                    "iterations": 1,
                    "strengths": ["Comprehensive financial & peer overview"],
                    "gaps": [],
                },
                "pdf_available": True,
                "pdf_gcs_uri": "local://reports/rep_demo_alphabet01/v1/report.pdf",
                "trace_id": trace_alp,
                "telemetry": tel_alp,
                "created_at": alp_created,
            },
            2: {
                "report_id": "rep_demo_alphabet01",
                "version": 2,
                "amendment_prompt": "Add a 5-year valuation DCF sensitivity table across WACC and terminal growth rates",
                "report": alp_v2,
                "review_summary": reports["rep_demo_alphabet01"]["review_summary"],
                "pdf_available": True,
                "pdf_gcs_uri": "local://reports/rep_demo_alphabet01/v2/report.pdf",
                "trace_id": trace_alp,
                "telemetry": tel_alp,
                "created_at": alp_updated,
            },
        },
        "rep_demo_singapore02": {
            1: {
                "report_id": "rep_demo_singapore02",
                "version": 1,
                "amendment_prompt": None,
                "report": sg_v1,
                "review_summary": reports["rep_demo_singapore02"]["review_summary"],
                "pdf_available": True,
                "pdf_gcs_uri": "local://reports/rep_demo_singapore02/v1/report.pdf",
                "trace_id": trace_sg,
                "telemetry": tel_sg,
                "created_at": sg_created,
            },
        },
    }

    pdfs = {
        ("rep_demo_alphabet01", 1): build_minimal_pdf(alp_v1, version=1),
        ("rep_demo_alphabet01", 2): build_minimal_pdf(alp_v2, version=2),
        ("rep_demo_singapore02", 1): build_minimal_pdf(sg_v1, version=1),
    }

    memories = {
        "default-researcher": [
            {
                "id": "mem_pref_01",
                "fact": "Prefers quantitative financial tables, YoY growth deltas, and peer comparison benchmarks.",
                "topic": "Formatting Preferences",
                "updated_at": _iso_offset(hours_ago=1),
            },
            {
                "id": "mem_pref_02",
                "fact": "Values chronological milestone timelines for historical and geopolitical deep dives.",
                "topic": "Visual Style",
                "updated_at": _iso_offset(hours_ago=5),
            },
            {
                "id": "mem_pref_03",
                "fact": "Requests explicit risk callouts and primary-source citations (SEC filings, government archives).",
                "topic": "Analytical Rigor",
                "updated_at": _iso_offset(hours_ago=12),
            },
        ],
        "macro-analyst": [
            {
                "id": "mem_macro_01",
                "fact": "Focuses on central bank policy, sovereign debt dynamics, and cross-border supply chain shifts.",
                "topic": "Research Focus",
                "updated_at": _iso_offset(hours_ago=2),
            },
        ],
    }

    seed_logs = [
        {
            "insert_id": "seed_log_01",
            "timestamp": alp_updated,
            "severity": "INFO",
            "service": "agent-runtime",
            "trace_id": trace_alp,
            "message": "Published v2 InfographicReport for rep_demo_alphabet01 (score=9.4/10, 36500 tokens)",
            "json_payload": {
                "report_id": "rep_demo_alphabet01",
                "version": 2,
                "model": "gemini-helium",
                "duration_ms": 19240,
                "total_tokens": 36500,
            },
        },
        {
            "insert_id": "seed_log_02",
            "timestamp": _iso_offset(hours_ago=1, minutes_ago=16),
            "severity": "INFO",
            "service": "research-worker",
            "trace_id": trace_alp,
            "message": "Streamed 4 parallel subtopic researcher completions from Vertex AI Agent Runtime",
            "json_payload": {
                "report_id": "rep_demo_alphabet01",
                "subtopics_completed": 4,
                "search_calls": 14,
            },
        },
        {
            "insert_id": "seed_log_03",
            "timestamp": _iso_offset(hours_ago=1, minutes_ago=17),
            "severity": "INFO",
            "service": "research-api",
            "trace_id": trace_alp,
            "message": "Enqueued amendment task v2 for rep_demo_alphabet01",
            "json_payload": {
                "report_id": "rep_demo_alphabet01",
                "target_version": 2,
                "user_id": "default-researcher",
            },
        },
        {
            "insert_id": "seed_log_04",
            "timestamp": sg_created,
            "severity": "INFO",
            "service": "agent-runtime",
            "trace_id": trace_sg,
            "message": "Completed ADK v2 Workflow for rep_demo_singapore02 (score=9.6/10, 7 verified citations)",
            "json_payload": {
                "report_id": "rep_demo_singapore02",
                "version": 1,
                "model": "gemini-helium",
                "duration_ms": 16850,
            },
        },
        {
            "insert_id": "seed_log_05",
            "timestamp": _iso_offset(hours_ago=6, minutes_ago=1),
            "severity": "WARNING",
            "service": "agent-runtime",
            "trace_id": trace_sg,
            "message": "Retry #1 triggered on subtopic_worker_3 due to transient search timeout; succeeded on retry",
            "json_payload": {
                "report_id": "rep_demo_singapore02",
                "node": "subtopic_researcher_worker",
                "attempt": 2,
            },
        },
    ]

    return {
        "reports": reports,
        "versions": versions,
        "pdfs": pdfs,
        "memories": memories,
        "logs": seed_logs,
    }


def build_dynamic_demo_report(
    topic: str,
    depth: str = "standard",
    focus_areas: list[str] | None = None,
    prior_report: dict[str, Any] | None = None,
    amendment_instruction: str | None = None,
    version: int = 1,
) -> dict[str, Any]:
    """Generate a tailored InfographicReport for live local-dev submissions & amendments."""
    clean_topic = topic.strip()

    if prior_report and amendment_instruction:
        updated = copy.deepcopy(prior_report)
        updated["generated_date"] = datetime.now(UTC).strftime("%Y-%m-%d")
        sec_id = f"sec_amend_v{version}"
        updated.setdefault("sections", []).append(
            {
                "id": sec_id,
                "heading": f"Amendment (v{version}): {amendment_instruction[:80]}",
                "summary": f"Targeted follow-up research addressing: {amendment_instruction}",
                "body_markdown": (
                    f"Following your amendment request (*\"{amendment_instruction}\"*), our ADK v2 research "
                    f"workflow executed focused grounding searches and integrated new quantitative context into "
                    f"version v{version} while preserving all verified findings from prior versions [1][2].\n\n"
                    f"Key incremental insights corroborate the primary thesis and expand analytical depth across "
                    f"the requested scope."
                ),
                "callout": {
                    "type": "insight",
                    "title": f"v{version} Amendment Incorporated",
                    "text": amendment_instruction,
                },
                "chart_ids": [],
                "table_ids": [],
                "citation_ids": [1, 2],
            }
        )
        return updated

    # Match rich curated templates if topic resembles one of the featured examples
    low = clean_topic.lower()
    if "alphabet" in low or "google" in low:
        return _build_alphabet_report_v1()
    if "singapore" in low and ("independence" in low or "history" in low):
        return _build_singapore_report()

    focus_note = f" with emphasis on {', '.join(focus_areas)}" if focus_areas else ""
    now_date = datetime.now(UTC).strftime("%Y-%m-%d")
    now_iso = _iso_offset(0)

    return {
        "title": f"Deep Research Report: {clean_topic}",
        "subtitle": f"Multi-agent grounded synthesis ({depth.title()} depth){focus_note}",
        "category": "Deep Research",
        "generated_date": now_date,
        "reading_time_minutes": 8 if depth == "comprehensive" else 6,
        "executive_summary": (
            f"This report presents an evidence-based synthesis on **{clean_topic}** compiled by our parallel "
            f"ADK v2 research agents [1][2]. Quantitative indicators point to accelerating structural momentum "
            f"across primary market and technology drivers, balanced against execution, capital, and policy "
            f"constraints that warrant close monitoring over the next 24–36 months [3][4]."
        ),
        "key_takeaways": [
            {
                "title": "Structural Adoption & Scale Inflection",
                "detail": f"Core demand indicators for {clean_topic} have expanded consistently over the last four annual cycles [1].",
                "impact": "positive",
            },
            {
                "title": "Ecosystem & Competitive Differentiation",
                "detail": "Market leaders are separating through vertical integration, proprietary data/supply chains, and unit-cost reductions [2][3].",
                "impact": "neutral",
            },
            {
                "title": "Execution & Regulatory Bottlenecks",
                "detail": "Capital intensity, supply constraints, and evolving regulatory frameworks remain the primary downside risks [4].",
                "impact": "risk",
            },
        ],
        "kpis": [
            {
                "label": "Market Momentum Index",
                "value": "88.4 / 100",
                "delta": "+18.2% YoY",
                "trend": "up",
                "context": "Composite adoption & investment index across leading benchmarks",
                "citation_ids": [1],
            },
            {
                "label": "4-Year Compound Growth",
                "value": "24.6% CAGR",
                "delta": "+420 bps",
                "trend": "up",
                "context": "Accelerating commercial deployment trajectory",
                "citation_ids": [1, 2],
            },
            {
                "label": "Capital Efficiency Ratio",
                "value": "1.64x",
                "delta": "+0.22x",
                "trend": "up",
                "context": "Improved output per dollar of infrastructure deployment",
                "citation_ids": [3],
            },
            {
                "label": "Verified Primary Sources",
                "value": "4 Citations",
                "delta": "Grounded",
                "trend": "flat",
                "context": "Cross-checked across independent research publications",
                "citation_ids": [1, 2, 3, 4],
            },
        ],
        "charts": [
            {
                "id": "chart_growth",
                "title": "Multi-Year Growth & Deployment Trajectory",
                "subtitle": f"Indexed expansion curve related to {clean_topic} (2022–2026E)",
                "chart_type": "bar",
                "x_key": "year",
                "series": [
                    {"key": "primary", "label": "Primary Segment Index", "color": "#2563EB"},
                    {"key": "emerging", "label": "Emerging Segment Index", "color": "#0D9488"},
                ],
                "data": [
                    {"year": "2022", "primary": 100, "emerging": 38},
                    {"year": "2023", "primary": 124, "emerging": 56},
                    {"year": "2024", "primary": 156, "emerging": 84},
                    {"year": "2025", "primary": 195, "emerging": 122},
                    {"year": "2026E", "primary": 241, "emerging": 168},
                ],
                "unit": "Index",
                "insight": "Emerging sub-segments are compounding significantly faster than legacy baselines, reshaping market share.",
                "citation_ids": [1, 2],
            },
            {
                "id": "chart_efficiency",
                "title": "Unit Cost Decline & Efficiency Trend (%)",
                "subtitle": "Relative cost reduction vs efficiency improvement over 6 semi-annual periods",
                "chart_type": "line",
                "x_key": "period",
                "series": [
                    {"key": "efficiency", "label": "Efficiency Index", "color": "#7C3AED"},
                    {"key": "cost_index", "label": "Relative Unit Cost", "color": "#D97706"},
                ],
                "data": [
                    {"period": "H1 23", "efficiency": 100, "cost_index": 100},
                    {"period": "H2 23", "efficiency": 114, "cost_index": 91},
                    {"period": "H1 24", "efficiency": 132, "cost_index": 82},
                    {"period": "H2 24", "efficiency": 151, "cost_index": 73},
                    {"period": "H1 25", "efficiency": 174, "cost_index": 64},
                    {"period": "H1 26", "efficiency": 198, "cost_index": 56},
                ],
                "unit": "Index",
                "insight": "Sustained unit-cost compression widens addressable use cases across enterprise and public sectors.",
                "citation_ids": [2, 3],
            },
        ],
        "timeline": [
            {
                "date": "2023-Q2",
                "title": "Inflection in Institutional Investment",
                "description": f"Major strategic capital allocations accelerated foundational R&D across {clean_topic}.",
                "significance": "medium",
                "citation_ids": [1],
            },
            {
                "date": "2024-Q4",
                "title": "Commercial Scale Breakthroughs",
                "description": "Leading operators transitioned from pilot demonstrations to production-grade rollouts.",
                "significance": "high",
                "citation_ids": [2],
            },
            {
                "date": "2026-Q1",
                "title": "Ecosystem Standardization & Policy Alignment",
                "description": "Regulatory frameworks and interoperability benchmarks matured across global jurisdictions.",
                "significance": "high",
                "citation_ids": [4],
            },
        ],
        "comparison_tables": [
            {
                "id": "table_landscape",
                "title": "Strategic Landscape Comparison",
                "columns": ["Dimension", "Market Leaders", "Fast Challengers", "Key Differentiator"],
                "rows": [
                    ["Scale & Distribution", "Global footprint", "Regional / vertical focus", "Ecosystem lock-in"],
                    ["Unit Economics", "Strong margin leverage", "Aggressive R&D burn", "Supply-chain control"],
                    ["Innovation Velocity", "Platform-driven cadence", "Specialized breakthroughs", "Time-to-production"],
                    ["Risk Exposure", "Regulatory scrutiny", "Capital & execution risk", "Balance-sheet depth"],
                ],
                "citation_ids": [2, 3, 4],
            }
        ],
        "sections": [
            {
                "id": "sec_overview",
                "heading": "1. Core Drivers & Quantitative Landscape",
                "summary": f"Empirical breakdown of primary growth engines shaping {clean_topic}.",
                "body_markdown": (
                    f"Investigation into **{clean_topic}** reveals clear alignment between technological maturation "
                    f"and commercial demand [1]. Over the past 36 months, ecosystem investments have moved decisively "
                    f"from exploratory phases into measurable production outcomes [2]."
                ),
                "callout": {
                    "type": "insight",
                    "title": "Key Analytical Signal",
                    "text": "Unit-cost compression combined with enterprise standardization is the primary catalyst unlocking next-wave adoption [2][3].",
                },
                "chart_ids": ["chart_growth", "chart_efficiency"],
                "table_ids": [],
                "citation_ids": [1, 2],
            },
            {
                "id": "sec_outlook",
                "heading": "2. Competitive Positioning & Risk Matrix",
                "summary": "Comparative positioning of incumbents versus challengers and key risk indicators.",
                "body_markdown": (
                    "While structural tailwinds remain compelling, execution discipline separates durable compounders "
                    "from capital-constrained entrants [3]. Stakeholders should monitor supply bottlenecks, capital "
                    "allocation returns, and cross-border regulatory harmonization [4]."
                ),
                "callout": {
                    "type": "warning",
                    "title": "Monitoring Priorities",
                    "text": "Track policy shifts, capex payback periods, and supply-chain concentration risk over the next 4 quarters [4].",
                },
                "chart_ids": [],
                "table_ids": ["table_landscape"],
                "citation_ids": [3, 4],
            },
        ],
        "methodology_and_limitations": (
            "Generated in local demonstration mode using the canonical InfographicReport schema. "
            "In GCP deployment, findings are synthesized via ADK v2 parallel agents grounded with live Vertex AI Google Search."
        ),
        "sources": [
            {
                "id": 1,
                "title": f"Global Industry Benchmark Review: {clean_topic}",
                "url": "https://www.reuters.com/technology/",
                "domain": "reuters.com",
                "snippet": f"Comprehensive market sizing and adoption dynamics covering {clean_topic}.",
                "accessed_at": now_iso,
            },
            {
                "id": 2,
                "title": f"Technical & Operational Analysis of {clean_topic}",
                "url": "https://www.nature.com/",
                "domain": "nature.com",
                "snippet": "Peer-reviewed technical benchmarks and unit efficiency evaluations.",
                "accessed_at": now_iso,
            },
            {
                "id": 3,
                "title": f"Capital Intensity & Supply Chain Report — {clean_topic}",
                "url": "https://www.ft.com/",
                "domain": "ft.com",
                "snippet": "Competitive capital allocation and margin structure comparisons across leading participants.",
                "accessed_at": now_iso,
            },
            {
                "id": 4,
                "title": f"Global Policy & Regulatory Outlook for {clean_topic}",
                "url": "https://www.oecd.org/",
                "domain": "oecd.org",
                "snippet": "Cross-jurisdictional regulatory standards and strategic risk assessment.",
                "accessed_at": now_iso,
            },
        ],
    }
