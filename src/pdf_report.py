"""Branded Spend Analysis & Reimbursement Statement PDF generator (ReportLab).

Produces a clean, executive A4 statement styled with ClaimPulse brand identity
(Obsidian #0D1117 + Emerald #059669) using pure Python with zero browser deps.
"""

from __future__ import annotations

import html
import io
import logging
from datetime import date
from pathlib import Path
from typing import Any

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src.logger import current_local_datetime

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BRAND_ICON_PATH = PROJECT_ROOT / "frontend" / "public" / "icon.png"

# ClaimPulse Brand Palette
INK = colors.HexColor("#0D1117")
INK_MUTED = colors.HexColor("#475569")
SUBTLE = colors.HexColor("#64748B")
EMERALD = colors.HexColor("#059669")
EMERALD_BRIGHT = colors.HexColor("#10B981")
EMERALD_SOFT = colors.HexColor("#ECFDF5")
AMBER_TEXT = colors.HexColor("#B45309")
BORDER = colors.HexColor("#E2E8F0")
SURFACE_MUTED = colors.HexColor("#F8FAFC")
BAR_MUTED = colors.HexColor("#CBD5E1")
WHITE = colors.white


def _fmt_rs(value: Any, decimals: int = 2) -> str:
    """Formats currency as ASCII-safe 'Rs. X,XXX.XX' for built-in PDF fonts."""
    try:
        num = float(value or 0.0)
    except Exception:
        num = 0.0
    if decimals == 0:
        return f"Rs. {num:,.0f}"
    return f"Rs. {num:,.2f}"


def _esc(val: Any, max_len: int = 60) -> str:
    """Safely escapes untrusted receipt text for ReportLab Paragraph XML."""
    text = str(val if val is not None else "").replace("\r", " ").replace("\n", " ").strip()
    if len(text) > max_len:
        text = text[: max_len - 1] + "..."
    return html.escape(text)


def _build_weekday_drawing(by_weekday: list[dict[str, Any]]) -> Drawing:
    """Draws a minimal Mon-Sun rounded-cap bar chart like Apple Card."""
    width = 242
    height = 88
    d = Drawing(width, height)

    days = by_weekday if len(by_weekday) == 7 else [
        {"day": name, "amount": 0.0, "count": 0}
        for name in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    ]
    max_amt = max((float(x.get("amount") or 0.0) for x in days), default=0.0)
    peak_idx = -1
    if max_amt > 0:
        peak_idx = max(range(7), key=lambda i: float(days[i].get("amount") or 0.0))

    bar_w = 20
    gap = 14
    start_x = 12
    base_y = 20
    max_h = 54

    for idx, item in enumerate(days):
        amt = float(item.get("amount") or 0.0)
        h = (amt / max_amt) * max_h if max_amt > 0 and amt > 0 else 4
        h = max(h, 4)
        x = start_x + idx * (bar_w + gap)
        fill = EMERALD if idx == peak_idx and amt > 0 else BAR_MUTED
        d.add(Rect(x, base_y, bar_w, h, rx=4, ry=4, fillColor=fill, strokeColor=None))
        d.add(
            String(
                x + bar_w / 2,
                7,
                str(item.get("day", "")),
                fontName="Helvetica-Bold" if idx == peak_idx else "Helvetica",
                fontSize=7,
                fillColor=INK if idx == peak_idx else SUBTLE,
                textAnchor="middle",
            )
        )
        if amt > 0 and idx == peak_idx:
            label = f"{amt / 1000:.1f}k" if amt >= 1000 else f"{amt:.0f}"
            d.add(
                String(
                    x + bar_w / 2,
                    base_y + h + 4,
                    label,
                    fontName="Helvetica-Bold",
                    fontSize=6.5,
                    fillColor=EMERALD,
                    textAnchor="middle",
                )
            )
    return d


