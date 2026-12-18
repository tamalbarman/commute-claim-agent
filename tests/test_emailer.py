import os
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.emailer import (
    build_summary_email_html,
    is_schedule_due,
    sanitize_header_value,
    send_claim_summary_email,
    validate_email_address,
)
from src.ledger import (
    delete_scheduled_report,
    list_scheduled_reports,
    mark_schedule_sent,
    save_scheduled_report,
)
from src.reporter import filter_claims_by_route


def _sample_claims() -> list[dict]:
    return [
        {
            "date": "2026-12-10",
            "ride_time": "09:15 AM → 09:48 AM",
            "category": "commute",
            "provider": "Uber",
            "details_a": "Ruby Hospital, Kasba",
            "details_b": "New Town, Action Area I",
            "invoice_id": "UBR-1001",
            "gstin": "-",
            "amount_decimal": Decimal("250.00"),
            "cgst_decimal": Decimal("0.00"),
            "sgst_decimal": Decimal("0.00"),
            "igst_decimal": Decimal("0.00"),
            "source_file": "uber_go.pdf",
        },
        {
            "date": "2026-12-10",
            "ride_time": "06:30 PM → 07:05 PM",
            "category": "commute",
            "provider": "Uber",
            "details_a": "New Town, Action Area I",
            "details_b": "Ruby Hospital, Kasba",
            "invoice_id": "UBR-1002",
            "gstin": "-",
            "amount_decimal": Decimal("270.00"),
            "cgst_decimal": Decimal("0.00"),
            "sgst_decimal": Decimal("0.00"),
            "igst_decimal": Decimal("0.00"),
            "source_file": "uber_back.pdf",
        },
        {
            "date": "2026-12-11",
            "ride_time": "10:00 AM",
            "category": "commute",
            "provider": "<script>alert(1)</script>",
            "details_a": "Howrah Station",
            "details_b": "Airport",
            "invoice_id": "OLA-999",
            "gstin": "-",
            "amount_decimal": Decimal("400.00"),
            "cgst_decimal": Decimal("0.00"),
            "sgst_decimal": Decimal("0.00"),
            "igst_decimal": Decimal("0.00"),
            "source_file": "ola.pdf",
        },
    ]


class TestEmailerAndSchedules(unittest.TestCase):
    def test_validate_email_and_header_sanitization(self):
        self.assertEqual(validate_email_address(" user@example.com "), "user@example.com")
        with self.assertRaises(ValueError):
            validate_email_address("bad\r\nBcc:evil@example.com")
        with self.assertRaises(ValueError):
            validate_email_address("not-an-email")
        self.assertEqual(sanitize_header_value("Hello\r\nBcc: x"), "Hello Bcc: x")

    def test_filter_claims_by_route_one_way_and_round_trip(self):
        claims = _sample_claims()
        one_way = filter_claims_by_route(claims, from_terms=["Ruby"], to_terms=["New Town"], include_round_trip=False)
        self.assertEqual(len(one_way), 1)
        self.assertEqual(one_way[0]["invoice_id"], "UBR-1001")

        round_trip = filter_claims_by_route(claims, from_terms=["Ruby"], to_terms=["New Town"], include_round_trip=True)
        self.assertEqual(len(round_trip), 2)
        self.assertEqual([c["invoice_id"] for c in round_trip], ["UBR-1001", "UBR-1002"])

    def test_build_summary_email_html_escapes_xss(self):
        claims = _sample_claims()
        html_body, plain_body = build_summary_email_html(
            claims, date(2026, 12, 1), date(2026, 12, 18), route_label="Ruby <script>"
        )
        self.assertNotIn("<script>alert(1)</script>", html_body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_body)
        self.assertIn("09:15 AM → 09:48 AM", html_body)
        self.assertIn("INR 920.00", plain_body)

    def test_scheduled_reports_crud_and_due_logic(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "claims.db"
            sid = save_scheduled_report(
                recipient_email="tamal@example.com",
                from_filter="Ruby",
                to_filter="New Town",
                include_round_trip=True,
                frequency="Daily",
                send_time_ist="09:00",
                db_path=db_path,
            )
            rows = list_scheduled_reports(db_path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], sid)
            self.assertEqual(rows[0]["include_round_trip"], 1)

            now_due = datetime(2026, 12, 18, 9, 5, tzinfo=ZoneInfo("Asia/Kolkata"))
            self.assertTrue(is_schedule_due(rows[0], now_ist=now_due))

            mark_schedule_sent(sid, "2026-12-18", db_path=db_path)
            rows_after = list_scheduled_reports(db_path)
            self.assertFalse(is_schedule_due(rows_after[0], now_ist=now_due))

            delete_scheduled_report(sid, db_path=db_path)
            self.assertEqual(list_scheduled_reports(db_path), [])

    @patch.dict(
        os.environ,
        {
            "SMTP_HOST": "smtp.gmail.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "sender@example.com",
            "SMTP_APP_PASSWORD": "app-password",
        },
    )
    @patch("src.emailer.smtplib.SMTP")
    def test_send_claim_summary_email_uses_starttls(self, mock_smtp_cls):
        mock_server = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_server

        send_claim_summary_email(
            recipient_email="receiver@example.com",
            claims=_sample_claims()[:2],
            start_dt=date(2026, 12, 1),
            end_dt=date(2026, 12, 18),
            zip_bytes=b"PK\x03\x04dummyzip",
            route_label="Ruby <-> New Town",
        )
        mock_server.starttls.assert_called_once()
        mock_server.login.assert_called_once_with("sender@example.com", "app-password")
        mock_server.sendmail.assert_called_once()


if __name__ == "__main__":
    unittest.main()
