"""Shared, UI-agnostic business logic for Commute & Broadband Claim Agent.

Used by the FastAPI backend (and reusable by Streamlit / CLI) so extraction,
workspace isolation, deduplication, analytics aggregation, and ZIP export
never depend on any UI framework.
"""

from __future__ import annotations

import hashlib
import io
import os
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from src.emailer import build_claim_zip_bytes
from src.extractor import (
    ClaimDocument,
    apply_guardrails,
    check_cloud_llm_status,
    check_ollama_status,
    fallback_rule_based_parse,
    parse_document_text,
    smart_hybrid_parse,
)
from src.fetcher import sanitize_filename
from src.gmail_oauth import fetch_gmail_oauth_pdfs
from src.ledger import (
    ClaimLedger,
    file_sha256,
    load_historical_claims_from_db,
    save_items_to_ledger,
    tighten_permissions,
)
from src.logger import current_local_datetime, end_lifecycle_run, start_lifecycle_run
from src.reporter import (
    assign_trip_directions,
    filter_and_dedupe_claims,
    filter_claims_by_route,
    filter_claims_by_schedule_type,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = PROJECT_ROOT / "data"
USERS_ROOT = DATA_ROOT / "users"
RECYCLE_RETENTION_DAYS = 30


def _ensure_deleted_at_column(db_path: Path) -> None:
    """Safely adds deleted_at column for 30-day soft-delete Recycle Bin support."""
    import sqlite3

    if not db_path.exists():
        return
    conn = sqlite3.connect(str(db_path))
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(claims)").fetchall()}
        if "deleted_at" not in cols:
            conn.execute("ALTER TABLE claims ADD COLUMN deleted_at TEXT")
            conn.commit()
    finally:
        conn.close()


def _purge_expired_trash(db_path: Path) -> int:
    """Auto-purges Recycle Bin items older than RECYCLE_RETENTION_DAYS (30 days)."""
    import sqlite3

    if not db_path.exists():
        return 0
    _ensure_deleted_at_column(db_path)
    cutoff = (datetime.now() - timedelta(days=RECYCLE_RETENTION_DAYS)).isoformat()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(
            "DELETE FROM claims WHERE deleted_at IS NOT NULL AND deleted_at != '' AND deleted_at < ?",
            (cutoff,),
        )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


def _get_deleted_hashes(db_path: Path) -> set[str]:
    import sqlite3

    if not db_path.exists():
        return set()
    _ensure_deleted_at_column(db_path)
    _purge_expired_trash(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT file_hash FROM claims WHERE deleted_at IS NOT NULL AND deleted_at != ''"
        ).fetchall()
        return {r[0] for r in rows if r[0]}
    finally:
        conn.close()


def load_env_file() -> None:
    """Loads key=value pairs from project root .env without overwriting existing env vars."""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    parsed: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            parsed[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in parsed.items():
        os.environ.setdefault(k, v)


def is_public_mode() -> bool:
    return os.getenv("PUBLIC_MODE", "false").strip().lower() in ("1", "true", "yes")


def get_workspace_paths(user_email: str | None = None) -> dict[str, Path]:
    """Returns isolated storage paths for a signed-in user (public) or local workspace."""
    if is_public_mode() or user_email:
        if user_email:
            slug = hashlib.sha256(user_email.strip().lower().encode("utf-8")).hexdigest()[:16]
        else:
            slug = "anonymous"
        base = USERS_ROOT / slug
    else:
        base = PROJECT_ROOT

    data_dir = base / "data"
    claims_dir = base / "claims"
    db_path = data_dir / "claims.db"

    data_dir.mkdir(parents=True, exist_ok=True)
    claims_dir.mkdir(parents=True, exist_ok=True)
    tighten_permissions(data_dir, is_dir=True)
    tighten_permissions(claims_dir, is_dir=True)

    if not db_path.exists():
        ClaimLedger(db_path).close()

    return {
        "base": base,
        "data_dir": data_dir,
        "claims_dir": claims_dir,
        "db_path": db_path,
    }


def delete_user_workspace(user_email: str | None = None) -> bool:
    """Permanently deletes an isolated user workspace (DB, cached PDFs, uploads).

    Strictly guards that the deleted directory is a direct child of USERS_ROOT
    when deleting per-user workspaces in public mode.
    """
    import shutil

    if is_public_mode() or user_email:
        slug = (
            hashlib.sha256(user_email.strip().lower().encode("utf-8")).hexdigest()[:16]
            if user_email
            else "anonymous"
        )
        target = (USERS_ROOT / slug).resolve()
        users_root_resolved = USERS_ROOT.resolve()
        if target.parent != users_root_resolved or not target.exists():
            return False
        shutil.rmtree(target, ignore_errors=False)
        return True

    # Local mode: clear ledger & downloaded claims without removing project root
    removed = False
    for path in (PROJECT_ROOT / "data" / "claims.db",):
        if path.exists():
            path.unlink()
            removed = True
    for folder in (PROJECT_ROOT / "claims", PROJECT_ROOT / "data" / "uploads"):
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=False)
            folder.mkdir(parents=True, exist_ok=True)
            tighten_permissions(folder, is_dir=True)
            removed = True
    return removed


def default_engine_mode() -> str:
    """Selects the best available extraction engine based on configured credentials."""
    if os.environ.get("DISABLE_LLM", "").strip().lower() in ("1", "true", "yes"):
        return "rule"
    cloud = check_cloud_llm_status()
    if cloud.get("configured"):
        return "hybrid"
    if not is_public_mode():
        ollama = check_ollama_status()
        if ollama.get("available"):
            return "ollama"
    return "rule"


def extract_from_pdf_stream(
    stream: io.BytesIO | Path,
    filename: str,
    engine_mode: str = "rule",
) -> ClaimDocument:
    """Extracts text and runs parsing on any PDF file, text receipt, or in-memory upload."""
    if filename.lower().endswith(".txt"):
        if isinstance(stream, Path):
            doc_text = stream.read_text(encoding="utf-8", errors="ignore").strip()
        else:
            raw = stream.read()
            doc_text = raw.decode("utf-8", errors="ignore").strip() if isinstance(raw, bytes) else str(raw).strip()
    else:
        reader = PdfReader(str(stream)) if isinstance(stream, Path) else PdfReader(stream)
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
        doc_text = "\n\n".join(t for t in pages if t).strip()

    if not doc_text:
        return ClaimDocument(provider="Unknown", amount_inr=0.0)

    if engine_mode == "rule":
        doc = fallback_rule_based_parse(doc_text, filename=filename)
        return apply_guardrails(doc, doc_text, filename=filename)
    if engine_mode == "hybrid":
        return smart_hybrid_parse(doc_text, filename=filename)
    return parse_document_text(doc_text, filename=filename)


def _doc_to_item(doc: ClaimDocument, source_file: str, f_hash: str) -> dict[str, Any]:
    amt = float(doc.amount_inr or 0.0)
    return {
        "claim_date": doc.claim_date or doc.ride_date or current_local_datetime().date().isoformat(),
        "date": doc.claim_date or doc.ride_date or current_local_datetime().date().isoformat(),
        "category": doc.category or "commute",
        "provider": doc.provider or "Unknown",
        "invoice_id": doc.invoice_id or "",
        "amount_inr": amt,
        "amount_decimal": Decimal(str(amt)),
        "gstin": doc.gstin or "",
        "taxable_amount_inr": doc.taxable_amount_inr,
        "cgst_inr": doc.cgst_inr,
        "sgst_inr": doc.sgst_inr,
        "igst_inr": doc.igst_inr,
        "source_file": source_file,
        "file_hash": f_hash,
        "pickup": doc.pickup or "",
        "drop": doc.drop or "",
        "ride_time": doc.ride_time or "",
    }


def _save_parsed_items(
    docs_to_parse: list[tuple[str, io.BytesIO | Path, str]],
    workspace: dict[str, Path],
    engine_mode: str,
    batch_name: str,
    require_known_provider: bool = False,
) -> dict[str, Any]:
    db_path = workspace["db_path"]
    cached_by_hash = {
        item["file_hash"]: item
        for item in load_historical_claims_from_db(db_path)
        if item.get("file_hash")
    }

    parsed_items: list[dict[str, Any]] = []
    skipped_cached = 0
    skipped_unrecognized = 0
    failed_files: list[str] = []

    for filename, stream, f_hash in docs_to_parse:
        if f_hash and f_hash in cached_by_hash:
            skipped_cached += 1
            continue
        try:
            doc = extract_from_pdf_stream(stream, filename=filename, engine_mode=engine_mode)
            if doc and float(doc.amount_inr or 0.0) > 0:
                provider_name = (doc.provider or "").strip()
                if require_known_provider and provider_name.lower() in ("", "other", "unknown"):
                    skipped_unrecognized += 1
                    continue
                parsed_items.append(_doc_to_item(doc, source_file=filename, f_hash=f_hash))
            else:
                failed_files.append(filename)
        except Exception:
            failed_files.append(filename)

    saved_count = 0
    if parsed_items:
        saved_count = save_items_to_ledger(parsed_items, batch_name=batch_name, db_path=db_path)

    return {
        "discovered": len(docs_to_parse),
        "parsed": len(parsed_items),
        "saved": saved_count,
        "skipped_cached": skipped_cached,
        "skipped_unrecognized": skipped_unrecognized,
        "failed": failed_files,
        "engine_mode": engine_mode,
    }


def sync_gmail_for_user(
    user_email: str | None,
    token_store: dict[str, Any],
    start_date: date,
    end_date: date,
    category_filter: str = "all",
    engine_mode: str | None = None,
) -> dict[str, Any]:
    """Fetches Gmail receipts for the date window, extracts, deduplicates, and persists."""
    mode = engine_mode or default_engine_mode()
    workspace = get_workspace_paths(user_email)
    run_ctx = start_lifecycle_run(action="gmail_sync", source="api")
    started = time.perf_counter()

    try:
        out_dir = workspace["claims_dir"] / f"sync_{date.today().isoformat()}"
        fetched_paths = fetch_gmail_oauth_pdfs(
            start_date=datetime.combine(start_date, datetime.min.time()),
            end_date=datetime.combine(end_date, datetime.max.time()),
            out_dir=out_dir,
            token_store=token_store,
            category_filter=category_filter,
        )
        docs = [(p.name, p, file_sha256(p)) for p in fetched_paths]
        result = _save_parsed_items(
            docs_to_parse=docs,
            workspace=workspace,
            engine_mode=mode,
            batch_name=f"gmail_{start_date.isoformat()}_{end_date.isoformat()}",
            require_known_provider=True,
        )
        result["duration_sec"] = round(time.perf_counter() - started, 2)
        end_lifecycle_run(run_ctx, status="success", details=result)
        return result
    except Exception as exc:
        end_lifecycle_run(run_ctx, status="error", details={"error": str(exc)})
        raise


def ingest_uploaded_files(
    user_email: str | None,
    files: list[tuple[str, bytes]],
    engine_mode: str | None = None,
) -> dict[str, Any]:
    """Saves uploaded PDF/TXT receipts (local/non-public mode) and extracts claims."""
    mode = engine_mode or default_engine_mode()
    workspace = get_workspace_paths(user_email)
    run_ctx = start_lifecycle_run(action="upload_ingest", source="api")
    started = time.perf_counter()

    try:
        upload_dir = workspace["data_dir"] / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        tighten_permissions(upload_dir, is_dir=True)

        docs: list[tuple[str, io.BytesIO | Path, str]] = []
        for raw_name, payload in files:
            safe_name = sanitize_filename(raw_name or "receipt.pdf")
            if not safe_name.lower().endswith((".pdf", ".txt")):
                continue
            target = upload_dir / safe_name
            target.write_bytes(payload)
            tighten_permissions(target)
            docs.append((safe_name, target, file_sha256(target)))

        result = _save_parsed_items(
            docs_to_parse=docs,
            workspace=workspace,
            engine_mode=mode,
            batch_name=f"upload_{date.today().isoformat()}",
        )
        result["duration_sec"] = round(time.perf_counter() - started, 2)
        end_lifecycle_run(run_ctx, status="success", details=result)
        return result
    except Exception as exc:
        end_lifecycle_run(run_ctx, status="error", details={"error": str(exc)})
        raise


def _serialize_claim(row: dict[str, Any], index: int) -> dict[str, Any]:
    def _to_float(val: Any) -> float:
        if val is None or val == "":
            return 0.0
        try:
            return round(float(val), 2)
        except Exception:
            return 0.0

    raw_date = row.get("claim_date") or row.get("date") or ""
    date_str = raw_date.isoformat() if isinstance(raw_date, (date, datetime)) else str(raw_date)
    pickup_raw = str(row.get("pickup") or row.get("details_a") or "").strip()
    drop_raw = str(row.get("drop") or row.get("details_b") or "").strip()
    pickup_val = "" if pickup_raw == "-" else pickup_raw
    drop_val = "" if drop_raw == "-" else drop_raw
    return {
        "id": row.get("file_hash") or f"{date_str}-{index}",
        "claim_date": date_str,
        "category": str(row.get("category") or "commute"),
        "provider": str(row.get("provider") or "Unknown"),
        "invoice_id": str(row.get("invoice_id") or "-"),
        "amount_inr": _to_float(row.get("amount_inr") or row.get("amount_decimal")),
        "taxable_amount_inr": _to_float(row.get("taxable_amount_inr") or row.get("taxable_decimal")),
        "cgst_inr": _to_float(row.get("cgst_inr") or row.get("cgst_decimal")),
        "sgst_inr": _to_float(row.get("sgst_inr") or row.get("sgst_decimal")),
        "igst_inr": _to_float(row.get("igst_inr") or row.get("igst_decimal")),
        "gstin": str(row.get("gstin") or "-"),
        "source_file": str(row.get("source_file") or ""),
        "file_hash": str(row.get("file_hash") or ""),
        "pickup": pickup_val,
        "drop": drop_val,
        "ride_time": str(row.get("ride_time") or "").strip(),
        "trip_direction": str(row.get("trip_direction") or "").strip(),
    }


def query_claims_and_analytics(
    user_email: str | None,
    start_date: date | None = None,
    end_date: date | None = None,
    category: str = "all",
    provider: str = "all",
    pickup_query: str = "",
    drop_query: str = "",
    schedule_mode: str = "all",
    direction: str = "all",
    search: str = "",
) -> dict[str, Any]:
    """Returns filtered, deduplicated claims plus KPI summary and chart series."""
    workspace = get_workspace_paths(user_email)
    trashed = _get_deleted_hashes(workspace["db_path"])
    all_raw = [
        r for r in load_historical_claims_from_db(workspace["db_path"])
        if (r.get("file_hash") or "") not in trashed
    ]

    today = current_local_datetime().date()
    eff_start = start_date or (today - timedelta(days=365))
    eff_end = end_date or today

    filtered = filter_and_dedupe_claims(all_raw, start_date=eff_start, end_date=eff_end)
    filtered = assign_trip_directions(filtered)

    if category and category != "all":
        filtered = [r for r in filtered if str(r.get("category", "")).lower() == category.lower()]

    if provider and provider != "all":
        filtered = [r for r in filtered if str(r.get("provider", "")).lower() == provider.lower()]

    if pickup_query or drop_query:
        filtered = filter_claims_by_route(
            filtered,
            from_terms=[pickup_query] if pickup_query else None,
            to_terms=[drop_query] if drop_query else None,
        )

    if schedule_mode and schedule_mode != "all":
        filtered = filter_claims_by_schedule_type(filtered, mode=schedule_mode)

    if direction and direction != "all":
        filtered = [
            r for r in filtered if str(r.get("trip_direction", "")).lower() == direction.lower()
        ]

    if search.strip():
        needle = search.strip().lower()
        filtered = [
            r
            for r in filtered
            if needle in str(r.get("provider", "")).lower()
            or needle in str(r.get("invoice_id", "")).lower()
            or needle in str(r.get("pickup") or r.get("details_a") or "").lower()
            or needle in str(r.get("drop") or r.get("details_b") or "").lower()
            or needle in str(r.get("source_file", "")).lower()
        ]

    claims = [_serialize_claim(r, idx) for idx, r in enumerate(filtered)]
    claims.sort(key=lambda c: c["claim_date"], reverse=True)

    # Aggregations
    total_spend = round(sum(c["amount_inr"] for c in claims), 2)
    commute_spend = round(sum(c["amount_inr"] for c in claims if c["category"] == "commute"), 2)
    broadband_spend = round(sum(c["amount_inr"] for c in claims if c["category"] == "broadband"), 2)
    gst_total = round(sum(c["cgst_inr"] + c["sgst_inr"] + c["igst_inr"] for c in claims), 2)
    avg_claim = round(total_spend / len(claims), 2) if claims else 0.0

    by_month: dict[str, dict[str, float]] = defaultdict(lambda: {"commute": 0.0, "broadband": 0.0, "total": 0.0})
    by_provider: dict[str, dict[str, Any]] = defaultdict(lambda: {"amount": 0.0, "count": 0})
    by_category: dict[str, float] = defaultdict(float)
    weekday_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    by_weekday_map: dict[int, dict[str, Any]] = {
        idx: {"day": name, "amount": 0.0, "count": 0} for idx, name in enumerate(weekday_names)
    }
    by_route_map: dict[tuple[str, str], dict[str, Any]] = {}

    for c in claims:
        ym = c["claim_date"][:7] if len(c["claim_date"]) >= 7 else "Unknown"
        by_month[ym][c["category"] if c["category"] in ("commute", "broadband") else "commute"] += c["amount_inr"]
        by_month[ym]["total"] += c["amount_inr"]

        by_provider[c["provider"]]["amount"] += c["amount_inr"]
        by_provider[c["provider"]]["count"] += 1
        by_category[c["category"]] += c["amount_inr"]

        try:
            d_obj = date.fromisoformat(c["claim_date"][:10])
            wd = d_obj.weekday()
            by_weekday_map[wd]["amount"] += c["amount_inr"]
            by_weekday_map[wd]["count"] += 1
        except Exception:
            pass

        p_loc = c["pickup"].strip()
        d_loc = c["drop"].strip()
        if p_loc and d_loc and p_loc != "-" and d_loc != "-":
            key = (p_loc.lower(), d_loc.lower())
            entry = by_route_map.get(key)
            if entry is None:
                entry = {"pickup": p_loc, "drop": d_loc, "count": 0, "amount": 0.0}
                by_route_map[key] = entry
            entry["count"] += 1
            entry["amount"] += c["amount_inr"]

    # Previous equal-length window for Apple Card-style delta comparison
    window_days = max(1, (eff_end - eff_start).days + 1)
    prev_end = eff_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=window_days - 1)
    prev_filtered = filter_and_dedupe_claims(all_raw, start_date=prev_start, end_date=prev_end)
    if category and category != "all":
        prev_filtered = [r for r in prev_filtered if str(r.get("category", "")).lower() == category.lower()]
    if provider and provider != "all":
        prev_filtered = [r for r in prev_filtered if str(r.get("provider", "")).lower() == provider.lower()]
    if pickup_query or drop_query:
        prev_filtered = filter_claims_by_route(
            prev_filtered,
            from_terms=[pickup_query] if pickup_query else None,
            to_terms=[drop_query] if drop_query else None,
        )
    if schedule_mode and schedule_mode != "all":
        prev_filtered = filter_claims_by_schedule_type(prev_filtered, mode=schedule_mode)
    prev_total_spend = round(
        sum(
            float(r.get("amount_inr") or r.get("amount_decimal") or 0.0)
            for r in prev_filtered
        ),
        2,
    )
    delta_pct: float | None = None
    if prev_total_spend > 0:
        delta_pct = round(((total_spend - prev_total_spend) / prev_total_spend) * 100, 1)

    monthly_series = [
        {
            "month": m,
            "commute": round(vals["commute"], 2),
            "broadband": round(vals["broadband"], 2),
            "total": round(vals["total"], 2),
        }
        for m, vals in sorted(by_month.items())
    ]

    provider_series = sorted(
        [
            {"provider": p, "amount": round(v["amount"], 2), "count": v["count"]}
            for p, v in by_provider.items()
        ],
        key=lambda x: x["amount"],
        reverse=True,
    )

    category_series = [
        {"category": k.capitalize(), "amount": round(v, 2)}
        for k, v in sorted(by_category.items(), key=lambda item: item[1], reverse=True)
    ]

    weekday_series = [
        {"day": by_weekday_map[i]["day"], "amount": round(by_weekday_map[i]["amount"], 2), "count": by_weekday_map[i]["count"]}
        for i in range(7)
    ]

    route_series = sorted(
        [
            {
                "pickup": v["pickup"],
                "drop": v["drop"],
                "count": v["count"],
                "amount": round(v["amount"], 2),
                "avg": round(v["amount"] / v["count"], 2) if v["count"] else 0.0,
            }
            for v in by_route_map.values()
        ],
        key=lambda x: (x["count"], x["amount"]),
        reverse=True,
    )[:5]

    available_providers = sorted({str(r.get("provider") or "Unknown") for r in all_raw})

    return {
        "claims": claims,
        "summary": {
            "total_spend": total_spend,
            "commute_spend": commute_spend,
            "broadband_spend": broadband_spend,
            "gst_total": gst_total,
            "avg_claim": avg_claim,
            "claim_count": len(claims),
            "prev_total_spend": prev_total_spend,
            "delta_pct": delta_pct,
        },
        "charts": {
            "monthly": monthly_series,
            "by_provider": provider_series,
            "by_category": category_series,
            "by_weekday": weekday_series,
            "by_route": route_series,
        },
        "filters": {
            "providers": available_providers,
            "start_date": eff_start.isoformat(),
            "end_date": eff_end.isoformat(),
        },
    }


