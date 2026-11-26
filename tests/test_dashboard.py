import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from streamlit.testing.v1 import AppTest
from src.ledger import load_historical_claims_from_db, save_items_to_ledger


class TestDashboard(unittest.TestCase):
    def test_dashboard_renders_without_exception(self):
        dashboard_path = PROJECT_ROOT / "src" / "dashboard.py"
        app = AppTest.from_file(str(dashboard_path))
        app.run(timeout=15)
        # Verify app ran cleanly with zero exceptions
        self.assertFalse(app.exception, f"Dashboard threw unexpected exception: {app.exception}")
        # Verify title is displayed
        self.assertTrue(len(app.title) > 0)
        self.assertIn("Reimbursement Claim Assistant", app.title[0].value)

    def test_historical_claims_and_ledger_saving(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_db = Path(tmp_dir) / "test_claims.db"
            # When DB does not exist
            self.assertEqual(load_historical_claims_from_db(temp_db), [])

            test_items = [
                {
                    "date": "2026-11-20",
                    "category": "commute",
                    "provider": "Rapido",
                    "invoice_id": "RD12345",
                    "amount_inr": 204.0,
                    "gstin": None,
                    "source_file": "receipt_1.pdf",
                },
                {
                    "date": "2026-11-21",
                    "category": "broadband",
                    "provider": "JioFiber",
                    "invoice_id": "JF9999",
                    "amount_inr": 399.0,
                    "gstin": "19AABCI6363G1ZG",
                    "source_file": "bill_1.pdf",
                },
            ]

            saved_count = save_items_to_ledger(test_items, "batch_test", db_path=temp_db)
            self.assertEqual(saved_count, 2)

            # Now load back
            loaded = load_historical_claims_from_db(temp_db)
            self.assertEqual(len(loaded), 2)
            self.assertEqual(loaded[0]["provider"], "JioFiber")  # DESC order
            self.assertEqual(loaded[1]["provider"], "Rapido")
            self.assertEqual(loaded[1]["amount_inr"], 204.0)

            # Verify duplicate prevention
            saved_again = save_items_to_ledger(test_items, "batch_test_2", db_path=temp_db)
            self.assertEqual(saved_again, 0)


if __name__ == "__main__":
    unittest.main()
