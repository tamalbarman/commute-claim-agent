"""Unit & integration tests for src/service.py business logic."""

from __future__ import annotations

import io
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import src.service as service_mod
from decimal import Decimal
from src.ledger import save_items_to_ledger


def _insert_claim(
    db_path: Path,
    *,
    file_hash: str,
    claim_date: str,
    category: str = "commute",
    provider: str = "Uber",
    invoice_id: str | None = None,
    amount_inr: float = 300.0,
    pickup: str = "Home",
    drop: str = "Office",
    ride_time: str = "09:00 AM",
    source_file: str = "trip.pdf",
) -> None:
    eff_invoice = invoice_id if invoice_id is not None else f"INV-{file_hash}"
    save_items_to_ledger(
        [
            {
                "claim_date": claim_date,
                "date": claim_date,
                "category": category,
                "provider": provider,
                "invoice_id": eff_invoice,
                "amount_inr": amount_inr,
                "amount_decimal": Decimal(str(amount_inr)),
                "taxable_amount_inr": round(amount_inr / 1.05, 2),
                "cgst_inr": round((amount_inr - amount_inr / 1.05) / 2, 2),
                "sgst_inr": round((amount_inr - amount_inr / 1.05) / 2, 2),
                "igst_inr": 0.0,
                "gstin": "19AABCU9603R1ZM",
                "source_file": source_file,
                "file_hash": file_hash,
                "pickup": pickup,
                "drop": drop,
                "ride_time": ride_time,
            }
        ],
        batch_name="unit_batch",
        db_path=db_path,
    )


