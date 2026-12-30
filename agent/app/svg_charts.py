"""Pure-Python crisp inline SVG chart renderer for editorial light-theme PDF infographics.

Supports all canonical chart types: ``bar``, ``line``, ``area``, ``pie``, and ``composed``.
"""

from __future__ import annotations

import html
import math
from typing import Any

from .schemas import CHART_PALETTE, ChartSeries, ChartSpec


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _fmt_num(val: float, unit: str = "") -> str:
    if abs(val) >= 1_000_000_000:
        s = f"{val / 1_000_000_000:.1f}B"
    elif abs(val) >= 1_000_000:
        s = f"{val / 1_000_000:.1f}M"
    elif abs(val) >= 10_000:
        s = f"{val / 1_000:.1f}K"
    elif abs(val - round(val)) < 1e-6:
        s = f"{int(round(val)):,}"
    else:
        s = f"{val:,.1f}"
    if unit == "%":
        return f"{s}%"
    return s


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace("$", "").replace("%", "").strip()
        try:
            v = float(cleaned)
            return v if math.isfinite(v) else None
        except ValueError:
            return None
    return None


def _resolve_series(chart: ChartSpec) -> list[ChartSeries]:
    if chart.series:
        return [
            ChartSeries(
                key=s.key,
                label=s.label or s.key,
                color=s.color if s.color.startswith("#") else CHART_PALETTE[i % len(CHART_PALETTE)],
            )
            for i, s in enumerate(chart.series)
        ]
    keys: list[str] = []
    for row in chart.data:
        for k, v in row.items():
            if k != chart.x_key and _safe_float(v) is not None and k not in keys:
                keys.append(k)
    return [
        ChartSeries(
            key=k,
            label=k.replace("_", " ").title(),
            color=CHART_PALETTE[i % len(CHART_PALETTE)],
        )
        for i, k in enumerate(keys)
    ]


def _render_legend(series: list[ChartSeries], width: int, y: int) -> str:
    parts: list[str] = []
    x = 56
    for s in series:
        label = _esc(s.label[:28])
        item_width = 18 + len(label) * 6.5 + 18
        if x + item_width > width - 20:
            break
        parts.append(
            f'<rect x="{x:.1f}" y="{y - 9}" width="10" height="10" rx="2" fill="{_esc(s.color)}" />'
        )
        parts.append(
            f'<text x="{x + 15:.1f}" y="{y}" font-size="10.5" fill="#475569" font-family="Inter, Liberation Sans, sans-serif">{label}</text>'
        )
        x += item_width
    return "".join(parts)


def _render_pie_svg(chart: ChartSpec, series: list[ChartSeries], width: int, height: int) -> str:
    value_key = series[0].key if series else None
    slices: list[tuple[str, float, str]] = []
    for idx, row in enumerate(chart.data):
        label = str(row.get(chart.x_key, f"Item {idx + 1}"))
        raw_val = row.get(value_key) if value_key else None
        val = _safe_float(raw_val)
        if val is not None and val > 0:
            slices.append((label, val, CHART_PALETTE[idx % len(CHART_PALETTE)]))

    total = sum(v for _, v, _ in slices)
    if total <= 0:
        return _render_empty_svg(chart.title, width, height)

    cx, cy = 190.0, height / 2.0 + 4.0
    radius = min(105.0, (height - 60) / 2.0)
    inner_r = radius * 0.52  # Editorial donut style

    svg_parts: list[str] = []
    angle = -math.pi / 2.0
    for label, val, color in slices:
        frac = val / total
        sweep = frac * 2.0 * math.pi
        if len(slices) == 1:
            svg_parts.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius:.1f}" fill="{color}" />'
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{inner_r:.1f}" fill="#FFFFFF" />'
            )
            break
        end_angle = angle + sweep
        large_arc = 1 if sweep > math.pi else 0
        x1 = cx + radius * math.cos(angle)
        y1 = cy + radius * math.sin(angle)
        x2 = cx + radius * math.cos(end_angle)
        y2 = cy + radius * math.sin(end_angle)
        ix1 = cx + inner_r * math.cos(end_angle)
        iy1 = cy + inner_r * math.sin(end_angle)
        ix2 = cx + inner_r * math.cos(angle)
        iy2 = cy + inner_r * math.sin(angle)
        path_d = (
            f"M {x1:.2f} {y1:.2f} "
            f"A {radius:.2f} {radius:.2f} 0 {large_arc} 1 {x2:.2f} {y2:.2f} "
            f"L {ix1:.2f} {iy1:.2f} "
            f"A {inner_r:.2f} {inner_r:.2f} 0 {large_arc} 0 {ix2:.2f} {iy2:.2f} Z"
        )
        svg_parts.append(f'<path d="{path_d}" fill="{color}" stroke="#FFFFFF" stroke-width="1.5" />')
        angle = end_angle

    # Center total callout
    svg_parts.append(
        f'<text x="{cx:.1f}" y="{cy - 4:.1f}" text-anchor="middle" font-size="14" font-weight="700" '
        f'fill="#0F172A" font-family="Inter, Liberation Sans, sans-serif">{_esc(_fmt_num(total, chart.unit))}</text>'
    )
    if chart.unit:
        svg_parts.append(
            f'<text x="{cx:.1f}" y="{cy + 14:.1f}" text-anchor="middle" font-size="10" '
            f'fill="#64748B" font-family="Inter, Liberation Sans, sans-serif">{_esc(chart.unit[:16])}</text>'
        )

    # Right-side structured legend with percentages
    lx = 340.0
    ly = 48.0
    for label, val, color in slices[:8]:
        pct = (val / total) * 100.0
        svg_parts.append(f'<rect x="{lx:.1f}" y="{ly - 9:.1f}" width="10" height="10" rx="2" fill="{color}" />')
        svg_parts.append(
            f'<text x="{lx + 16:.1f}" y="{ly:.1f}" font-size="11" fill="#1E293B" font-weight="500" '
            f'font-family="Inter, Liberation Sans, sans-serif">{_esc(label[:26])}</text>'
        )
        svg_parts.append(
            f'<text x="{width - 24:.1f}" y="{ly:.1f}" text-anchor="end" font-size="11" fill="#475569" '
            f'font-family="Inter, Liberation Sans, sans-serif">{_esc(_fmt_num(val, chart.unit))} ({pct:.1f}%)</text>'
        )
        ly += 24.0

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="100%" height="{height}" role="img" aria-label="{_esc(chart.title)}">'
        f'<rect width="{width}" height="{height}" rx="8" fill="#FFFFFF" />'
        + "".join(svg_parts)
        + "</svg>"
    )


