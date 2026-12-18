from __future__ import annotations

import argparse
import calendar
import json
import os
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.emailer import build_claim_zip_bytes, is_schedule_due, send_claim_summary_email
from src.extractor import extract_claim_document, read_pdf_text
from src.fetcher import fetch_commute_pdfs
from src.gmail_oauth import fetch_gmail_oauth_pdfs, is_authenticated as is_google_authenticated
from src.ledger import (
    ClaimLedger,
    file_sha256,
    list_scheduled_reports,
    load_historical_claims_from_db,
    mark_schedule_sent,
    tighten_permissions,
)
from src.logger import end_lifecycle_run, get_module_logger, start_lifecycle_run
from src.reporter import filter_and_dedupe_claims, filter_claims_by_route, write_claim_reports

logger = get_module_logger("main")

DEFAULT_CYCLES = {
    "first-half": {"start_day": 1, "end_day": 15},
    "second-half": {"start_day": 16, "end_day": 31},
}


def emit(msg: str, level: str = "info") -> None:
    print(msg, flush=True)
    getattr(logger, level, logger.info)(msg)


def load_dotenv_file(env_path: Path) -> None:
    if not env_path.exists():
        return
    tighten_permissions(env_path, is_dir=False)
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_user_config(config_path: Path) -> dict:
    if not config_path.exists():
        return {"cycles": DEFAULT_CYCLES, "default_output_dir": "claims"}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception as exc:
        emit(f"[warn] Could not read {config_path.name}, using defaults: {exc}", level="warning")
    return {"cycles": DEFAULT_CYCLES, "default_output_dir": "claims"}


def resolve_date_window(args: argparse.Namespace, config: dict) -> tuple[date, date]:
    today = date.today()

    if args.today:
        return today, today

    if args.last_days is not None:
        if args.last_days < 1:
            raise ValueError("--last-days must be at least 1")
        return today - timedelta(days=args.last_days - 1), today

    if args.cycle:
        cycles = config.get("cycles") or DEFAULT_CYCLES
        if args.cycle not in cycles:
            available = ", ".join(sorted(cycles.keys()))
            raise ValueError(f"Unknown cycle '{args.cycle}'. Available: {available}")
        spec = cycles[args.cycle]
        last_day_of_month = calendar.monthrange(today.year, today.month)[1]
        start_day = min(max(1, int(spec["start_day"])), last_day_of_month)
        end_day = min(max(start_day, int(spec["end_day"])), last_day_of_month)
        return date(today.year, today.month, start_day), date(today.year, today.month, end_day)

    if args.start_date and args.end_date:
        start_dt = datetime.strptime(args.start_date, "%Y-%m-%d").date()
        end_dt = datetime.strptime(args.end_date, "%Y-%m-%d").date()
        if end_dt < start_dt:
            raise ValueError("--end-date cannot be earlier than --start-date")
        return start_dt, end_dt

    raise ValueError(
        "Specify a window using --today, --last-days N, --cycle <name>, or both --start-date and --end-date."
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Local-first commute & broadband claim agent with SQLite tracking and CSV/Excel reports."
    )
    parser.add_argument("--start-date", help="Start date in YYYY-MM-DD format (inclusive)")
    parser.add_argument("--end-date", help="End date in YYYY-MM-DD format (inclusive)")
    parser.add_argument("--today", action="store_true", help="Check only today's invoices (useful for nightly runs)")
    parser.add_argument("--last-days", type=int, default=None, help="Check the last N days including today")
    parser.add_argument("--cycle", help="Use a named cycle from claim_config.json (e.g. first-half, second-half)")
    parser.add_argument(
        "--category",
        choices=["all", "commute", "broadband"],
        default="all",
        help="Filter exported report by claim category (default: all)",
    )
    parser.add_argument(
        "--local-dir",
        type=Path,
        default=None,
        help="Process PDFs from a local directory instead of fetching via IMAP",
    )
    parser.add_argument(
        "--reprocess",
        action="store_true",
        help="Include PDFs/invoices already recorded in data/claims.db",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview extracted claims and totals without writing to data/claims.db",
    )
    parser.add_argument(
        "--mask-account",
        action="store_true",
        help="Mask broadband customer/account numbers in exported CSV/Excel reports",
    )
    parser.add_argument(
        "--send-scheduled",
        action="store_true",
        help="Evaluate saved email schedules in data/claims.db and send any due route-filtered summaries",
    )
    return parser


