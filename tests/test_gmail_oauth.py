import json
import os
import tempfile
import unittest
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import src.gmail_oauth as oauth


class TestGmailOAuth(unittest.TestCase):
    def setUp(self):
        self.orig_cid = os.environ.get("GOOGLE_CLIENT_ID")
        self.orig_csecret = os.environ.get("GOOGLE_CLIENT_SECRET")
        self.orig_cred_file = oauth.CREDENTIALS_FILE
        # Isolate tests from real credentials.json in workspace
        oauth.CREDENTIALS_FILE = Path("/nonexistent/credentials.json")
        # Ensure clean env
        os.environ.pop("GOOGLE_CLIENT_ID", None)
        os.environ.pop("GOOGLE_CLIENT_SECRET", None)

    def tearDown(self):
        oauth.CREDENTIALS_FILE = self.orig_cred_file
        if self.orig_cid:
            os.environ["GOOGLE_CLIENT_ID"] = self.orig_cid
        else:
            os.environ.pop("GOOGLE_CLIENT_ID", None)

        if self.orig_csecret:
            os.environ["GOOGLE_CLIENT_SECRET"] = self.orig_csecret
        else:
            os.environ.pop("GOOGLE_CLIENT_SECRET", None)

    def test_is_oauth_configured_false_by_default(self):
        # When no credentials file or env vars
        if not oauth.CREDENTIALS_FILE.exists():
            self.assertFalse(oauth.is_oauth_configured())

    def test_oauth_config_from_env(self):
        os.environ["GOOGLE_CLIENT_ID"] = "test-client-id-123.apps.googleusercontent.com"
        os.environ["GOOGLE_CLIENT_SECRET"] = "test-secret-456"

        cfg = oauth.get_oauth_client_config()
        self.assertIsNotNone(cfg)
        self.assertEqual(cfg["client_id"], "test-client-id-123.apps.googleusercontent.com")
        self.assertEqual(cfg["client_secret"], "test-secret-456")
        self.assertTrue(oauth.is_oauth_configured())

    def test_build_authorization_url(self):
        os.environ["GOOGLE_CLIENT_ID"] = "dummy-client.apps.googleusercontent.com"
        os.environ["GOOGLE_CLIENT_SECRET"] = "dummy-secret"

        url = oauth.build_authorization_url(redirect_uri="http://localhost:8088")
        self.assertIn("accounts.google.com/o/oauth2/v2/auth", url)
        self.assertIn("dummy-client.apps.googleusercontent.com", url)
        self.assertIn("gmail.readonly", url)
        self.assertIn("response_type=code", url)
        self.assertIn("access_type=offline", url)

    def test_token_save_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_token_path = Path(tmpdir) / "test_token.json"
            orig_token_file = oauth.TOKEN_FILE
            oauth.TOKEN_FILE = test_token_path
            try:
                sample_data = {
                    "access_token": "ya29.sample_token",
                    "refresh_token": "1//sample_refresh",
                    "expires_at": 9999999999,
                }
                oauth.save_token_data(sample_data)
                self.assertTrue(test_token_path.exists())

                # Check read
                read_data = oauth.get_token_data()
                self.assertEqual(read_data["access_token"], "ya29.sample_token")

                # Check POSIX permissions (0600)
                if os.name == "posix":
                    mode = oct(test_token_path.stat().st_mode & 0o777)
                    self.assertEqual(mode, "0o600")

                # Check revocation removes token file
                oauth.revoke_oauth_access()
                self.assertFalse(test_token_path.exists())
            finally:
                oauth.TOKEN_FILE = orig_token_file

    def test_extract_auth_code(self):
        # Plain code
        self.assertEqual(oauth.extract_auth_code("4/0AeanS0v9TestCode"), "4/0AeanS0v9TestCode")
        # Full URL from address bar
        full_url = "http://localhost:8088/?code=4/0AeanS0v9TestCode&scope=https://www.googleapis.com/auth/gmail.readonly"
        self.assertEqual(oauth.extract_auth_code(full_url), "4/0AeanS0v9TestCode")

    def test_extract_auth_code_edge_cases(self):
        # Missing 4/ from Chrome double-click word selection (auto-restored)
        long_code = "0AeanS0v9TestCodeWithManyCharactersToReachLength30"
        self.assertEqual(oauth.extract_auth_code(long_code), f"4/{long_code}")

        # URL-encoded slash
        self.assertEqual(oauth.extract_auth_code("4%2F0AeanS0v9TestCode"), "4/0AeanS0v9TestCode")

        # Quoted and backtick-wrapped code
        self.assertEqual(oauth.extract_auth_code("'4/0AeanS0v9TestCode'"), "4/0AeanS0v9TestCode")
        self.assertEqual(oauth.extract_auth_code("`4/0AeanS0v9TestCode`"), "4/0AeanS0v9TestCode")

        # Address bar copied without scheme
        no_scheme = "localhost:8088/?code=4/0AeanS0v9TestCode&scope=https://www.googleapis.com/auth/gmail.readonly"
        code, redirect = oauth.extract_auth_code_and_redirect(no_scheme)
        self.assertEqual(code, "4/0AeanS0v9TestCode")
        self.assertEqual(redirect, "http://localhost:8088")

        # 127.0.0.1 address bar copy
        ip_url = "http://127.0.0.1:8088/?code=4/0AeanS0v9TestCode"
        code, redirect = oauth.extract_auth_code_and_redirect(ip_url)
        self.assertEqual(code, "4/0AeanS0v9TestCode")
        self.assertEqual(redirect, "http://127.0.0.1:8088")

        # Fragment in URL
        frag_url = "http://localhost:8088/?code=4/0AeanS0v9TestCode#state"
        code, redirect = oauth.extract_auth_code_and_redirect(frag_url)
        self.assertEqual(code, "4/0AeanS0v9TestCode")

    def test_local_listener_lifecycle(self):
        import urllib.request
        # Test starting listener on an alternate port
        port = 8099
        started = oauth.start_local_oauth_listener(port=port)
        self.assertTrue(started)

        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/favicon.ico")
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 204)
        finally:
            oauth.stop_local_oauth_listener()

    def test_is_allowed_receipt_url(self):
        self.assertTrue(oauth._is_allowed_receipt_url("https://riders.uber.com/trips/123/receipt"))
        self.assertTrue(oauth._is_allowed_receipt_url("https://uber.com/invoice.pdf"))
        self.assertFalse(oauth._is_allowed_receipt_url("http://riders.uber.com/receipt"))
        self.assertFalse(oauth._is_allowed_receipt_url("https://127.0.0.1/receipt.pdf"))
        self.assertFalse(oauth._is_allowed_receipt_url("https://localhost/receipt.pdf"))
        self.assertFalse(oauth._is_allowed_receipt_url("https://evil-uber.com/receipt.pdf"))

    def test_extract_email_bodies_and_links(self):
        import base64

        html_body = (
            "<html><style>.x{color:red;}</style><body>"
            "<p>Thanks for riding with Uber</p>"
            "<p>Total ₹245.50</p>"
            '<a href="https://riders.uber.com/trips/abc/receipt.pdf">Download PDF</a>'
            '<a href="https://evil.example.com/phish.pdf">Bad Link</a>'
            "</body></html>"
        )
        encoded_html = base64.urlsafe_b64encode(html_body.encode("utf-8")).decode("utf-8")
        payload = {
            "mimeType": "multipart/alternative",
            "parts": [
                {"mimeType": "text/html", "body": {"data": encoded_html}},
            ],
        }
        text, links = oauth._extract_email_bodies_and_links(payload)
        self.assertIn("Thanks for riding with Uber", text)
        self.assertIn("Total ₹245.50", text)
        self.assertNotIn("color:red", text)
        self.assertEqual(links, ["https://riders.uber.com/trips/abc/receipt.pdf"])

    def test_try_download_linked_pdf_blocks_off_domain_redirect(self):
        from unittest.mock import MagicMock, patch

        redirect_resp = MagicMock()
        redirect_resp.status_code = 302
        redirect_resp.headers = {"Location": "http://169.254.169.254/latest/meta-data"}

        with patch("src.gmail_oauth.requests.get", return_value=redirect_resp) as mock_get:
            result = oauth._try_download_linked_pdf("https://riders.uber.com/trips/123/receipt")
            self.assertIsNone(result)
            # Must stop after the first response and never request the disallowed redirect target
            self.assertEqual(mock_get.call_count, 1)
            self.assertFalse(mock_get.call_args.kwargs.get("allow_redirects"))

    def test_try_download_linked_pdf_allows_on_domain_redirect(self):
        from unittest.mock import MagicMock, patch

        redirect_resp = MagicMock()
        redirect_resp.status_code = 302
        redirect_resp.headers = {"Location": "https://cdn.uber.com/receipts/123.pdf"}

        pdf_resp = MagicMock()
        pdf_resp.status_code = 200
        pdf_resp.iter_content.return_value = [b"%PDF-1.4\n..."]

        with patch("src.gmail_oauth.requests.get", side_effect=[redirect_resp, pdf_resp]) as mock_get:
            result = oauth._try_download_linked_pdf("https://riders.uber.com/trips/123/receipt")
            self.assertEqual(result, b"%PDF-1.4\n...")
            self.assertEqual(mock_get.call_count, 2)

    def test_is_allowed_sender_email_allowlist_and_spoofing_guard(self):
        # Allowed exact & subdomain senders
        self.assertTrue(oauth.is_allowed_sender_email("Uber Receipts <noreply@uber.com>"))
        self.assertTrue(oauth.is_allowed_sender_email("receipts@email.uber.com", "commute"))
        self.assertTrue(oauth.is_allowed_sender_email("Jio <billing@jio.com>", "broadband"))
        self.assertTrue(oauth.is_allowed_sender_email("Airtel <ebill@airtel.in>", "broadband"))
        self.assertTrue(oauth.is_allowed_sender_email("Airtel <noreply@mail.airtel.com>", "broadband"))

        # Category isolation
        self.assertFalse(oauth.is_allowed_sender_email("Jio <billing@jio.com>", "commute"))
        self.assertFalse(oauth.is_allowed_sender_email("Uber <noreply@uber.com>", "broadband"))

        # Blocked unrelated/unsupported providers and display-name spoofing
        self.assertFalse(oauth.is_allowed_sender_email("ACT Fibernet <billing@actcorp.in>"))
        self.assertFalse(oauth.is_allowed_sender_email("BSNL <ebill@bsnl.in>"))
        self.assertFalse(oauth.is_allowed_sender_email("Amazon <auto-confirm@amazon.in>"))
        self.assertFalse(oauth.is_allowed_sender_email('"Uber Support" <scammer@evil-uber.com>'))
        self.assertFalse(oauth.is_allowed_sender_email("no-reply@uber.com.evil.org"))
        self.assertFalse(oauth.is_allowed_sender_email("Uber <noreply@uber.com>, evil@attacker.com"))
        self.assertFalse(oauth.is_allowed_sender_email("noreply@uber.com\r\nX-Injected: 1"))
        self.assertFalse(oauth.is_allowed_sender_email(""))

        # Authentication-Results spoofing guard
        self.assertFalse(oauth.has_failed_email_auth({}))
        self.assertFalse(oauth.has_failed_email_auth({"authentication-results": "mx.google.com; spf=pass dkim=pass dmarc=pass"}))
        self.assertTrue(oauth.has_failed_email_auth({"authentication-results": "mx.google.com; dmarc=fail spf=softfail"}))
        self.assertTrue(oauth.has_failed_email_auth({"authentication-results": "mx.google.com; spf=fail dkim=fail"}))

    def test_render_email_receipt_pdf_returns_valid_pdf_bytes(self):
        import io
        from pypdf import PdfReader

        pdf_bytes = oauth._render_email_receipt_pdf(
            meta_lines=["Subject: Your Uber Trip Receipt", "Email-Date: Mon, 14 Dec 2026 10:00:00 +0530"],
            body_text="Thanks for riding with Uber\nTotal: ₹245.50\n10:00 AM Salt Lake Sector V\n10:30 AM Park Street",
        )
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_bytes), 500)
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
        self.assertIn("No PDF attachment in original email", text)
        self.assertIn("INR 245.50", text)
        self.assertIn("Salt Lake Sector V", text)


if __name__ == "__main__":
    unittest.main()