def _render_empty_svg(title: str, width: int, height: int) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="100%" height="{height}" role="img" aria-label="{_esc(title)}">'
        f'<rect width="{width}" height="{height}" rx="8" fill="#F8FAFC" stroke="#E2E8F0" />'
        f'<text x="{width / 2:.1f}" y="{height / 2:.1f}" text-anchor="middle" font-size="12" '
        f'fill="#64748B" font-family="Inter, Liberation Sans, sans-serif">No quantitative series data available</text>'
        f"</svg>"
    )


def render_chart_svg(chart: ChartSpec, *, width: int = 680, height: int = 275) -> str:
    """Render a canonical ChartSpec into a standalone crisp editorial inline SVG."""
    series = _resolve_series(chart)
    if not chart.data or not series:
        return _render_empty_svg(chart.title, width, height)

    if chart.chart_type == "pie":
        return _render_pie_svg(chart, series, width, height)

    pad_left = 58.0
    pad_right = 24.0
    pad_top = 34.0
    pad_bottom = 46.0
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    values: list[float] = []
    for row in chart.data:
        for s in series:
            v = _safe_float(row.get(s.key))
            if v is not None:
                values.append(v)

    if not values:
        return _render_empty_svg(chart.title, width, height)

    min_v = min(0.0, min(values))
    max_v = max(values)
    if max_v == min_v:
        max_v = min_v + 1.0
    span = max_v - min_v
    max_v = max_v + span * 0.12  # headroom for value labels

    def y_pos(val: float) -> float:
        return pad_top + plot_h - ((val - min_v) / (max_v - min_v)) * plot_h

    svg_parts: list[str] = [
        f'<rect width="{width}" height="{height}" rx="8" fill="#FFFFFF" />',
        _render_legend(series, width, 18),
    ]

    # Unit badge top-right
    if chart.unit:
        svg_parts.append(
            f'<text x="{width - pad_right:.1f}" y="18" text-anchor="end" font-size="10" '
            f'fill="#64748B" font-family="Inter, Liberation Sans, sans-serif">Unit: {_esc(chart.unit)}</text>'
        )

    # Horizontal gridlines & Y ticks
    ticks = 4
    for i in range(ticks + 1):
        val = min_v + (max_v - min_v) * (i / ticks)
        gy = y_pos(val)
        stroke = "#CBD5E1" if i == 0 else "#F1F5F9"
        svg_parts.append(
            f'<line x1="{pad_left:.1f}" y1="{gy:.1f}" x2="{width - pad_right:.1f}" y2="{gy:.1f}" '
            f'stroke="{stroke}" stroke-width="1" />'
        )
        svg_parts.append(
            f'<text x="{pad_left - 8:.1f}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="10" '
            f'fill="#64748B" font-family="Inter, Liberation Sans, sans-serif">{_esc(_fmt_num(val, chart.unit))}</text>'
        )

    n = len(chart.data)
    step = plot_w / max(1, n)
    baseline_y = y_pos(0.0)

    def x_center(idx: int) -> float:
        if chart.chart_type in ("line", "area") and n > 1:
            return pad_left + (idx / (n - 1)) * plot_w
        return pad_left + step * (idx + 0.5)

    # Render data shapes
    if chart.chart_type == "bar":
        group_w = min(step * 0.72, 92.0)
        bar_w = max(8.0, (group_w - 4.0 * (len(series) - 1)) / max(1, len(series)))
        for idx, row in enumerate(chart.data):
            cx = x_center(idx)
            start_x = cx - (bar_w * len(series) + 4.0 * (len(series) - 1)) / 2.0
            for s_idx, s in enumerate(series):
                v = _safe_float(row.get(s.key))
                if v is None:
                    continue
                bx = start_x + s_idx * (bar_w + 4.0)
                vy = y_pos(v)
                top = min(vy, baseline_y)
                h = max(1.5, abs(baseline_y - vy))
                svg_parts.append(
                    f'<rect x="{bx:.1f}" y="{top:.1f}" width="{bar_w:.1f}" height="{h:.1f}" '
                    f'rx="3" fill="{_esc(s.color)}" />'
                )
                if n <= 8 and len(series) <= 2:
                    svg_parts.append(
                        f'<text x="{bx + bar_w / 2:.1f}" y="{top - 5:.1f}" text-anchor="middle" '
                        f'font-size="9.5" font-weight="600" fill="#334155" '
                        f'font-family="Inter, Liberation Sans, sans-serif">{_esc(_fmt_num(v, chart.unit))}</text>'
                    )

    elif chart.chart_type in ("line", "area"):
        for s in series:
            pts: list[tuple[float, float, float]] = []
            for idx, row in enumerate(chart.data):
                v = _safe_float(row.get(s.key))
                if v is not None:
                    pts.append((x_center(idx), y_pos(v), v))
            if not pts:
                continue
            line_d = " ".join(
                f"{'M' if i == 0 else 'L'} {px:.1f} {py:.1f}" for i, (px, py, _) in enumerate(pts)
            )
            if chart.chart_type == "area" and len(pts) >= 2:
                area_d = (
                    f"{line_d} L {pts[-1][0]:.1f} {baseline_y:.1f} "
                    f"L {pts[0][0]:.1f} {baseline_y:.1f} Z"
                )
                svg_parts.append(
                    f'<path d="{area_d}" fill="{_esc(s.color)}" fill-opacity="0.14" />'
                )
            svg_parts.append(
                f'<path d="{line_d}" fill="none" stroke="{_esc(s.color)}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" />'
            )
            for px, py, v in pts:
                svg_parts.append(
                    f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.6" fill="#FFFFFF" stroke="{_esc(s.color)}" stroke-width="2" />'
                )
                if n <= 8 and len(series) == 1:
                    svg_parts.append(
                        f'<text x="{px:.1f}" y="{py - 8:.1f}" text-anchor="middle" font-size="9.5" '
                        f'font-weight="600" fill="#334155" font-family="Inter, Liberation Sans, sans-serif">'
                        f"{_esc(_fmt_num(v, chart.unit))}</text>"
                    )

    else:  # composed: first series as bars, subsequent series as lines
        bar_series = series[:1]
        line_series = series[1:]
        bar_w = min(step * 0.52, 46.0)
        for idx, row in enumerate(chart.data):
            cx = x_center(idx)
            v = _safe_float(row.get(bar_series[0].key))
            if v is not None:
                vy = y_pos(v)
                top = min(vy, baseline_y)
                h = max(1.5, abs(baseline_y - vy))
                svg_parts.append(
                    f'<rect x="{cx - bar_w / 2:.1f}" y="{top:.1f}" width="{bar_w:.1f}" height="{h:.1f}" '
                    f'rx="3" fill="{_esc(bar_series[0].color)}" fill-opacity="0.82" />'
                )
        for s in line_series:
            pts = []
            for idx, row in enumerate(chart.data):
                v = _safe_float(row.get(s.key))
                if v is not None:
                    pts.append((x_center(idx), y_pos(v)))
            if pts:
                line_d = " ".join(
                    f"{'M' if i == 0 else 'L'} {px:.1f} {py:.1f}" for i, (px, py) in enumerate(pts)
                )
                svg_parts.append(
                    f'<path d="{line_d}" fill="none" stroke="{_esc(s.color)}" stroke-width="2.4" />'
                )
                for px, py in pts:
                    svg_parts.append(
                        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.5" fill="#FFFFFF" stroke="{_esc(s.color)}" stroke-width="2" />'
                    )

    # X-axis labels
    max_label_chars = 16 if n <= 6 else 10
    for idx, row in enumerate(chart.data):
        raw_lbl = str(row.get(chart.x_key, f"{idx + 1}"))
        lbl = raw_lbl if len(raw_lbl) <= max_label_chars else raw_lbl[: max_label_chars - 1] + "…"
        cx = x_center(idx)
        svg_parts.append(
            f'<text x="{cx:.1f}" y="{height - 16:.1f}" text-anchor="middle" font-size="10" '
            f'fill="#475569" font-family="Inter, Liberation Sans, sans-serif">{_esc(lbl)}</text>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="100%" height="{height}" role="img" aria-label="{_esc(chart.title)}">'
        + "".join(svg_parts)
        + "</svg>"
    )
