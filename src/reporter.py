from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from src.ledger import tighten_permissions
from src.logger import get_module_logger

logger = get_module_logger("reporter")

GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
TIMESTAMP_LIKE_RE = re.compile(
    r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}(\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM|am|pm)?)?$"
)


def parse_claim_date(raw_date: str | None) -> date | None:
    if not raw_date:
        return None
    cleaned = raw_date.strip()
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d-%b-%Y",
        "%d-%B-%Y",
        "%d %b %Y",
        "%d %B %Y",
    ):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def parse_optional_inr(raw_amount: object) -> Decimal | None:
    if raw_amount is None or raw_amount == "":
        return None
    cleaned = (
        str(raw_amount)
        .replace("₹", "")
        .replace("INR", "")
        .replace("Rs.", "")
        .replace("Rs", "")
        .replace(",", "")
        .strip()
    )
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    if amount.is_nan() or amount.is_infinite() or amount < 0:
        return None
    return amount.quantize(Decimal("0.01"))


def parse_fare_inr(raw_amount: object) -> Decimal:
    parsed = parse_optional_inr(raw_amount)
    if parsed is None or parsed <= Decimal("0.00"):
        return Decimal("0.00")
    return parsed


def clean_gstin(raw_gstin: str | None) -> str:
    if not raw_gstin:
        return "-"
    match = GSTIN_RE.search(raw_gstin.strip().upper())
    return match.group(0) if match else "-"


def clean_invoice_id(raw_invoice_id: str | None) -> str:
    if not raw_invoice_id:
        return "-"
    cleaned = raw_invoice_id.strip()
    if not cleaned or cleaned.lower() == "none" or TIMESTAMP_LIKE_RE.match(cleaned):
        return "-"
    return cleaned


def mask_identifier(value: str) -> str:
    text = value.strip()
    if len(text) <= 4 or text == "-":
        return text
    return f"{text[:2]}{'*' * (len(text) - 4)}{text[-2:]}"


def clean_category(raw_category: str | None, provider: str) -> str:
    val = (raw_category or "").strip().lower()
    if val in ("broadband", "wifi", "wi-fi", "internet"):
        return "broadband"
    if val in ("commute", "ride", "cab"):
        return "commute"
    if provider.lower() in ("jiofiber", "airtel"):
        return "broadband"
    return "commute"


_PROVIDER_CLEAN_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"(?<![a-z]){re.escape(key)}(?![a-z])"), label)
    for key, label in (
        ("ola", "Ola"),
        ("uber", "Uber"),
        ("rapido", "Rapido"),
        ("yatri sathi", "Yatri Sathi"),
        ("yatrisathi", "Yatri Sathi"),
        ("wbtidcl", "Yatri Sathi"),
        ("indrive", "inDrive"),
        ("indriver", "inDrive"),
        ("snap-e", "Snap-E Cabs"),
        ("snape", "Snap-E Cabs"),
        ("ecoride", "Snap-E Cabs"),
        ("infu", "Infu Rides"),
        ("blusmart", "BluSmart"),
        ("meru", "Meru Cabs"),
        ("traker", "Traker"),
        ("trekker", "Traker"),
        ("quick ride", "Quick Ride"),
        ("quickride", "Quick Ride"),
        ("savaari", "Savaari"),
        ("mega cabs", "Mega Cabs"),
        ("megacabs", "Mega Cabs"),
        ("shuttl", "Shuttl"),
        ("cityshuttle", "CityShuttle"),
        ("makemytrip", "MakeMyTrip Cabs"),
        ("jio", "JioFiber"),
        ("jiofiber", "JioFiber"),
        ("airtel", "Airtel"),
    )
)


def clean_provider(raw_provider: str | None) -> str:
    if not raw_provider:
        return "Other"
    low = raw_provider.strip().lower()
    if low in ("other", "unknown"):
        return "Other"
    for pattern, label in _PROVIDER_CLEAN_PATTERNS:
        if pattern.search(low):
            return label
    return raw_provider.strip().title()


def _fmt_opt(val: Decimal | None) -> str:
    return f"{val:.2f}" if val is not None else "-"


