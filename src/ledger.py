from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

from src.logger import get_module_logger

logger = get_module_logger("ledger")


def tighten_permissions(path: Path, is_dir: bool = False) -> None:
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError:
        pass


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8192), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ClaimLedger:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        tighten_permissions(self.db_path.parent, is_dir=True)
        self.conn = sqlite3.connect(str(self.db_path))
        tighten_permissions(self.db_path, is_dir=False)
        self._init_table()

    def _init_table(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS claims (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                file_hash TEXT NOT NULL,\n                invoice_id TEXT,\n                category TEXT NOT NULL,\n                provider TEXT NOT NULL,\n                claim_date TEXT NOT NULL,\n                amount_inr TEXT NOT NULL,\n                gstin TEXT,\n                taxable_amount_inr TEXT,\n                cgst_inr TEXT,\n                sgst_inr TEXT,\n                igst_inr TEXT,\n                claim_batch TEXT NOT NULL,\n                source_file TEXT NOT NULL,\n                created_at TEXT NOT NULL\n            )
            """
        )
        existing_cols = {row[1] for row in self.conn.execute("PRAGMA table_info(claims)").fetchall()}
        for col_name in ("taxable_amount_inr", "cgst_inr", "sgst_inr", "igst_inr"):
            if col_name not in existing_cols:
                self.conn.execute(f"ALTER TABLE claims ADD COLUMN {col_name} TEXT")
                logger.info("Migrated claims table: added column %s", col_name)
        self.conn.commit()
        logger.info("Ledger ready at %s", self.db_path)

    def is_already_recorded(self, file_hash: str, invoice_id: str | None) -> bool:
        cur = self.conn.cursor()
        cur.execute("SELECT 1 FROM claims WHERE file_hash = ? LIMIT 1", (file_hash,))
        if cur.fetchone():
            logger.info("Matched existing file_hash=%s...", file_hash[:12])
            return True
        clean_inv = (invoice_id or "").strip().lower()
        if clean_inv and clean_inv != "-":
            cur.execute("SELECT 1 FROM claims WHERE LOWER(COALESCE(invoice_id, '')) = ? LIMIT 1", (clean_inv,))
            if cur.fetchone():
                logger.info("Matched existing invoice_id=%s", invoice_id)
                return True
        return False

    def record_claim(
        self,
        file_hash: str,
        invoice_id: str | None,
        category: str,
        provider: str,
        claim_date: str,
        amount_inr: Decimal,
        gstin: str | None,
        taxable_amount_inr: Decimal | None = None,
        cgst_inr: Decimal | None = None,
        sgst_inr: Decimal | None = None,
        igst_inr: Decimal | None = None,
        claim_batch: str = "",
        source_file: str = "",
    ) -> None:
        fmt = lambda val: f"{val:.2f}" if val is not None else None
        self.conn.execute(
            """
            INSERT INTO claims (
                file_hash, invoice_id, category, provider, claim_date,
                amount_inr, gstin, taxable_amount_inr, cgst_inr, sgst_inr, igst_inr,
                claim_batch, source_file, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_hash,
                invoice_id,
                category,
                provider,
                claim_date,
                f"{amount_inr:.2f}",
                gstin,
                fmt(taxable_amount_inr),
                fmt(cgst_inr),
                fmt(sgst_inr),
                fmt(igst_inr),
                claim_batch,
                source_file,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        self.conn.commit()
        logger.info(
            "Recorded claim batch=%s file=%s invoice=%s amount=%s",
            claim_batch,
            source_file,
            invoice_id,
            f"{amount_inr:.2f}",
        )

    def close(self) -> None:
        self.conn.close()
        logger.info("Closed ledger connection")


def load_historical_claims_from_db(db_path: Path | None = None) -> list[dict]:
    """Reads all historical claims recorded in SQLite ledger."""
    target_db = db_path or (PROJECT_ROOT / "data" / "claims.db")
    if not target_db.exists():
        return []
    try:
        conn = sqlite3.connect(str(target_db))
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        rows = cur.execute(
            """
            SELECT claim_date as date, category, provider, invoice_id,
                   amount_inr, gstin, taxable_amount_inr, cgst_inr, sgst_inr, igst_inr,
                   source_file, file_hash
            FROM claims
            ORDER BY claim_date DESC
            """
        ).fetchall()
        items = []
        for r in rows:
            try:
                amt = float(r["amount_inr"])
            except Exception:
                amt = 0.0
            items.append(
                {
                    "claim_date": r["date"],
                    "date": r["date"],
                    "category": r["category"],
                    "provider": r["provider"],
                    "invoice_id": r["invoice_id"] or "-",
                    "amount_inr": amt,
                    "amount_decimal": Decimal(str(amt)),
                    "gstin": r["gstin"] or "-",
                    "taxable_decimal": Decimal(str(r["taxable_amount_inr"] or amt)),
                    "cgst_decimal": Decimal(str(r["cgst_inr"] or 0.0)),
                    "sgst_decimal": Decimal(str(r["sgst_inr"] or 0.0)),
                    "igst_decimal": Decimal(str(r["igst_inr"] or 0.0)),
                    "source_file": r["source_file"] or "recorded_db",
                    "file_hash": r["file_hash"] or "",
                }
            )
        conn.close()
        return items
    except Exception:
        return []


def save_items_to_ledger(items: list[dict], batch_name: str, db_path: Path | None = None) -> int:
    """Commits verified items to SQLite database for persistent expense tracking."""
    target_db = db_path or (PROJECT_ROOT / "data" / "claims.db")
    ledger = ClaimLedger(target_db)
    saved_count = 0
    try:
        for item in items:
            amt = Decimal(str(item.get("amount_inr", 0.0)))
            if amt <= Decimal("0.00"):
                continue
            f_hash = item.get("file_hash") or hashlib.sha256(item.get("source_file", "").encode("utf-8")).hexdigest()
            inv = item.get("invoice_id")
            if not ledger.is_already_recorded(f_hash, inv):
                ledger.record_claim(
                    file_hash=f_hash,
                    invoice_id=inv,
                    category=item.get("category", "commute"),
                    provider=item.get("provider", "Unknown"),
                    claim_date=item.get("date") or item.get("claim_date") or date.today().isoformat(),
                    amount_inr=amt,
                    gstin=item.get("gstin"),
                    taxable_amount_inr=Decimal(str(item.get("taxable_amount_inr") or amt)),
                    cgst_inr=Decimal(str(item.get("cgst_inr") or 0.0)),
                    sgst_inr=Decimal(str(item.get("sgst_inr") or 0.0)),
                    igst_inr=Decimal(str(item.get("igst_inr") or 0.0)),
                    claim_batch=batch_name,
                    source_file=item.get("source_file", "receipt.pdf"),
                )
                saved_count += 1
    finally:
        ledger.close()
    return saved_count