class TestServiceLayer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self._orig_users_root = service_mod.USERS_ROOT
        self._orig_data_root = service_mod.DATA_ROOT
        self._orig_project_root = service_mod.PROJECT_ROOT
        self._orig_public_mode = os.environ.get("PUBLIC_MODE")

        service_mod.USERS_ROOT = self.tmp_path / "users"
        service_mod.DATA_ROOT = self.tmp_path / "data"
        service_mod.PROJECT_ROOT = self.tmp_path
        os.environ["PUBLIC_MODE"] = "false"

    def tearDown(self) -> None:
        service_mod.USERS_ROOT = self._orig_users_root
        service_mod.DATA_ROOT = self._orig_data_root
        service_mod.PROJECT_ROOT = self._orig_project_root
        if self._orig_public_mode is None:
            os.environ.pop("PUBLIC_MODE", None)
        else:
            os.environ["PUBLIC_MODE"] = self._orig_public_mode
        self.tmp.cleanup()

    def test_workspace_isolation_per_user_and_permissions(self) -> None:
        ws1 = service_mod.get_workspace_paths("Alice@Example.com")
        ws2 = service_mod.get_workspace_paths("bob@example.com")
        ws1_dup = service_mod.get_workspace_paths("alice@example.com")

        self.assertNotEqual(ws1["base"], ws2["base"])
        self.assertEqual(ws1["base"], ws1_dup["base"])
        self.assertTrue(ws1["db_path"].exists())
        self.assertTrue(ws2["db_path"].exists())
        # POSIX 0700 directory hardening
        self.assertEqual(ws1["data_dir"].stat().st_mode & 0o777, 0o700)
        self.assertEqual(ws1["claims_dir"].stat().st_mode & 0o777, 0o700)

    def test_default_engine_mode_selection(self) -> None:
        with patch.object(service_mod, "check_cloud_llm_status", return_value={"configured": True}), \
             patch.object(service_mod, "check_ollama_status", return_value={"available": True}):
            with patch.dict(os.environ, {"DISABLE_LLM": "true"}):
                self.assertEqual(service_mod.default_engine_mode(), "rule")
            with patch.dict(os.environ, {"DISABLE_LLM": "false"}):
                self.assertEqual(service_mod.default_engine_mode(), "hybrid")

        with patch.object(service_mod, "check_cloud_llm_status", return_value={"configured": False}), \
             patch.object(service_mod, "check_ollama_status", return_value={"available": True}), \
             patch.dict(os.environ, {"DISABLE_LLM": "false"}):
            os.environ["PUBLIC_MODE"] = "false"
            self.assertEqual(service_mod.default_engine_mode(), "ollama")
            os.environ["PUBLIC_MODE"] = "true"
            self.assertEqual(service_mod.default_engine_mode(), "rule")

    def test_extract_from_txt_stream_and_empty_text(self) -> None:
        sample = b"Uber Trip Receipt\nDate: 10 Dec 2026\nTotal Fare: Rs. 245.50\n"
        doc = service_mod.extract_from_pdf_stream(io.BytesIO(sample), "trip.txt", engine_mode="rule")
        self.assertEqual(doc.provider, "Uber")
        self.assertAlmostEqual(float(doc.amount_inr or 0.0), 245.50, places=2)

        empty = service_mod.extract_from_pdf_stream(io.BytesIO(b"   "), "blank.txt", engine_mode="rule")
        self.assertEqual(empty.provider, "Unknown")
        self.assertEqual(float(empty.amount_inr or 0.0), 0.0)

    def test_query_claims_and_analytics_series(self) -> None:
        ws = service_mod.get_workspace_paths("analytics@example.com")
        _insert_claim(ws["db_path"], file_hash="a1", claim_date="2026-11-05", category="commute", provider="Uber", amount_inr=300.0)
        _insert_claim(ws["db_path"], file_hash="a2", claim_date="2026-12-05", category="commute", provider="Uber", amount_inr=500.0)
        _insert_claim(ws["db_path"], file_hash="a3", claim_date="2026-12-10", category="broadband", provider="JioFiber", amount_inr=1000.0)

        res = service_mod.query_claims_and_analytics(
            user_email="analytics@example.com",
            start_date=date(2026, 11, 1),
            end_date=date(2026, 12, 31),
        )
        summary = res["summary"]
        self.assertEqual(summary["claim_count"], 3)
        self.assertAlmostEqual(summary["total_spend"], 1800.0, places=2)
        self.assertAlmostEqual(summary["commute_spend"], 800.0, places=2)
        self.assertAlmostEqual(summary["broadband_spend"], 1000.0, places=2)
        self.assertAlmostEqual(summary["avg_claim"], 600.0, places=2)

        months = [m["month"] for m in res["charts"]["monthly"]]
        self.assertEqual(months, ["2026-11", "2026-12"])
        self.assertEqual(res["charts"]["by_provider"][0]["provider"], "JioFiber")
        self.assertEqual(res["filters"]["providers"], ["JioFiber", "Uber"])
        # Spend analysis extensions (Apple Card / GPay / CRED style)
        self.assertIn("prev_total_spend", summary)
        self.assertIn("delta_pct", summary)
        self.assertEqual(len(res["charts"]["by_weekday"]), 7)
        self.assertEqual([d["day"] for d in res["charts"]["by_weekday"]], ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
        self.assertGreaterEqual(len(res["charts"]["by_route"]), 1)
        self.assertEqual(res["charts"]["by_route"][0]["pickup"], "Home")
        self.assertEqual(res["charts"]["by_route"][0]["drop"], "Office")
        self.assertEqual(res["charts"]["by_route"][0]["count"], 2)  # broadband bill excluded from routes

    def test_recycle_bin_auto_purge_expired_items(self) -> None:
        ws = service_mod.get_workspace_paths("trash@example.com")
        _insert_claim(ws["db_path"], file_hash="old-1", claim_date="2026-10-01", amount_inr=150.0)
        _insert_claim(ws["db_path"], file_hash="fresh-1", claim_date="2026-12-01", amount_inr=250.0)

        service_mod.delete_claims_for_user("trash@example.com", ["old-1", "fresh-1"])

        # Backdate old-1 past 30-day retention window
        expired_iso = (datetime.now() - timedelta(days=35)).isoformat()
        conn = sqlite3.connect(str(ws["db_path"]))
        try:
            conn.execute("UPDATE claims SET deleted_at = ? WHERE file_hash = ?", (expired_iso, "old-1"))
            conn.commit()
        finally:
            conn.close()

        items = service_mod.list_recycle_bin_claims("trash@example.com")
        self.assertEqual([i["id"] for i in items], ["fresh-1"])

        # Purge all remaining trash
        purged = service_mod.purge_claims_for_user("trash@example.com", claim_ids=None)
        self.assertEqual(purged, 1)
        self.assertEqual(service_mod.list_recycle_bin_claims("trash@example.com"), [])

    def test_export_claim_package_excludes_trashed_and_filters_ids(self) -> None:
        ws = service_mod.get_workspace_paths("exp@example.com")
        _insert_claim(ws["db_path"], file_hash="k1", claim_date="2026-12-05", provider="Uber", amount_inr=200.0)
        _insert_claim(ws["db_path"], file_hash="k2", claim_date="2026-12-06", provider="Ola", amount_inr=300.0)
        _insert_claim(ws["db_path"], file_hash="k3", claim_date="2026-12-07", provider="Rapido", amount_inr=100.0)
        service_mod.delete_claims_for_user("exp@example.com", ["k3"])

        zip_b, xlsx_b, csv_b, count = service_mod.export_claim_package(
            user_email="exp@example.com",
            claim_ids=["k1", "k3"],
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
        )
        self.assertEqual(count, 0)  # no physical PDFs on disk for synthetic rows
        self.assertTrue(zip_b)
        self.assertTrue(xlsx_b)
        csv_text = csv_b.decode("utf-8")
        self.assertIn("Uber", csv_text)
        self.assertNotIn("Ola", csv_text)
        self.assertNotIn("Rapido", csv_text)

    def test_ingest_uploaded_files_ignores_unsupported_extensions(self) -> None:
        res = service_mod.ingest_uploaded_files(
            user_email="up@example.com",
            files=[
                ("malware.exe", b"MZ..."),
                ("valid_uber.txt", b"Uber Trip\nDate: 12 Dec 2026\nTotal: Rs 199\n"),
            ],
            engine_mode="rule",
        )
        self.assertEqual(res["discovered"], 1)
        self.assertEqual(res["saved"], 1)

    def test_route_filter_and_weekend_export_and_cloud_llm_status(self) -> None:
        ws = service_mod.get_workspace_paths("audit@example.com")
        # 2026-12-18 = Friday, 2026-12-19 = Saturday
        _insert_claim(
            ws["db_path"], file_hash="r1", claim_date="2026-12-18", provider="Uber",
            amount_inr=200.0, pickup="Salt Lake Sector V", drop="Park Street",
        )
        _insert_claim(
            ws["db_path"], file_hash="r2", claim_date="2026-12-19", provider="Ola",
            amount_inr=300.0, pickup="Howrah Station", drop="New Town",
        )

        # 1. Pickup/Drop query must not crash with TypeError
        res = service_mod.query_claims_and_analytics(
            user_email="audit@example.com",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
            pickup_query="Salt Lake",
            drop_query="Park",
        )
        self.assertEqual(len(res["claims"]), 1)
        self.assertEqual(res["claims"][0]["provider"], "Uber")

        # 2. Export with schedule_mode="office_days" must exclude Saturday commute rides
        _zip_b, _xlsx_b, csv_b, _count = service_mod.export_claim_package(
            user_email="audit@example.com",
            claim_ids=None,
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
            schedule_mode="office_days",
        )
        csv_text = csv_b.decode("utf-8")
        self.assertIn("Uber", csv_text)
        self.assertNotIn("Ola", csv_text)

        # 3. check_cloud_llm_status must expose "configured" key matching "online"
        from src.extractor import check_cloud_llm_status
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key", "DISABLE_LLM": "false"}, clear=False):
            status = check_cloud_llm_status()
            self.assertTrue(status["configured"])
            self.assertTrue(status["online"])
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key", "DISABLE_LLM": "true"}, clear=False):
            status = check_cloud_llm_status()
            self.assertFalse(status["configured"])
            self.assertFalse(status["online"])


if __name__ == "__main__":
    unittest.main()
