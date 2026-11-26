import os
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile
import unittest
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.ledger import ClaimLedger, file_sha256, tighten_permissions


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_claims.db"
        self.ledger = ClaimLedger(self.db_path)

    def tearDown(self):
        self.ledger.close()
        self.temp_dir.cleanup()

    def test_schema_initialization(self):
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(claims)")
        columns = {row[1] for row in cursor.fetchall()}
        conn.close()

        expected = {
            "id", "file_hash", "invoice_id", "category", "provider",
            "claim_date", "amount_inr", "gstin", "taxable_amount_inr",
            "cgst_inr", "sgst_inr", "igst_inr", "claim_batch",
            "source_file", "created_at"
        }
        self.assertTrue(expected.issubset(columns))

    def test_record_and_check_duplicate(self):
        file_hash = "abc123sha256hash"
        invoice_id = "INV-TEST-001"

        self.assertFalse(self.ledger.is_already_recorded(file_hash, invoice_id))

        self.ledger.record_claim(
            file_hash=file_hash,
            invoice_id=invoice_id,
            category="commute",
            provider="Uber",
            claim_date="2026-11-14",
            amount_inr=Decimal("245.50"),
            gstin="19AAKCU3380B1Z6",
            taxable_amount_inr=Decimal("208.05"),
            cgst_inr=Decimal("18.72"),
            sgst_inr=Decimal("18.72"),
            igst_inr=Decimal("0.00"),
            claim_batch="2026-11-01_to_2026-11-30",
            source_file="uber_test.pdf",
        )

        # Duplicate by file_hash
        self.assertTrue(self.ledger.is_already_recorded(file_hash, None))
        # Duplicate by invoice_id
        self.assertTrue(self.ledger.is_already_recorded("another_hash", invoice_id))
        # New claim not duplicate
        self.assertFalse(self.ledger.is_already_recorded("new_hash", "INV-NEW"))

    def test_file_sha256(self):
        sample_file = Path(self.temp_dir.name) / "sample.bin"
        sample_file.write_bytes(b"test data 12345")
        digest = file_sha256(sample_file)
        self.assertEqual(len(digest), 64)

    def test_tighten_permissions(self):
        sample_file = Path(self.temp_dir.name) / "perm_test.txt"
        sample_file.write_text("secure data")
        tighten_permissions(sample_file, is_dir=False)
        # Verify permissions on POSIX
        if os.name == "posix":
            mode = oct(sample_file.stat().st_mode & 0o777)
            self.assertEqual(mode, "0o600")


if __name__ == "__main__":
    unittest.main()