def filter_and_dedupe_claims(
    items: list[dict],
    start_date: date,
    end_date: date,
    mask_account: bool = False,
) -> list[dict]:
    seen_invoices: set[str] = set()
    seen_hashes: set[str] = set()
    seen_keys: set[tuple[str, str, str, str]] = set()
    valid_items: list[dict] = []

    for item in items:
        f_hash = (item.get("file_hash") or "").strip()
        if f_hash:
            if f_hash in seen_hashes:
                logger.info("Duplicate file hash %s skipped.", f_hash[:12])
                continue
            seen_hashes.add(f_hash)

        raw_dt = item.get("claim_date") or item.get("ride_date")
        claim_dt = parse_claim_date(raw_dt)
        if claim_dt is None or not (start_date <= claim_dt <= end_date):
            continue

        amount = parse_fare_inr(item.get("amount_inr"))
        if amount <= Decimal("0.00"):
            continue

        provider = clean_provider(item.get("provider"))
        category = clean_category(item.get("category"), provider)
        invoice_id = clean_invoice_id(item.get("invoice_id"))
        gstin = clean_gstin(item.get("gstin"))
        source_name = item.get("source_file", "unknown.pdf")

        taxable = parse_optional_inr(item.get("taxable_amount_inr"))
        cgst = parse_optional_inr(item.get("cgst_inr"))
        sgst = parse_optional_inr(item.get("sgst_inr"))
        igst = parse_optional_inr(item.get("igst_inr"))

        if taxable is not None and any(x is not None for x in (cgst, sgst, igst)):
            computed_total = (
                taxable
                + (cgst or Decimal("0.00"))
                + (sgst or Decimal("0.00"))
                + (igst or Decimal("0.00"))
            )
            if abs(computed_total - amount) > Decimal("1.00"):
                msg = (
                    f"[warn] Tax split mismatch in {source_name}: "
                    f"taxable+GST={computed_total:.2f} vs total={amount:.2f} (verify manually)."
                )
                print(msg, flush=True)
                logger.warning(msg)

        inv_key = invoice_id.lower()
        dedupe_key = (category, provider.lower(), claim_dt.isoformat(), f"{amount:.2f}")

        if inv_key and inv_key != "-":
            if inv_key in seen_invoices:
                msg = (
                    f"[dup]  Duplicate invoice ID '{invoice_id}' in {source_name} "
                    f"({provider}, {claim_dt.isoformat()}, INR {amount:.2f}); skipped."
                )
                print(msg, flush=True)
                logger.warning(msg)
                continue
            seen_invoices.add(inv_key)
        elif dedupe_key in seen_keys:
            msg = (
                f"[warn] Same-date match without invoice ID in {source_name}: "
                f"{provider} on {claim_dt.isoformat()} for INR {amount:.2f} "
                f"(kept both — verify manually)."
            )
            print(msg, flush=True)
            logger.warning(msg)

        seen_keys.add(dedupe_key)

        if category == "broadband":
            raw_acc = (item.get("account_id") or "-").strip()
            details_a = mask_identifier(raw_acc) if mask_account else raw_acc
            details_b = (item.get("billing_period") or "-").strip()
        else:
            details_a = (item.get("pickup") or "-").strip()
            details_b = (item.get("drop") or "-").strip()

        valid_items.append(
            {
                "date": claim_dt.isoformat(),
                "ride_time": (item.get("ride_time") or "-").strip() or "-",
                "category": category,
                "provider": provider,
                "invoice_id": invoice_id or "-",
                "gstin": gstin,
                "details_a": details_a,
                "details_b": details_b,
                "taxable_decimal": taxable,
                "cgst_decimal": cgst,
                "sgst_decimal": sgst,
                "igst_decimal": igst,
                "amount_decimal": amount,
                "amount_str": f"{amount:.2f}",
                "source_file": source_name,
                "file_hash": item.get("file_hash", ""),
            }
        )

    valid_items.sort(key=lambda r: (r["date"], r["category"], r["provider"], r["invoice_id"]))
    logger.info(
        "Filtered window %s..%s: %d verified item(s)",
        start_date.isoformat(),
        end_date.isoformat(),
        len(valid_items),
    )
    return valid_items


def sanitize_spreadsheet_cell(value: object) -> str:
    """Neutralizes CSV/Excel formula injection (DDE/macro payloads starting with =, +, @, -, tab, CR)."""
    text = str(value) if value is not None else "-"
    if not text or text == "-":
        return text
    if text[0] in ("=", "+", "@", "\t", "\r"):
        return f"'{text}"
    if text[0] == "-":
        # Allow plain negative numbers like -12.50, but escape formula-like strings such as -cmd|...
        try:
            float(text)
        except ValueError:
            return f"'{text}"
    return text


def _sum_optional(items: list[dict], key: str) -> Decimal:
    return sum((r[key] for r in items if r[key] is not None), Decimal("0.00")).quantize(Decimal("0.01"))