def _draw_page_chrome(canvas: Any, doc: Any) -> None:
    """Renders subtle branded footer on every page."""
    canvas.saveState()
    page_w, _ = A4
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.6)
    canvas.line(16 * mm, 14 * mm, page_w - 16 * mm, 14 * mm)

    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(SUBTLE)
    canvas.drawString(
        16 * mm,
        9.5 * mm,
        "ClaimPulse  |  Spend Analysis & Reimbursement Statement  |  Read-only Gmail OAuth 2.0",
    )
    canvas.drawRightString(page_w - 16 * mm, 9.5 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build_spend_analysis_pdf(
    analytics: dict[str, Any],
    start_date: date,
    end_date: date,
    user_email: str | None = None,
    user_name: str | None = None,
) -> bytes:
    """Generates a branded ClaimPulse Spend Analysis PDF and returns raw bytes."""
    buf = io.BytesIO()
    page_w, _ = A4
    margin_x = 16 * mm
    content_w = page_w - 2 * margin_x

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margin_x,
        rightMargin=margin_x,
        topMargin=14 * mm,
        bottomMargin=20 * mm,
        title=f"ClaimPulse Spend Analysis ({start_date.isoformat()} to {end_date.isoformat()})",
        author="ClaimPulse",
    )

    s_title = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=18, leading=21, textColor=WHITE)
    s_subtitle = ParagraphStyle("subtitle", fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#CBD5E1"))
    s_section = ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=INK, spaceBefore=2, spaceAfter=4)
    s_kpi_label = ParagraphStyle("kpi_label", fontName="Helvetica-Bold", fontSize=6.8, leading=9, textColor=SUBTLE)
    s_kpi_val = ParagraphStyle("kpi_val", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=INK)
    s_kpi_sub = ParagraphStyle("kpi_sub", fontName="Helvetica", fontSize=7, leading=9.5, textColor=INK_MUTED)
    s_body = ParagraphStyle("body", fontName="Helvetica", fontSize=8, leading=11, textColor=INK)
    s_body_muted = ParagraphStyle("body_muted", fontName="Helvetica", fontSize=7.2, leading=9.5, textColor=SUBTLE)
    s_th = ParagraphStyle("th", fontName="Helvetica-Bold", fontSize=7.2, leading=9.5, textColor=SUBTLE)
    s_td = ParagraphStyle("td", fontName="Helvetica", fontSize=7.6, leading=10, textColor=INK)
    s_td_right = ParagraphStyle("td_r", fontName="Helvetica-Bold", fontSize=7.6, leading=10, textColor=INK, alignment=2)

    summary = analytics.get("summary") or {}
    charts = analytics.get("charts") or {}
    claims = analytics.get("claims") or []

    total_spend = float(summary.get("total_spend") or 0.0)
    commute_spend = float(summary.get("commute_spend") or 0.0)
    broadband_spend = float(summary.get("broadband_spend") or 0.0)
    gst_total = float(summary.get("gst_total") or 0.0)
    claim_count = int(summary.get("claim_count") or len(claims))
    delta_pct = summary.get("delta_pct")

    commute_pct = round((commute_spend / total_spend) * 100) if total_spend > 0 else 0
    broadband_pct = (100 - commute_pct) if total_spend > 0 else 0

    story: list[Any] = []

    # 1. Dark Branded Header Banner with ClaimPulse Logo
    logo_cell: Any = Paragraph("<b>CP</b>", s_title)
    if BRAND_ICON_PATH.exists():
        try:
            logo_cell = Image(str(BRAND_ICON_PATH), width=13 * mm, height=13 * mm, kind="proportional")
        except Exception as exc:
            logger.warning("Failed to embed brand icon from %s: %s", BRAND_ICON_PATH, exc)
    else:
        logger.warning("Brand icon not found at %s; using text fallback", BRAND_ICON_PATH)

    generated_ts = current_local_datetime().strftime("%d %b %Y, %I:%M %p")
    account_line = _esc(user_name or user_email or "Local Workspace", max_len=42)
    meta_right = (
        f'<font size="7" color="#94A3B8">STATEMENT PERIOD</font><br/>'
        f'<font size="9" color="#FFFFFF"><b>{start_date.strftime("%d %b %Y")} - {end_date.strftime("%d %b %Y")}</b></font><br/>'
        f'<font size="7" color="#94A3B8">Generated {generated_ts}</font>'
    )
    header_tbl = Table(
        [
            [
                logo_cell,
                Paragraph(
                    f'ClaimPulse<br/><font size="8.5" color="#6EE7B7"><b>Spend Analysis Statement</b></font>'
                    f'<br/><font size="7.2" color="#94A3B8">Prepared for {account_line}</font>',
                    s_title,
                ),
                Paragraph(meta_right, ParagraphStyle("hr", fontName="Helvetica", fontSize=8, leading=11.5, alignment=2, textColor=WHITE)),
            ]
        ],
        colWidths=[20 * mm, content_w - 84 * mm, 64 * mm],
    )
    header_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), INK),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (0, 0), 12),
                ("RIGHTPADDING", (0, 0), (0, 0), 4),
                ("LEFTPADDING", (1, 0), (1, 0), 4),
                ("RIGHTPADDING", (-1, 0), (-1, 0), 14),
                ("TOPPADDING", (0, 0), (-1, -1), 13),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 13),
                ("ROUNDEDCORNERS", [10, 10, 10, 10]),
            ]
        )
    )
    story.append(header_tbl)
    story.append(Spacer(1, 5 * mm))

    # 2. KPI Summary Cards
    delta_line = f"{claim_count} receipt{'s' if claim_count != 1 else ''}"
    if delta_pct is not None:
        arrow = "down" if delta_pct <= 0 else "up"
        color_hex = "#059669" if delta_pct <= 0 else "#B45309"
        delta_line = f'<font color="{color_hex}"><b>{arrow} {abs(float(delta_pct)):.1f}% vs prev period</b></font>'

    cgst_sum = sum(float(c.get("cgst_inr") or 0.0) for c in claims)
    sgst_sum = sum(float(c.get("sgst_inr") or 0.0) for c in claims)
    igst_sum = sum(float(c.get("igst_inr") or 0.0) for c in claims)

    kpi_cards = [
        [
            Paragraph("TOTAL CLAIMABLE", s_kpi_label),
            Paragraph("COMMUTE RIDES", s_kpi_label),
            Paragraph("BROADBAND BILLS", s_kpi_label),
            Paragraph("GST RECOVERABLE", s_kpi_label),
        ],
        [
            Paragraph(_fmt_rs(total_spend, 0), s_kpi_val),
            Paragraph(_fmt_rs(commute_spend, 0), s_kpi_val),
            Paragraph(_fmt_rs(broadband_spend, 0), s_kpi_val),
            Paragraph(_fmt_rs(gst_total, 0), s_kpi_val),
        ],
        [
            Paragraph(delta_line, s_kpi_sub),
            Paragraph(f"{commute_pct}% of total spend", s_kpi_sub),
            Paragraph(f"{broadband_pct}% of total spend", s_kpi_sub),
            Paragraph(f"C {_fmt_rs(cgst_sum, 0)} | S {_fmt_rs(sgst_sum, 0)} | I {_fmt_rs(igst_sum, 0)}", s_kpi_sub),
        ],
    ]
    col_w = (content_w - 9 * mm) / 4
    kpi_tbl = Table(
        [
            [kpi_cards[0][0], "", kpi_cards[0][1], "", kpi_cards[0][2], "", kpi_cards[0][3]],
            [kpi_cards[1][0], "", kpi_cards[1][1], "", kpi_cards[1][2], "", kpi_cards[1][3]],
            [kpi_cards[2][0], "", kpi_cards[2][1], "", kpi_cards[2][2], "", kpi_cards[2][3]],
        ],
        colWidths=[col_w, 3 * mm, col_w, 3 * mm, col_w, 3 * mm, col_w],
    )
    kpi_style: list[tuple[Any, ...]] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, 0), 8),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
        ("TOPPADDING", (0, 1), (-1, 1), 1),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 1),
        ("TOPPADDING", (0, 2), (-1, 2), 1),
        ("BOTTOMPADDING", (0, 2), (-1, 2), 8),
    ]
    for c_idx in (0, 2, 4, 6):
        bg = EMERALD_SOFT if c_idx == 0 else SURFACE_MUTED
        bdr = EMERALD_BRIGHT if c_idx == 0 else BORDER
        kpi_style.extend(
            [
                ("BACKGROUND", (c_idx, 0), (c_idx, 2), bg),
                ("BOX", (c_idx, 0), (c_idx, 2), 0.6, bdr),
                ("LEFTPADDING", (c_idx, 0), (c_idx, 2), 8),
                ("RIGHTPADDING", (c_idx, 0), (c_idx, 2), 8),
            ]
        )
    kpi_tbl.setStyle(TableStyle(kpi_style))
    story.append(kpi_tbl)
    story.append(Spacer(1, 6 * mm))

    # 3. Two-Column Analytics Row (Top Merchants + Weekly Rhythm)
    by_provider = charts.get("by_provider") or []
    merch_rows: list[list[Any]] = [
        [Paragraph("MERCHANT", s_th), Paragraph("COUNT", s_th), Paragraph("AMOUNT", ParagraphStyle("thr", parent=s_th, alignment=2)), Paragraph("SHARE", ParagraphStyle("thr2", parent=s_th, alignment=2))]
    ]
    for p in by_provider[:6]:
        amt = float(p.get("amount") or 0.0)
        pct = round((amt / total_spend) * 100) if total_spend > 0 else 0
        merch_rows.append(
            [
                Paragraph(_esc(p.get("provider", "Unknown"), 22), s_td),
                Paragraph(str(p.get("count", 0)), s_td),
                Paragraph(_fmt_rs(amt, 0), s_td_right),
                Paragraph(f"{pct}%", ParagraphStyle("pct", parent=s_td, alignment=2, textColor=SUBTLE)),
            ]
        )
    if len(merch_rows) == 1:
        merch_rows.append([Paragraph("No merchants in period", s_body_muted), "", "", ""])

    left_w = content_w * 0.48
    right_w = content_w * 0.48
    gap_w = content_w - left_w - right_w

    merch_tbl = Table(merch_rows, colWidths=[left_w * 0.40, left_w * 0.16, left_w * 0.27, left_w * 0.17])
    merch_tbl.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.7, BORDER),
                ("LINEBELOW", (0, 1), (-1, -2), 0.4, colors.HexColor("#F1F5F9")),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    weekday_drawing = _build_weekday_drawing(charts.get("by_weekday") or [])
    two_col = Table(
        [
            [
                [Paragraph("Top Merchants", s_section), merch_tbl],
                "",
                [
                    Paragraph("Weekly Spend Rhythm", s_section),
                    Paragraph("Daily spend distribution (peak day highlighted)", s_body_muted),
                    Spacer(1, 2 * mm),
                    weekday_drawing,
                ],
            ]
        ],
        colWidths=[left_w, gap_w, right_w],
    )
    two_col.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(two_col)
    story.append(Spacer(1, 4 * mm))

    # 4. Top Route Corridors (if any commute routes present)
    by_route = charts.get("by_route") or []
    if by_route:
        story.append(Paragraph("Top Route Corridors", s_section))
        route_rows: list[list[Any]] = [
            [
                Paragraph("CORRIDOR", s_th),
                Paragraph("TRIPS", s_th),
                Paragraph("AVG FARE", ParagraphStyle("rt_a", parent=s_th, alignment=2)),
                Paragraph("TOTAL", ParagraphStyle("rt_t", parent=s_th, alignment=2)),
            ]
        ]
        for r in by_route[:5]:
            corridor = f"{_esc(r.get('pickup', ''), 32)}  ->  {_esc(r.get('drop', ''), 32)}"
            route_rows.append(
                [
                    Paragraph(corridor, s_td),
                    Paragraph(str(r.get("count", 0)), s_td),
                    Paragraph(_fmt_rs(r.get("avg"), 0), ParagraphStyle("rta", parent=s_td, alignment=2, textColor=SUBTLE)),
                    Paragraph(_fmt_rs(r.get("amount"), 0), s_td_right),
                ]
            )
        route_tbl = Table(route_rows, colWidths=[content_w * 0.56, content_w * 0.10, content_w * 0.16, content_w * 0.18])
        route_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), SURFACE_MUTED),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.7, BORDER),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#F1F5F9")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(route_tbl)
        story.append(Spacer(1, 5 * mm))

    # 5. Itemized Receipts Ledger Table
    story.append(Paragraph(f"Itemized Receipts ({len(claims)})", s_section))
    item_rows: list[list[Any]] = [
        [
            Paragraph("DATE", s_th),
            Paragraph("PROVIDER", s_th),
            Paragraph("CATEGORY", s_th),
            Paragraph("ROUTE / INVOICE", s_th),
            Paragraph("GST", ParagraphStyle("ig", parent=s_th, alignment=2)),
            Paragraph("AMOUNT", ParagraphStyle("ia", parent=s_th, alignment=2)),
        ]
    ]
    for c in claims:
        gst = float(c.get("cgst_inr") or 0.0) + float(c.get("sgst_inr") or 0.0) + float(c.get("igst_inr") or 0.0)
        pickup = str(c.get("pickup") or "").strip()
        drop = str(c.get("drop") or "").strip()
        detail = f"{_esc(pickup, 22)} -> {_esc(drop, 22)}" if (pickup and drop) else _esc(c.get("invoice_id") or "-", 30)
        item_rows.append(
            [
                Paragraph(_esc(c.get("claim_date", ""), 12), s_td),
                Paragraph(_esc(c.get("provider", "Unknown"), 18), ParagraphStyle("prov", parent=s_td, fontName="Helvetica-Bold")),
                Paragraph(_esc(str(c.get("category", "")).capitalize(), 12), s_body_muted),
                Paragraph(detail, s_body_muted),
                Paragraph(_fmt_rs(gst, 2) if gst > 0 else "-", ParagraphStyle("gv", parent=s_td, alignment=2, textColor=SUBTLE)),
                Paragraph(_fmt_rs(c.get("amount_inr"), 2), s_td_right),
            ]
        )

    if len(item_rows) == 1:
        item_rows.append([Paragraph("No receipts found for the selected period.", s_body_muted), "", "", "", "", ""])
    else:
        item_rows.append(
            [
                "",
                Paragraph("<b>TOTAL</b>", s_td),
                "",
                Paragraph(f"{len(claims)} receipt(s)", s_body_muted),
                Paragraph(f"<b>{_fmt_rs(gst_total, 2)}</b>", s_td_right),
                Paragraph(f"<b>{_fmt_rs(total_spend, 2)}</b>", s_td_right),
            ]
        )

    ledger_tbl = Table(
        item_rows,
        colWidths=[
            content_w * 0.13,
            content_w * 0.17,
            content_w * 0.12,
            content_w * 0.31,
            content_w * 0.12,
            content_w * 0.15,
        ],
        repeatRows=1,
    )
    ledger_style: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2 if len(claims) > 0 else -1), [WHITE, SURFACE_MUTED]),
        ("LINEBELOW", (0, 1), (-1, -1), 0.35, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    if len(claims) > 0:
        ledger_style.extend(
            [
                ("BACKGROUND", (0, -1), (-1, -1), EMERALD_SOFT),
                ("LINEABOVE", (0, -1), (-1, -1), 0.9, EMERALD),
            ]
        )
    # Override header paragraph text color on dark INK bar
    for col_i in range(6):
        hdr = item_rows[0][col_i]
        hdr.style = ParagraphStyle(
            f"th_dark_{col_i}",
            parent=hdr.style,
            textColor=colors.HexColor("#E2E8F0"),
        )
    ledger_tbl.setStyle(TableStyle(ledger_style))
    story.append(ledger_tbl)

    doc.build(story, onFirstPage=_draw_page_chrome, onLaterPages=_draw_page_chrome)
    return buf.getvalue()
