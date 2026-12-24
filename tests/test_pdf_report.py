"""Unit tests for the branded ClaimPulse Spend Analysis PDF generator."""

from __future__ import annotations

import io
import unittest
from datetime import date

from pypdf import PdfReader

from src.pdf_report import BRAND_ICON_PATH, build_spend_analysis_pdf


class TestPdfReport(unittest.TestCase):
    def test_generates_branded_pdf_with_analytics(self) -> None:
        analytics = {
            "claims": [
                {
                    "id": "h1",
                    "claim_date": "2026-12-10",
                    "category": "commute",
                    "provider": "Uber",
                    "invoice_id": "UBR-101",
                    "amount_inr": 640.0,
                    "cgst_inr": 15.24,
                    "sgst_inr": 15.24,
                    "igst_inr": 0.0,
                    "pickup": "Salt Lake Sec V",
                    "drop": "NSCBI Airport",
                },
                {
                    "id": "h2",
                    "claim_date": "2026-12-12",
                    "category": "broadband",
                    "provider": "JioFiber",
                    "invoice_id": "JF-999",
                    "amount_inr": 1179.0,
                    "cgst_inr": 89.92,
                    "sgst_inr": 89.93,
                    "igst_inr": 0.0,
                    "pickup": "",
                    "drop": "",
                },
            ],
            "summary": {
                "total_spend": 1819.0,
                "commute_spend": 640.0,
                "broadband_spend": 1179.0,
                "gst_total": 210.33,
                "avg_claim": 909.5,
                "claim_count": 2,
                "prev_total_spend": 2000.0,
                "delta_pct": -9.1,
            },
            "charts": {
                "by_provider": [
                    {"provider": "JioFiber", "amount": 1179.0, "count": 1},
                    {"provider": "Uber", "amount": 640.0, "count": 1},
                ],
                "by_weekday": [
                    {"day": "Mon", "amount": 0.0, "count": 0},
                    {"day": "Tue", "amount": 0.0, "count": 0},
                    {"day": "Wed", "amount": 0.0, "count": 0},
                    {"day": "Thu", "amount": 640.0, "count": 1},
                    {"day": "Fri", "amount": 0.0, "count": 0},
                    {"day": "Sat", "amount": 1179.0, "count": 1},
                    {"day": "Sun", "amount": 0.0, "count": 0},
                ],
                "by_route": [
                    {
                        "pickup": "Salt Lake Sec V",
                        "drop": "NSCBI Airport",
                        "count": 1,
                        "amount": 640.0,
                        "avg": 640.0,
                    }
                ],
            },
        }

        pdf_bytes = build_spend_analysis_pdf(
            analytics=analytics,
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
            user_email="tamal@example.com",
            user_name="Tamal",
        )
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        reader = PdfReader(io.BytesIO(pdf_bytes))
        self.assertGreaterEqual(len(reader.pages), 1)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertTrue(BRAND_ICON_PATH.exists())
        self.assertGreaterEqual(len(reader.pages[0].images), 1)
        self.assertIn("ClaimPulse", text)
        self.assertIn("Spend Analysis Statement", text)
        self.assertIn("01 Dec 2026 - 31 Dec 2026", text)
        self.assertIn("Uber", text)
        self.assertIn("JioFiber", text)
        self.assertIn("Salt Lake Sec V", text)
        self.assertIn("9.1% vs prev period", text)

    def test_handles_empty_claims_and_escapes_xml_chars(self) -> None:
        pdf_bytes = build_spend_analysis_pdf(
            analytics={
                "claims": [
                    {
                        "id": "x1",
                        "claim_date": "2026-12-10",
                        "category": "commute",
                        "provider": "Uber <script>&\"test\"",
                        "invoice_id": "A<b>&C",
                        "amount_inr": 100.0,
                        "cgst_inr": 0.0,
                        "sgst_inr": 0.0,
                        "igst_inr": 0.0,
                        "pickup": "A & B",
                        "drop": "C < D",
                    }
                ],
                "summary": {
                    "total_spend": 100.0,
                    "commute_spend": 100.0,
                    "broadband_spend": 0.0,
                    "gst_total": 0.0,
                    "claim_count": 1,
                },
                "charts": {"by_provider": [], "by_weekday": [], "by_route": []},
            },
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
            user_name="User <Test> & Co",
        )
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