def write_claim_reports(
    items: list[dict],
    start_date: date,
    end_date: date,
    output_dir: Path,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    tighten_permissions(output_dir.parent, is_dir=True)
    tighten_permissions(output_dir, is_dir=True)
    tag = f"{start_date.isoformat()}_to_{end_date.isoformat()}"
    csv_path = output_dir / f"claim_report_{tag}.csv"
    xlsx_path = output_dir / f"claim_report_{tag}.xlsx"

    total_taxable = _sum_optional(items, "taxable_decimal")
    total_cgst = _sum_optional(items, "cgst_decimal")
    total_sgst = _sum_optional(items, "sgst_decimal")
    total_igst = _sum_optional(items, "igst_decimal")
    total_amount = sum((r["amount_decimal"] for r in items), Decimal("0.00")).quantize(Decimal("0.01"))

    by_provider: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0.00"))
    for r in items:
        by_provider[(r["category"], r["provider"])] += r["amount_decimal"]

    rows = [
        {
            "Date": r.get("date", "-"),
            "Category": r.get("category", "commute"),
            "Provider": sanitize_spreadsheet_cell(r.get("provider", "Other")),
            "Invoice ID": sanitize_spreadsheet_cell(r.get("invoice_id", "-")),
            "GSTIN": sanitize_spreadsheet_cell(r.get("gstin", "-")),
            "Pickup / Account": sanitize_spreadsheet_cell(r.get("details_a", r.get("pickup", r.get("account_id", "-")))),
            "Drop / Period": sanitize_spreadsheet_cell(r.get("details_b", r.get("drop", r.get("billing_period", "-")))),
            "Taxable (INR)": _fmt_opt(r.get("taxable_decimal")),
            "CGST (INR)": _fmt_opt(r.get("cgst_decimal")),
            "SGST (INR)": _fmt_opt(r.get("sgst_decimal")),
            "IGST (INR)": _fmt_opt(r.get("igst_decimal")),
            "Amount (INR)": r.get("amount_str", f"{r.get('amount_decimal', Decimal('0.00')):.2f}"),
            "Source PDF": sanitize_spreadsheet_cell(r.get("source_file", "unknown.pdf")),
        }
        for r in items
    ]

    csv_rows = list(rows)
    csv_rows.append(
        {
            "Date": "TOTAL",
            "Category": "",
            "Provider": "",
            "Invoice ID": "",
            "GSTIN": "",
            "Pickup / Account": "",
            "Drop / Period": "",
            "Taxable (INR)": f"{total_taxable:.2f}",
            "CGST (INR)": f"{total_cgst:.2f}",
            "SGST (INR)": f"{total_sgst:.2f}",
            "IGST (INR)": f"{total_igst:.2f}",
            "Amount (INR)": f"{total_amount:.2f}",
            "Source PDF": f"{len(items)} item(s)",
        }
    )
    pd.DataFrame(csv_rows).to_csv(csv_path, index=False)

    summary_rows = [
        {
            "Category": cat,
            "Provider": prov,
            "Total (INR)": f"{amt.quantize(Decimal('0.01')):.2f}",
        }
        for (cat, prov), amt in sorted(by_provider.items())
    ]
    summary_rows.append(
        {
            "Category": "ALL",
            "Provider": "Grand Total",
            "Total (INR)": f"{total_amount:.2f}",
        }
    )

    df_claims = pd.DataFrame(rows)
    df_summary = pd.DataFrame(summary_rows)

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df_claims.to_excel(writer, sheet_name="Claims", index=False)
        df_summary.to_excel(writer, sheet_name="Summary", index=False)

        ws_claims = writer.sheets["Claims"]
        total_row = len(df_claims) + 2
        ws_claims.cell(row=total_row, column=1, value="TOTAL")
        ws_claims.cell(row=total_row, column=8, value=f"{total_taxable:.2f}")
        ws_claims.cell(row=total_row, column=9, value=f"{total_cgst:.2f}")
        ws_claims.cell(row=total_row, column=10, value=f"{total_sgst:.2f}")
        ws_claims.cell(row=total_row, column=11, value=f"{total_igst:.2f}")
        ws_claims.cell(row=total_row, column=12, value=f"{total_amount:.2f}")
        ws_claims.cell(row=total_row, column=13, value=f"{len(items)} item(s)")

        total_fill = PatternFill(start_color="F4F6F9", end_color="F4F6F9", fill_type="solid")
        for col_idx in range(1, 14):
            cell = ws_claims.cell(row=total_row, column=col_idx)
            cell.font = Font(bold=True)
            cell.fill = total_fill

        for sheet_name in writer.sheets:
            ws = writer.sheets[sheet_name]
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = Font(bold=True)
                cell.fill = PatternFill(start_color="E8EEF5", end_color="E8EEF5", fill_type="solid")
            for col in ws.columns:
                col_letter = get_column_letter(col[0].column)
                max_len = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[col_letter].width = min(max_len + 4, 45)

    tighten_permissions(csv_path, is_dir=False)
    tighten_permissions(xlsx_path, is_dir=False)
    return csv_path, xlsx_path


def _side_matches(val: str, terms: list[str]) -> bool:
    if not terms:
        return True
    low_val = val.lower()
    return any(val == t or t.strip().lower() in low_val for t in terms if t.strip())


def filter_claims_by_route(
    claims: list[dict],
    from_terms: list[str] | None = None,
    to_terms: list[str] | None = None,
    include_round_trip: bool = False,
    providers: list[str] | None = None,
) -> list[dict]:
    """Filters verified claims by From/To location terms (with optional Up & Down round-trip) and providers."""
    from_list = [t for t in (from_terms or []) if t and t.strip()]
    to_list = [t for t in (to_terms or []) if t and t.strip()]
    prov_list = [p for p in (providers or []) if p and p.strip()]

    result = claims
    if from_list or to_list:
        filtered = []
        for r in result:
            loc_a = (r.get("details_a") or "").strip()
            loc_b = (r.get("details_b") or "").strip()
            forward_ok = _side_matches(loc_a, from_list) and _side_matches(loc_b, to_list)
            reverse_ok = include_round_trip and (
                _side_matches(loc_b, from_list) and _side_matches(loc_a, to_list)
            )
            if forward_ok or reverse_ok:
                filtered.append(r)
        result = filtered

    if prov_list:
        result = [r for r in result if r.get("provider") in prov_list]

    return result


def _parse_start_minutes(ride_time: str | None) -> int | None:
    """Parses the start timestamp of a ride (e.g. '10:00 AM → 10:35 AM' or '19:00') into minutes since midnight."""
    if not ride_time or ride_time.strip() == "-":
        return None
    first_part = ride_time.split("→", 1)[0].strip()
    m_ampm = re.search(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b", first_part, re.I)
    if m_ampm:
        hh = int(m_ampm.group(1))
        mm = int(m_ampm.group(2))
        ampm = m_ampm.group(3).upper()
        if hh == 12:
            hh = 0
        if ampm == "PM":
            hh += 12
        return hh * 60 + mm
    m_24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", first_part)
    if m_24:
        return int(m_24.group(1)) * 60 + int(m_24.group(2))
    return None


def assign_trip_directions(claims: list[dict]) -> list[dict]:
    """Labels each commute ride as 'Up' (earliest ride of the day) or 'Down' (subsequent rides that day)."""
    by_date: dict[str, list[tuple[int, int | None]]] = defaultdict(list)
    for idx, r in enumerate(claims):
        if r.get("category") == "commute":
            mins = _parse_start_minutes(r.get("ride_time"))
            by_date[str(r.get("date", ""))].append((idx, mins))
        else:
            r["trip_direction"] = "-"

    for _dt, entries in by_date.items():
        if len(entries) == 1:
            idx, mins = entries[0]
            if mins is not None and mins >= 14 * 60:
                claims[idx]["trip_direction"] = "Down"
            else:
                claims[idx]["trip_direction"] = "Up"
            continue

        timed = [(idx, mins) for idx, mins in entries if mins is not None]
        if timed:
            min_mins = min(mins for _, mins in timed)
            up_idx = next(idx for idx, mins in timed if mins == min_mins)
        else:
            up_idx = entries[0][0]
        for idx, _mins in entries:
            claims[idx]["trip_direction"] = "Up" if idx == up_idx else "Down"

    return claims


def filter_claims_by_schedule_type(claims: list[dict], mode: str) -> list[dict]:
    """Filters claims by 'all'/'All Days', 'office_days'/'Office Days (Mon–Fri)', or 'late_night'/'Late-Night (≥ 8 PM)'.

    In office-days mode, Saturday & Sunday commute rides are excluded while monthly broadband bills are kept.
    """
    norm = (mode or "").strip().lower()
    if not norm or norm in ("all", "all days"):
        return claims
    if "office" in norm or "weekday" in norm:
        kept = []
        for r in claims:
            if str(r.get("category") or "commute").lower() == "broadband":
                kept.append(r)
                continue
            dt = parse_claim_date(r.get("date"))
            if dt is not None and dt.weekday() < 5:
                kept.append(r)
        return kept
    if "late" in norm:
        kept = []
        for r in claims:
            mins = _parse_start_minutes(r.get("ride_time"))
            if mins is not None and (mins >= 20 * 60 or mins < 5 * 60):
                kept.append(r)
        return kept
    return claims