def _resolve_schedule_period(period_name: str) -> tuple[date, date]:
    today_d = date.today()
    if period_name == "Current Month":
        return date(today_d.year, today_d.month, 1), today_d
    if period_name == "Last 15 Days":
        return today_d - timedelta(days=14), today_d
    if period_name == "Last 30 Days":
        return today_d - timedelta(days=29), today_d
    return date(2020, 1, 1), date(2030, 12, 31)


def run_due_schedules(db_path: Path, output_dir: Path, data_dir: Path) -> None:
    schedules = list_scheduled_reports(db_path)
    if not schedules:
        emit("No scheduled email reports configured.")
        return

    all_items = load_historical_claims_from_db(db_path)
    for sch in schedules:
        if not is_schedule_due(sch):
            continue
        start_dt, end_dt = _resolve_schedule_period(sch.get("period", "Current Month"))
        verified = filter_and_dedupe_claims(
            all_items,
            start_date=start_dt,
            end_date=end_dt,
            mask_account=bool(sch.get("mask_account")),
        )
        cat = sch.get("category", "")
        if "Rides" in cat:
            verified = [r for r in verified if r.get("category") == "commute"]
        elif "Broadband" in cat:
            verified = [r for r in verified if r.get("category") == "broadband"]

        from_terms = [t.strip() for t in (sch.get("from_filter") or "").split(",") if t.strip()]
        to_terms = [t.strip() for t in (sch.get("to_filter") or "").split(",") if t.strip()]
        verified = filter_claims_by_route(
            verified,
            from_terms=from_terms,
            to_terms=to_terms,
            include_round_trip=bool(sch.get("include_round_trip")),
        )
        if not verified:
            emit(f"[skip] Schedule #{sch['id']} matched 0 claims.")
            continue

        zip_bytes, _, _, _ = build_claim_zip_bytes(verified, start_dt, end_dt, output_dir, data_dir)
        route_label = (
            f"{sch.get('from_filter') or 'Any'} ↔ {sch.get('to_filter') or 'Any'}"
            if sch.get("include_round_trip")
            else f"{sch.get('from_filter') or 'Any'} → {sch.get('to_filter') or 'Any'}"
        )
        send_claim_summary_email(
            recipient_email=sch["recipient_email"],
            claims=verified,
            start_dt=start_dt,
            end_dt=end_dt,
            zip_bytes=zip_bytes,
            route_label=route_label,
        )
        mark_schedule_sent(int(sch["id"]), date.today().isoformat(), db_path=db_path)
        emit(f"[sent] Schedule #{sch['id']} ({len(verified)} items) -> {sch['recipient_email']}")


