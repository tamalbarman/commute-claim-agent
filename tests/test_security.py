import os
import tempfile
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import src.extractor as extractor
import src.gmail_oauth as oauth
from src.reporter import sanitize_spreadsheet_cell


class TestSecurityHardening(unittest.TestCase):
    def test_sanitize_spreadsheet_cell_neutralizes_formulas(self):
        self.assertEqual(sanitize_spreadsheet_cell("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        self.assertEqual(sanitize_spreadsheet_cell("+1+1"), "'+1+1")
        self.assertEqual(sanitize_spreadsheet_cell("@SUM(1,1)"), "'@SUM(1,1)")
        self.assertEqual(sanitize_spreadsheet_cell("-cmd|calc"), "'-cmd|calc")
        self.assertEqual(sanitize_spreadsheet_cell("\t=1+1"), "'\t=1+1")

        # Safe values remain untouched
        self.assertEqual(sanitize_spreadsheet_cell("-"), "-")
        self.assertEqual(sanitize_spreadsheet_cell("-12.50"), "-12.50")
        self.assertEqual(sanitize_spreadsheet_cell("Rapido"), "Rapido")
        self.assertEqual(sanitize_spreadsheet_cell("RD17944577"), "RD17944577")

    def test_oauth_url_includes_state_and_pkce(self):
        orig_cid = os.environ.get("GOOGLE_CLIENT_ID")
        orig_csec = os.environ.get("GOOGLE_CLIENT_SECRET")
        orig_cred = oauth.CREDENTIALS_FILE
        try:
            oauth.CREDENTIALS_FILE = Path("/nonexistent/credentials.json")
            os.environ["GOOGLE_CLIENT_ID"] = "test-cid"
            os.environ["GOOGLE_CLIENT_SECRET"] = "test-csec"

            url = oauth.build_authorization_url()
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            self.assertIn("state", qs)
            self.assertTrue(len(qs["state"][0]) >= 16)
            self.assertIn("code_challenge", qs)
            self.assertEqual(qs.get("code_challenge_method"), ["S256"])
        finally:
            oauth.CREDENTIALS_FILE = orig_cred
            if orig_cid is not None:
                os.environ["GOOGLE_CLIENT_ID"] = orig_cid
            else:
                os.environ.pop("GOOGLE_CLIENT_ID", None)
            if orig_csec is not None:
                os.environ["GOOGLE_CLIENT_SECRET"] = orig_csec
            else:
                os.environ.pop("GOOGLE_CLIENT_SECRET", None)

    def test_oauth_callback_escapes_xss_in_error(self):
        port = 8098
        started = oauth.start_local_oauth_listener(port=port)
        self.assertTrue(started)
        try:
            payload = urllib.parse.quote("<script>alert('xss')</script>")
            req = urllib.request.Request(f"http://127.0.0.1:{port}/?error={payload}")
            with urllib.request.urlopen(req) as resp:
                body = resp.read().decode("utf-8")
                self.assertNotIn("<script>alert('xss')</script>", body)
                self.assertIn("&lt;script&gt;", body)
        finally:
            oauth.stop_local_oauth_listener()

    def test_read_pdf_text_enforces_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            big_pdf = Path(tmp_dir) / "oversized.pdf"
            big_pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 100)
            orig_limit = extractor.MAX_PDF_BYTES
            try:
                extractor.MAX_PDF_BYTES = 50
                with self.assertRaises(ValueError):
                    extractor.read_pdf_text(big_pdf)
            finally:
                extractor.MAX_PDF_BYTES = orig_limit


if __name__ == "__main__":
    unittest.main()
