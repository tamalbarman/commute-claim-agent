import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
import tempfile
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reporter import (
    assign_trip_directions,
    clean_category,
    clean_gstin,
    clean_invoice_id,
    clean_provider,
    filter_and_dedupe_claims,
    filter_claims_by_schedule_type,
    mask_identifier,
    parse_claim_date,
    parse_fare_inr,
    write_claim_reports,
)


class TestReporter(unittest.TestCase):
    def test_clean_provider(self):
        cases = {
            "uber moto": "Uber",
            "UBER INDIA": "Uber",
            "yatri sathi ondc": "Yatri Sathi",
            "yatrisathi": "Yatri Sathi",
            "wbtidcl portal": "Yatri Sathi",
            "indrive bid": "inDrive",
            "indriver ride": "inDrive",
            "snap-e cabs electric": "Snap-E Cabs",
            "ecoride fleet": "Snap-E Cabs",
            "infu rides kolkata": "Infu Rides",
            "traker shuttle": "Traker",
            "trekker garia": "Traker",
            "blusmart ev": "BluSmart",
            "meru airport": "Meru Cabs",
            "megacabs ccu": "Mega Cabs",
            "quick ride": "Quick Ride",
            "savaari outstation": "Savaari",
            "jiofiber": "JioFiber",
            "reliance jio": "JioFiber",
            "airtel xstream": "Airtel",
            "contact": "Contact",
            "transaction": "Transaction",
            "exact": "Exact",
            "chocolate": "Chocolate",
            "other": "Other",
            "unknown": "Other",
            "act broadband": "Act Broadband",
            "bsnl fiber": "Bsnl Fiber",
            "hathway cable": "Hathway Cable",
            "": "Other",
            None: "Other",
        }
        for raw, expected in cases.items():
            self.assertEqual(clean_provider(raw), expected)

    def test_clean_category(self):
        self.assertEqual(clean_category("broadband", "JioFiber"), "broadband")
        self.assertEqual(clean_category("wifi", "Airtel"), "broadband")
        self.assertEqual(clean_category("commute", "Uber"), "commute")
        self.assertEqual(clean_category(None, "JioFiber"), "broadband")
        self.assertEqual(clean_category(None, "Uber"), "commute")
        self.assertEqual(clean_category(None, "ACT"), "commute")
        self.assertEqual(clean_category(None, "BSNL"), "commute")
        self.assertEqual(clean_category(None, "Hathway"), "commute")

    def test_clean_gstin(self):
        self.assertEqual(clean_gstin("19AAKCU3380B1Z6"), "19AAKCU3380B1Z6")
        self.assertEqual(clean_gstin("GSTIN: 19AAKCU3380B1Z6 (Verified)"), "19AAKCU3380B1Z6")
        self.assertEqual(clean_gstin("invalid_gst"), "-")
        self.assertEqual(clean_gstin(None), "-")

    def test_clean_invoice_id(self):
        self.assertEqual(clean_invoice_id("INV-12345"), "INV-12345")
        self.assertEqual(clean_invoice_id("None"), "-")
        self.assertEqual(clean_invoice_id("14/11/2026 10:30 AM"), "-")
        self.assertEqual(clean_invoice_id(None), "-")

    def test_mask_identifier(self):
        self.assertEqual(mask_identifier("03340192834"), "03*******34")
        self.assertEqual(mask_identifier("123"), "123")
        self.assertEqual(mask_identifier("-"), "-")

    def test_parse_claim_date(self):
        self.assertEqual(parse_claim_date("2026-11-14"), date(2026, 11, 14))
        self.assertEqual(parse_claim_date("14-Nov-2026"), date(2026, 11, 14))
        self.assertEqual(parse_claim_date("14/11/2026"), date(2026, 11, 14))
        self.assertIsNone(parse_claim_date("invalid"))

    def test_parse_fare_inr(self):
        self.assertEqual(parse_fare_inr("₹245.50"), Decimal("245.50"))
        self.assertEqual(parse_fare_inr("Rs. 1,178.82"), Decimal("1178.82"))
        self.assertEqual(parse_fare_inr(0), Decimal("0.00"))
        self.assertEqual(parse_fare_inr(None), Decimal("0.00"))

    def test_filter_and_dedupe_claims(self):
        raw_items = [
            {
                "claim_date": "2026-11-14",
                "amount_inr": 250.0,
                "provider": "Uber",
                "category": "commute",
                "file_hash": "hash_1",
                "source_file": "uber1.pdf",
            },
            # Exact duplicate by file_hash
            {
                "claim_date": "2026-11-14",
                "amount_inr": 250.0,
                "provider": "Uber",
                "category": "commute",
                "file_hash": "hash_1",
                "source_file": "uber1_copy.pdf",
            },
            # Out of date range
            {
                "claim_date": "2026-10-14",
                "amount_inr": 300.0,
                "provider": "Ola",
                "category": "commute",
                "file_hash": "hash_2",
                "source_file": "ola_old.pdf",
            },
            # Zero amount
            {
                "claim_date": "2026-11-15",
                "amount_inr": 0.0,
                "provider": "Rapido",
                "category": "commute",
                "file_hash": "hash_3",
                "source_file": "rapido_zero.pdf",
            },
        ]
        start = date(2026, 11, 1)
        end = date(2026, 11, 30)
        filtered = filter_and_dedupe_claims(raw_items, start, end)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["provider"], "Uber")
        self.assertEqual(filtered[0]["amount_decimal"], Decimal("250.00"))

    def test_write_claim_reports(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir)
            claims = [
                {
                    "date": "2026-11-14",
                    "category": "commute",
                    "provider": "Uber",
                    "invoice_id": "INV-001",
                    "gstin": "19AAKCU3380B1Z6",
                    "amount_decimal": Decimal("245.50"),
                    "taxable_decimal": Decimal("208.05"),
                    "cgst_decimal": Decimal("18.72"),
                    "sgst_decimal": Decimal("18.72"),
                    "igst_decimal": Decimal("0.00"),
                    "account_id": "-",
                    "pickup": "Salt Lake",
                    "drop": "Dalhousie",
                    "source_file": "uber.pdf",
                }
            ]
            csv_path, xlsx_path = write_claim_reports(claims, date(2026, 11, 1), date(2026, 11, 30), out_path)
            self.assertTrue(csv_path.exists())
            self.assertTrue(xlsx_path.exists())
            self.assertGreater(csv_path.stat().st_size, 0)
            self.assertGreater(xlsx_path.stat().st_size, 0)

    def test_assign_trip_directions(self):
        claims = [
            {"date": "2026-12-10", "category": "commute", "ride_time": "07:00 PM → 07:40 PM"},
            {"date": "2026-12-10", "category": "commute", "ride_time": "10:00 AM → 10:35 AM"},
            {"date": "2026-12-11", "category": "broadband", "ride_time": "-"},
            {"date": "2026-12-12", "category": "commute", "ride_time": "07:30 PM"},
            {"date": "2026-12-13", "category": "commute", "ride_time": "09:30 AM"},
        ]
        res = assign_trip_directions(claims)
        self.assertEqual(res[0]["trip_direction"], "Down")
        self.assertEqual(res[1]["trip_direction"], "Up")
        self.assertEqual(res[2]["trip_direction"], "-")
        self.assertEqual(res[3]["trip_direction"], "Down")
        self.assertEqual(res[4]["trip_direction"], "Up")

    def test_filter_claims_by_schedule_type(self):
        claims = [
            {"date": "2026-12-18", "category": "commute", "ride_time": "10:00 AM"},  # Friday
            {"date": "2026-12-19", "category": "commute", "ride_time": "09:30 PM"},  # Saturday late night
            {"date": "2026-12-20", "category": "commute", "ride_time": "11:00 AM"},  # Sunday
            {"date": "2026-12-19", "category": "broadband", "ride_time": "-"},       # Saturday broadband (kept)
            {"date": "2026-12-17", "category": "commute", "ride_time": "11:15 PM"},  # Thursday late night
        ]
        office_only = filter_claims_by_schedule_type(claims, "Office Days (Mon–Fri)")
        self.assertEqual([c["date"] for c in office_only], ["2026-12-18", "2026-12-19", "2026-12-17"])
        self.assertEqual([c["category"] for c in office_only], ["commute", "broadband", "commute"])

        # Slug values sent by the React frontend must behave identically
        office_slug = filter_claims_by_schedule_type(claims, "office_days")
        self.assertEqual(len(office_slug), 3)

        late_only = filter_claims_by_schedule_type(claims, "Late-Night (≥ 8 PM)")
        self.assertEqual([c["date"] for c in late_only], ["2026-12-19", "2026-12-17"])
        late_slug = filter_claims_by_schedule_type(claims, "late_night")
        self.assertEqual([c["date"] for c in late_slug], ["2026-12-19", "2026-12-17"])

        all_days = filter_claims_by_schedule_type(claims, "all")
        self.assertEqual(len(all_days), 5)


if __name__ == "__main__":
    unittest.main()