def main() -> None:
    load_dotenv_file(PROJECT_ROOT / ".env")
    config = load_user_config(PROJECT_ROOT / "claim_config.json")
    args = build_arg_parser().parse_args()

    if args.send_scheduled:
        base_out = PROJECT_ROOT / config.get("default_output_dir", "claims")
        run_due_schedules(
            db_path=PROJECT_ROOT / "data" / "claims.db",
            output_dir=base_out,
            data_dir=PROJECT_ROOT / "data",
        )
        return

    start_dt, end_dt = resolve_date_window(args, config)
    batch_tag = f"{start_dt.isoformat()}_to_{end_dt.isoformat()}"
    base_out = PROJECT_ROOT / config.get("default_output_dir", "claims")
    claim_folder = base_out / batch_tag
    invoices_dir = claim_folder / "invoices"
    db_path = PROJECT_ROOT / "data" / "claims.db"

    run_ctx = start_lifecycle_run(
        action=f"PROCESS_WINDOW_{batch_tag}",
        source="cli",
        extra={
            "start_date": str(start_dt),
            "end_date": str(end_dt),
            "dry_run": args.dry_run,
            "reprocess": args.reprocess,
            "local_dir": str(args.local_dir) if args.local_dir else None,
        },
    )

    emit(f"Starting run [{run_ctx.run_id}] for window {batch_tag} (dry_run={args.dry_run}, reprocess={args.reprocess})")

    run_status = "SUCCESS"
    item_count = 0
    total_amount = 0.0
    error_detail = ""

    try:
        if args.local_dir:
            pdf_files = sorted(args.local_dir.glob("*.pdf"))
            emit(f"Window {batch_tag}: found {len(pdf_files)} local PDF(s) in {args.local_dir}")
        elif is_google_authenticated():
            emit(f"Window {batch_tag}: syncing via Google OAuth 2.0 (Gmail REST API)...")
            pdf_files = fetch_gmail_oauth_pdfs(
                start_date=datetime.combine(start_dt, datetime.min.time()),
                end_date=datetime.combine(end_dt, datetime.max.time()),
                out_dir=invoices_dir,
            )
            if invoices_dir.exists():
                tighten_permissions(invoices_dir, is_dir=True)
            emit(f"Window {batch_tag}: downloaded {len(pdf_files)} unique PDF(s) via Gmail API to {invoices_dir}")
        else:
            imap_host = os.environ.get("IMAP_HOST", "imap.gmail.com")
            imap_user = os.environ.get("IMAP_USER", "")
            imap_pass = os.environ.get("IMAP_APP_PASSWORD", "")
            if not imap_user or not imap_pass:
                raise RuntimeError(
                    "No sync method configured. Please connect with Google OAuth (Tab 3 in the Web Assistant), "
                    "or pass --local-dir to process local files, or set IMAP credentials in .env."
                )

            pdf_files = fetch_commute_pdfs(
                imap_host=imap_host,
                user_email=imap_user,
                app_password=imap_pass,
                start_date=datetime.combine(start_dt, datetime.min.time()),
                end_date=datetime.combine(end_dt, datetime.max.time()),
                out_dir=invoices_dir,
            )
            if invoices_dir.exists():
                tighten_permissions(invoices_dir, is_dir=True)
            emit(f"Window {batch_tag}: downloaded {len(pdf_files)} unique PDF(s) to {invoices_dir}")

        ledger = ClaimLedger(db_path)
        parsed_items: list[dict] = []

        try:
            for pdf_path in pdf_files:
                digest = file_sha256(pdf_path)
                if not args.reprocess and ledger.is_already_recorded(digest, None):
                    emit(f"[skip] Already in ledger: {pdf_path.name}")
                    continue

                try:
                    text = read_pdf_text(pdf_path)
                    if not text:
                        emit(f"[skip] No readable text in {pdf_path.name}")
                        continue

                    doc = extract_claim_document(pdf_path)
                    if not args.reprocess and ledger.is_already_recorded(digest, doc.invoice_id):
                        emit(f"[skip] Duplicate invoice in ledger: {pdf_path.name} ({doc.invoice_id})")
                        continue

                    record = doc.model_dump()
                    record["source_file"] = pdf_path.name
                    record["file_hash"] = digest
                    parsed_items.append(record)
                    emit(
                        f"[ok]   {pdf_path.name} -> [{record.get('category')}] {record.get('provider')} "
                        f"| Inv: {record.get('invoice_id')} | GSTIN: {record.get('gstin')} "
                        f"| {record.get('claim_date')} | INR {record.get('amount_inr')}"
                    )
                except Exception as exc:
                    emit(f"[warn] Failed on {pdf_path.name}: {exc}", level="warning")

            verified = filter_and_dedupe_claims(
                parsed_items,
                start_dt,
                end_dt,
                mask_account=args.mask_account,
            )
            if args.category != "all":
                verified = [r for r in verified if r["category"] == args.category]

            csv_path, xlsx_path = write_claim_reports(verified, start_dt, end_dt, claim_folder)

            if not args.dry_run:
                for item in verified:
                    ledger.record_claim(
                        file_hash=item["file_hash"],
                        invoice_id=item["invoice_id"],
                        category=item["category"],
                        provider=item["provider"],
                        claim_date=item["date"],
                        amount_inr=item["amount_decimal"],
                        gstin=item["gstin"],
                        taxable_amount_inr=item["taxable_decimal"],
                        cgst_inr=item["cgst_decimal"],
                        sgst_inr=item["sgst_decimal"],
                        igst_inr=item["igst_decimal"],
                        claim_batch=batch_tag,
                        source_file=item["source_file"],
                    )
        finally:
            ledger.close()

        grand_total = sum((r["amount_decimal"] for r in verified), Decimal("0.00")).quantize(Decimal("0.01"))
        item_count = len(verified)
        total_amount = float(grand_total)
        mode_note = " (dry-run, not saved to ledger)" if args.dry_run else ""
        emit(f"Saved {len(verified)} verified item(s){mode_note} | Total Amount (INR): {grand_total:.2f}")
        emit(f"  CSV : {csv_path}")
        emit(f"  XLSX: {xlsx_path}")

    except Exception as exc:
        run_status = "FAILED"
        error_detail = str(exc)
        emit(f"[error] Run aborted: {exc}", level="error")
        raise
    finally:
        end_lifecycle_run(
            ctx=run_ctx,
            status=run_status,
            items_count=item_count,
            total_amount_inr=total_amount,
            details=error_detail,
        )


if __name__ == "__main__":
    main()