def delete_claims_for_user(
    user_email: str | None,
    claim_ids: list[str],
) -> int:
    """Soft-deletes claims to the Recycle Bin (retained for 30 days before auto-purge)."""
    clean_ids = [cid.strip() for cid in claim_ids if cid and cid.strip()]
    if not clean_ids:
        return 0
    import sqlite3

    workspace = get_workspace_paths(user_email)
    db_path = workspace["db_path"]
    if not db_path.exists():
        return 0
    _ensure_deleted_at_column(db_path)
    now_iso = datetime.now().isoformat()
    conn = sqlite3.connect(str(db_path))
    try:
        placeholders = ",".join("?" for _ in clean_ids)
        cur = conn.execute(
            f"UPDATE claims SET deleted_at = ? WHERE file_hash IN ({placeholders})",
            [now_iso, *clean_ids],
        )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


def list_recycle_bin_claims(user_email: str | None) -> list[dict[str, Any]]:
    """Lists soft-deleted receipts currently in the Recycle Bin with remaining days."""
    import sqlite3

    workspace = get_workspace_paths(user_email)
    db_path = workspace["db_path"]
    if not db_path.exists():
        return []
    _ensure_deleted_at_column(db_path)
    _purge_expired_trash(db_path)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT claim_date, category, provider, invoice_id, amount_inr,
                   source_file, file_hash, pickup, drop_loc, ride_time, deleted_at
            FROM claims
            WHERE deleted_at IS NOT NULL AND deleted_at != ''
            ORDER BY deleted_at DESC
            """
        ).fetchall()
        now = datetime.now()
        out: list[dict[str, Any]] = []
        for r in rows:
            days_left = RECYCLE_RETENTION_DAYS
            try:
                dt = datetime.fromisoformat(r["deleted_at"])
                elapsed = (now - dt).days
                days_left = max(0, RECYCLE_RETENTION_DAYS - elapsed)
            except Exception:
                pass
            out.append(
                {
                    "id": r["file_hash"] or "",
                    "claim_date": str(r["claim_date"] or ""),
                    "category": str(r["category"] or "commute"),
                    "provider": str(r["provider"] or "Unknown"),
                    "invoice_id": str(r["invoice_id"] or "-"),
                    "amount_inr": round(float(r["amount_inr"] or 0.0), 2),
                    "source_file": str(r["source_file"] or ""),
                    "pickup": str(r["pickup"] or ""),
                    "drop": str(r["drop_loc"] or ""),
                    "ride_time": str(r["ride_time"] or ""),
                    "deleted_at": str(r["deleted_at"] or ""),
                    "days_remaining": days_left,
                }
            )
        return out
    finally:
        conn.close()


def restore_claims_for_user(
    user_email: str | None,
    claim_ids: list[str],
) -> int:
    """Restores soft-deleted claims from the Recycle Bin back into the active ledger."""
    clean_ids = [cid.strip() for cid in claim_ids if cid and cid.strip()]
    if not clean_ids:
        return 0
    import sqlite3

    workspace = get_workspace_paths(user_email)
    db_path = workspace["db_path"]
    if not db_path.exists():
        return 0
    _ensure_deleted_at_column(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        placeholders = ",".join("?" for _ in clean_ids)
        cur = conn.execute(
            f"UPDATE claims SET deleted_at = NULL WHERE file_hash IN ({placeholders})",
            clean_ids,
        )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


def purge_claims_for_user(
    user_email: str | None,
    claim_ids: list[str] | None = None,
) -> int:
    """Permanently deletes specified Recycle Bin items, or empties the entire bin if None."""
    import sqlite3

    workspace = get_workspace_paths(user_email)
    db_path = workspace["db_path"]
    if not db_path.exists():
        return 0
    _ensure_deleted_at_column(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        if claim_ids:
            clean_ids = [cid.strip() for cid in claim_ids if cid and cid.strip()]
            if not clean_ids:
                return 0
            placeholders = ",".join("?" for _ in clean_ids)
            cur = conn.execute(
                f"DELETE FROM claims WHERE deleted_at IS NOT NULL AND deleted_at != '' AND file_hash IN ({placeholders})",
                clean_ids,
            )
        else:
            cur = conn.execute(
                "DELETE FROM claims WHERE deleted_at IS NOT NULL AND deleted_at != ''"
            )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


def update_claim_for_user(
    user_email: str | None,
    claim_id: str,
    provider: str | None = None,
    category: str | None = None,
    pickup: str | None = None,
    drop: str | None = None,
) -> bool:
    """Updates editable display fields for a claim inside the user's isolated SQLite ledger."""
    clean_id = (claim_id or "").strip()
    if not clean_id:
        return False
    import sqlite3

    workspace = get_workspace_paths(user_email)
    db_path = workspace["db_path"]
    if not db_path.exists():
        return False
    _ensure_deleted_at_column(db_path)

    updates: list[str] = []
    params: list[Any] = []
    if provider is not None:
        clean_prov = provider.strip()[:80]
        if clean_prov:
            updates.append("provider = ?")
            params.append(clean_prov)
    if category is not None:
        cat_low = category.strip().lower()
        if cat_low in ("commute", "broadband"):
            updates.append("category = ?")
            params.append(cat_low)
    if pickup is not None:
        updates.append("pickup = ?")
        params.append(pickup.strip()[:240])
    if drop is not None:
        updates.append("drop_loc = ?")
        params.append(drop.strip()[:240])

    if not updates:
        return False

    params.append(clean_id)
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(
            f"UPDATE claims SET {', '.join(updates)} WHERE file_hash = ?",
            params,
        )
        conn.commit()
        return (cur.rowcount or 0) > 0
    finally:
        conn.close()


