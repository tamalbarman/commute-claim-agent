from pathlib import Path
import unittest
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.fetcher import COMMUTE_KEYWORDS, sanitize_filename


class TestFetcher(unittest.TestCase):
    def test_sanitize_filename_path_traversal(self):
        # Prevent ../ directory escape attempts
        self.assertEqual(sanitize_filename("../../etc/passwd"), "passwd")
        self.assertEqual(sanitize_filename("..\\..\\windows\\system32"), "system32")
        self.assertEqual(sanitize_filename("../evil/receipt.pdf"), "receipt.pdf")

    def test_sanitize_filename_null_bytes(self):
        # Prevent null byte injection
        self.assertEqual(sanitize_filename("invoice.pdf\0.exe"), "invoice.pdf.exe")

    def test_sanitize_filename_special_characters(self):
        self.assertEqual(
            sanitize_filename("Ride: Uber*Trip? <Invoice>|2026.pdf"),
            "Ride_ Uber_Trip_ _Invoice__2026.pdf",
        )

    def test_commute_keywords_coverage(self):
        required = [
            "uber", "ola", "rapido", "yatri sathi", "indrive", "snap-e",
            "infu", "blusmart", "meru", "traker", "trekker", "savaari", "quick ride"
        ]
        for req in required:
            self.assertIn(req, COMMUTE_KEYWORDS)
        for generic in ("invoice", "receipt", "bill", "statement"):
            self.assertNotIn(generic, COMMUTE_KEYWORDS)

    def test_test_imap_connection_missing_credentials(self):
        from src.fetcher import test_imap_connection
        ok, msg = test_imap_connection("imap.gmail.com", "", "")
        self.assertFalse(ok)
        self.assertIn("Missing IMAP_USER", msg)


if __name__ == "__main__":
    unittest.main()