def find_claim_file_for_user(user_email: str | None, claim_id: str) -> Path | None:
    """Safely locates the receipt PDF file for a claim inside the user's isolated workspace."""
    clean_id = (claim_id or "").strip()
    if not clean_id:
        return None
    import sqlite3

    workspace = get_workspace_paths(user_email)
    db_path = workspace["db_path"]
    if not db_path.exists():
        return None

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT source_file FROM claims WHERE file_hash = ? LIMIT 1",
            (clean_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row or not row["source_file"]:
        return None

    filename = Path(str(row["source_file"])).name
    if not filename or ".." in filename or "/" in filename or "\\" in filename:
        return None

    for root_dir in (workspace["claims_dir"], workspace["data_dir"] / "uploads"):
        if not root_dir.exists():
            continue
        root_resolved = root_dir.resolve()
        direct = (root_resolved / filename).resolve()
        if direct.is_relative_to(root_resolved) and direct.is_file():
            return direct
        for candidate in root_resolved.rglob(filename):
            resolved = candidate.resolve()
            if resolved.is_relative_to(root_resolved) and resolved.is_file():
                return resolved
    return None


def export_claim_package(
    user_email: str | None,
    claim_ids: list[str] | None,
    start_date: date,
    end_date: date,
    category: str = "all",
    provider: str = "all",
    pickup_query: str = "",
    drop_query: str = "",
    schedule_mode: str = "all",
    direction: str = "all",
    search: str = "",
) -> tuple[bytes, bytes, bytes, int]:
    """Builds ZIP, XLSX, and CSV bytes for either selected claim IDs or the filtered date window."""
    workspace = get_workspace_paths(user_email)
    trashed = _get_deleted_hashes(workspace["db_path"])
    all_raw = [
        r for r in load_historical_claims_from_db(workspace["db_path"])
        if (r.get("file_hash") or "") not in trashed
    ]
    filtered = filter_and_dedupe_claims(all_raw, start_date=start_date, end_date=end_date)
    filtered = assign_trip_directions(filtered)

    if claim_ids:
        wanted = set(claim_ids)
        filtered = [r for r in filtered if (r.get("file_hash") or "") in wanted]
    else:
        if category and category != "all":
            filtered = [r for r in filtered if str(r.get("category", "")).lower() == category.lower()]
        if provider and provider != "all":
            filtered = [r for r in filtered if str(r.get("provider", "")).lower() == provider.lower()]
        if pickup_query or drop_query:
            filtered = filter_claims_by_route(
                filtered,
                from_terms=[pickup_query] if pickup_query else None,
                to_terms=[drop_query] if drop_query else None,
            )
        if schedule_mode and schedule_mode != "all":
            filtered = filter_claims_by_schedule_type(filtered, mode=schedule_mode)
        if direction and direction != "all":
            filtered = [
                r for r in filtered if str(r.get("trip_direction", "")).lower() == direction.lower()
            ]
        if search.strip():
            needle = search.strip().lower()
            filtered = [
                r
                for r in filtered
                if needle in str(r.get("provider", "")).lower()
                or needle in str(r.get("invoice_id", "")).lower()
                or needle in str(r.get("pickup") or r.get("details_a") or "").lower()
                or needle in str(r.get("drop") or r.get("details_b") or "").lower()
                or needle in str(r.get("source_file", "")).lower()
            ]

    return build_claim_zip_bytes(
        claims=filtered,
        start_dt=start_date,
        end_dt=end_date,
        output_dir=workspace["claims_dir"],
        data_dir=workspace["data_dir"],
    )
