"""Comprehensive FastAPI endpoint, auth, session, and security tests for src/api.py."""

from __future__ import annotations

import io
import os
import tempfile
import time
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook

import src.api as api_mod
import src.service as service_mod
from decimal import Decimal
from src.ledger import save_items_to_ledger


def _seed_claim(
    db_path: Path,
    *,
    file_hash: str,
    claim_date: str = "2026-12-10",
    category: str = "commute",
    provider: str = "Uber",
    invoice_id: str = "INV-100",
    amount_inr: float = 420.0,
    pickup: str = "Salt Lake Sec V",
    drop: str = "NSCBI Airport",
    ride_time: str = "08:30 AM",
    source_file: str = "uber_trip.pdf",
) -> None:
    save_items_to_ledger(
        [
            {
                "claim_date": claim_date,
                "date": claim_date,
                "category": category,
                "provider": provider,
                "invoice_id": invoice_id,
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
        batch_name="test_batch",
        db_path=db_path,
    )


class TestApiEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.users_root = self.tmp_path / "users"
        self.users_root.mkdir(parents=True, exist_ok=True)
        self.session_file = self.tmp_path / ".sessions.json"

        self._orig_users_root = service_mod.USERS_ROOT
        self._orig_data_root = service_mod.DATA_ROOT
        self._orig_project_root = service_mod.PROJECT_ROOT
        self._orig_session_file = api_mod._SESSION_FILE
        self._orig_public_mode = os.environ.get("PUBLIC_MODE")

        service_mod.USERS_ROOT = self.users_root
        service_mod.DATA_ROOT = self.tmp_path
        service_mod.PROJECT_ROOT = self.tmp_path
        api_mod._SESSION_FILE = self.session_file
        api_mod._SESSIONS.clear()
        api_mod._PKCE_CACHE.clear()

        os.environ["PUBLIC_MODE"] = "false"
        self.client = TestClient(api_mod.app)

    def tearDown(self) -> None:
        service_mod.USERS_ROOT = self._orig_users_root
        service_mod.DATA_ROOT = self._orig_data_root
        service_mod.PROJECT_ROOT = self._orig_project_root
        api_mod._SESSION_FILE = self._orig_session_file
        api_mod._SESSIONS.clear()
        api_mod._PKCE_CACHE.clear()
        if self._orig_public_mode is None:
            os.environ.pop("PUBLIC_MODE", None)
        else:
            os.environ["PUBLIC_MODE"] = self._orig_public_mode
        self.tmp.cleanup()

    def _create_session(self, email: str = "alice@example.com", name: str = "Alice") -> str:
        sid = f"sid-{email.split('@')[0]}-test"
        now = time.time()
        api_mod._SESSIONS[sid] = {
            "created_at": now,
            "last_seen": now,
            "token_store": {"token": "fake-access-token"},
            "profile": {"email": email, "name": name},
            "email": email,
        }
        return sid

    # ------------------------------------------------------------------
    # Root, Health, Config, Routes
    # ------------------------------------------------------------------
    def test_all_expected_routes_registered(self) -> None:
        paths = {route.path for route in api_mod.app.routes}
        expected = {
            "/",
            "/api/health",
            "/api/config",
            "/api/auth/me",
            "/api/auth/login",
            "/api/auth/callback",
            "/api/auth/logout",
            "/api/claims",
            "/api/sync",
            "/api/upload",
            "/api/claims/delete",
            "/api/claims/trash",
            "/api/claims/restore",
            "/api/claims/purge",
            "/api/export/{fmt}",
            "/api/runs",
        }
        self.assertTrue(expected.issubset(paths), f"Missing routes: {expected - paths}")

    def test_root_and_health(self) -> None:
        r_root = self.client.get("/")
        self.assertEqual(r_root.status_code, 200)
        self.assertEqual(r_root.json()["status"], "ok")
        self.assertEqual(r_root.json()["health"], "/api/health")

        r_health = self.client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        body = r_health.json()
        self.assertEqual(body["status"], "ok")
        self.assertIn("timestamp", body)
        self.assertFalse(body["public_mode"])

    def test_config_local_vs_public_mode(self) -> None:
        with patch.object(api_mod, "is_oauth_configured", return_value=True), \
             patch.object(api_mod, "check_cloud_llm_status", return_value={"configured": True, "provider": "gemini"}), \
             patch.object(api_mod, "check_ollama_status", return_value={"available": True}):
            os.environ["PUBLIC_MODE"] = "false"
            local = self.client.get("/api/config").json()
            self.assertFalse(local["public_mode"])
            self.assertTrue(local["oauth_configured"])
            self.assertTrue(local["engines"]["rule"])
            self.assertTrue(local["engines"]["hybrid"])
            self.assertTrue(local["engines"]["ollama"])
            self.assertEqual(local["llm_provider"], "gemini")

            os.environ["PUBLIC_MODE"] = "true"
            public = self.client.get("/api/config").json()
            self.assertTrue(public["public_mode"])
            self.assertFalse(public["engines"]["ollama"])

    # ------------------------------------------------------------------
    # Authentication & Session Lifecycle
    # ------------------------------------------------------------------
    def test_auth_me_unauthenticated(self) -> None:
        res = self.client.get("/api/auth/me")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertFalse(body["authenticated"])
        self.assertIsNone(body["user"])
        self.assertEqual(body["session_expires_in_sec"], 0)

    def test_auth_me_authenticated_and_expired_cleanup(self) -> None:
        sid = self._create_session()
        with patch.object(api_mod, "is_google_authenticated", return_value=True):
            res = self.client.get("/api/auth/me", cookies={api_mod.SESSION_COOKIE_NAME: sid})
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertTrue(body["authenticated"])
            self.assertEqual(body["user"]["email"], "alice@example.com")
            self.assertGreater(body["session_expires_in_sec"], 0)

        # Expire session via idle timeout
        api_mod._SESSIONS[sid]["last_seen"] = time.time() - (api_mod.SESSION_IDLE_SECONDS + 10)
        res_exp = self.client.get("/api/auth/me", cookies={api_mod.SESSION_COOKIE_NAME: sid})
        self.assertEqual(res_exp.status_code, 200)
        self.assertFalse(res_exp.json()["authenticated"])
        self.assertNotIn(sid, api_mod._SESSIONS)

    def test_auth_login_503_when_oauth_unconfigured(self) -> None:
        with patch.object(api_mod, "is_oauth_configured", return_value=False):
            res = self.client.get("/api/auth/login")
            self.assertEqual(res.status_code, 503)

    def test_auth_login_returns_pkce_url_and_caches_verifier(self) -> None:
        def fake_build(redirect_uri: str, pkce_store: dict[str, str]) -> str:
            pkce_store["oauth_state"] = "state-123"
            pkce_store["oauth_code_verifier"] = "verifier-xyz"
            return "https://accounts.google.com/o/oauth2/v2/auth?state=state-123"

        with patch.object(api_mod, "is_oauth_configured", return_value=True), \
             patch.object(api_mod, "build_authorization_url", side_effect=fake_build):
            res = self.client.get("/api/auth/login")
            self.assertEqual(res.status_code, 200)
            self.assertIn("state=state-123", res.json()["auth_url"])
            self.assertIn("state-123", api_mod._PKCE_CACHE)

    def test_auth_callback_error_and_missing_code(self) -> None:
        r_err = self.client.get("/api/auth/callback?error=access_denied", follow_redirects=False)
        self.assertEqual(r_err.status_code, 307)
        self.assertIn("auth_error=access_denied", r_err.headers["location"])

        # Encodes unsafe characters in error query param
        r_enc = self.client.get(
            "/api/auth/callback?error=bad%26redirect%3Dhttps://evil.com",
            follow_redirects=False,
        )
        self.assertEqual(r_enc.status_code, 307)
        self.assertNotIn("&redirect=", r_enc.headers["location"])
        self.assertIn("auth_error=bad%26redirect%3D", r_enc.headers["location"])

        r_miss = self.client.get("/api/auth/callback", follow_redirects=False)
        self.assertEqual(r_miss.status_code, 307)
        self.assertIn("auth_error=missing_code", r_miss.headers["location"])

        # Rejects missing or unknown OAuth CSRF state
        r_no_state = self.client.get("/api/auth/callback?code=abc", follow_redirects=False)
        self.assertEqual(r_no_state.status_code, 307)
        self.assertIn("auth_error=invalid_state", r_no_state.headers["location"])

        r_bad_state = self.client.get("/api/auth/callback?code=abc&state=forged", follow_redirects=False)
        self.assertEqual(r_bad_state.status_code, 307)
        self.assertIn("auth_error=invalid_state", r_bad_state.headers["location"])

    def test_security_headers_and_pdf_magic_byte_validation(self) -> None:
        r = self.client.get("/api/health")
        self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(r.headers.get("x-frame-options"), "DENY")
        self.assertEqual(r.headers.get("referrer-policy"), "strict-origin-when-cross-origin")
        self.assertIn("camera=()", r.headers.get("permissions-policy", ""))

        r_fake_pdf = self.client.post(
            "/api/upload",
            files=[("files", ("fake.pdf", b"not actually a pdf", "application/pdf"))],
        )
        self.assertEqual(r_fake_pdf.status_code, 400)
        self.assertIn("valid PDF", r_fake_pdf.json()["detail"])

    def test_sync_sanitizes_500_in_public_mode(self) -> None:
        os.environ["PUBLIC_MODE"] = "true"
        sid = self._create_session()
        with patch.object(api_mod, "is_google_authenticated", return_value=True), \
             patch.object(api_mod, "sync_gmail_for_user", side_effect=RuntimeError("/secret/internal/path")):
            res = self.client.post(
                "/api/sync",
                json={"start_date": "2026-12-01", "end_date": "2026-12-15"},
                cookies={api_mod.SESSION_COOKIE_NAME: sid},
            )
            self.assertEqual(res.status_code, 500)
            self.assertNotIn("/secret/internal/path", res.json()["detail"])
            self.assertEqual(res.json()["detail"], "Gmail sync failed. Please try again later.")

    def test_auth_callback_token_failure_and_success(self) -> None:
        api_mod._PKCE_CACHE["st-1"] = (time.time(), "ver-1")
        with patch.object(api_mod, "exchange_code_for_token", return_value=(False, "bad code")):
            r_fail = self.client.get("/api/auth/callback?code=bad&state=st-1", follow_redirects=False)
            self.assertEqual(r_fail.status_code, 307)
            self.assertIn("auth_error=token_exchange_failed", r_fail.headers["location"])
            self.assertNotIn("st-1", api_mod._PKCE_CACHE)

        api_mod._PKCE_CACHE["st-2"] = (time.time(), "ver-2")
        with patch.object(api_mod, "exchange_code_for_token", return_value=(True, "ok")), \
             patch.object(api_mod, "get_google_user_profile", return_value={"email": "bob@example.com", "name": "Bob"}):
            r_ok = self.client.get("/api/auth/callback?code=good&state=st-2", follow_redirects=False)
            self.assertEqual(r_ok.status_code, 307)
            self.assertIn(api_mod.SESSION_COOKIE_NAME, r_ok.cookies)
            sid = r_ok.cookies[api_mod.SESSION_COOKIE_NAME]
            self.assertIn(sid, api_mod._SESSIONS)
            self.assertEqual(api_mod._SESSIONS[sid]["email"], "bob@example.com")
            set_cookie = r_ok.headers.get("set-cookie", "").lower()
            self.assertIn("httponly", set_cookie)

    def test_auth_callback_rejects_missing_gmail_scope(self) -> None:
        api_mod._PKCE_CACHE["st-scope"] = (time.time(), "ver-scope")

        def fake_exchange(code_or_url, redirect_uri, token_store, code_verifier):
            token_store["google_oauth_token"] = {
                "access_token": "tok",
                "scope": "openid email profile",
            }
            return True, "ok"

        with patch.object(api_mod, "exchange_code_for_token", side_effect=fake_exchange), \
             patch.object(api_mod, "revoke_oauth_access") as mock_revoke:
            res = self.client.get("/api/auth/callback?code=ok&state=st-scope", follow_redirects=False)
            self.assertEqual(res.status_code, 307)
            self.assertIn("auth_error=gmail_scope_required", res.headers["location"])
            mock_revoke.assert_called_once()

    def test_auth_logout_revokes_and_clears_session(self) -> None:
        sid = self._create_session()
        with patch.object(api_mod, "revoke_oauth_access") as mock_revoke:
            res = self.client.post("/api/auth/logout", cookies={api_mod.SESSION_COOKIE_NAME: sid})
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json()["ok"])
            mock_revoke.assert_called_once()
            self.assertNotIn(sid, api_mod._SESSIONS)

    # ------------------------------------------------------------------
    # PUBLIC_MODE Access Controls
    # ------------------------------------------------------------------
    def test_public_mode_requires_auth_on_protected_routes(self) -> None:
        os.environ["PUBLIC_MODE"] = "true"
        self.assertEqual(self.client.get("/api/claims").status_code, 401)
        self.assertEqual(self.client.get("/api/claims/trash").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/claims/delete",
                json={"claim_ids": ["abc"]},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/export/zip",
                json={"start_date": "2026-01-01", "end_date": "2026-12-31"},
            ).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/runs").status_code, 401)

    def test_public_mode_blocks_upload_and_runs_even_when_authenticated(self) -> None:
        os.environ["PUBLIC_MODE"] = "true"
        sid = self._create_session()
        cookies = {api_mod.SESSION_COOKIE_NAME: sid}

        r_up = self.client.post(
            "/api/upload",
            files=[("files", ("receipt.txt", b"Uber trip Rs 250", "text/plain"))],
            cookies=cookies,
        )
        self.assertEqual(r_up.status_code, 403)

        r_runs = self.client.get("/api/runs", cookies=cookies)
        self.assertEqual(r_runs.status_code, 403)

    # ------------------------------------------------------------------
    # Claims, Filtering, & User Isolation
    # ------------------------------------------------------------------
    def test_claims_filtering_and_user_isolation(self) -> None:
        alice_ws = service_mod.get_workspace_paths("alice@example.com")
        bob_ws = service_mod.get_workspace_paths("bob@example.com")

        _seed_claim(
            alice_ws["db_path"],
            file_hash="hash-alice-uber",
            claim_date="2026-12-10",
            category="commute",
            provider="Uber",
            invoice_id="UBR-1",
            amount_inr=420.0,
            pickup="Salt Lake Sec V",
            drop="NSCBI Airport",
        )
        _seed_claim(
            alice_ws["db_path"],
            file_hash="hash-alice-jio",
            claim_date="2026-12-12",
            category="broadband",
            provider="JioFiber",
            invoice_id="JIO-9",
            amount_inr=1179.0,
            pickup="-",
            drop="-",
        )
        _seed_claim(
            bob_ws["db_path"],
            file_hash="hash-bob-ola",
            claim_date="2026-12-11",
            category="commute",
            provider="Ola",
            invoice_id="OLA-2",
            amount_inr=250.0,
        )

        sid_a = self._create_session("alice@example.com", "Alice")
        sid_b = self._create_session("bob@example.com", "Bob")

        res_a = self.client.get(
            "/api/claims?start_date=2026-12-01&end_date=2026-12-31",
            cookies={api_mod.SESSION_COOKIE_NAME: sid_a},
        )
        self.assertEqual(res_a.status_code, 200)
        body_a = res_a.json()
        self.assertEqual(body_a["summary"]["claim_count"], 2)
        self.assertAlmostEqual(body_a["summary"]["total_spend"], 1599.0, places=2)
        self.assertAlmostEqual(body_a["summary"]["commute_spend"], 420.0, places=2)
        self.assertAlmostEqual(body_a["summary"]["broadband_spend"], 1179.0, places=2)

        # Category filter
        res_commute = self.client.get(
            "/api/claims?start_date=2026-12-01&end_date=2026-12-31&category=commute",
            cookies={api_mod.SESSION_COOKIE_NAME: sid_a},
        )
        self.assertEqual(res_commute.json()["summary"]["claim_count"], 1)
        self.assertEqual(res_commute.json()["claims"][0]["provider"], "Uber")

        # Search filter
        res_search = self.client.get(
            "/api/claims?start_date=2026-12-01&end_date=2026-12-31&search=JIO-9",
            cookies={api_mod.SESSION_COOKIE_NAME: sid_a},
        )
        self.assertEqual(res_search.json()["summary"]["claim_count"], 1)
        self.assertEqual(res_search.json()["claims"][0]["provider"], "JioFiber")

        # Bob only sees his own claim
        res_b = self.client.get(
            "/api/claims?start_date=2026-12-01&end_date=2026-12-31",
            cookies={api_mod.SESSION_COOKIE_NAME: sid_b},
        )
        self.assertEqual(res_b.json()["summary"]["claim_count"], 1)
        self.assertEqual(res_b.json()["claims"][0]["provider"], "Ola")

    # ------------------------------------------------------------------
    # Sync & Upload
    # ------------------------------------------------------------------
    def test_sync_validation_and_auth(self) -> None:
        sid = self._create_session()
        cookies = {api_mod.SESSION_COOKIE_NAME: sid}

        with patch.object(api_mod, "is_google_authenticated", return_value=False):
            r_unauth = self.client.post(
                "/api/sync",
                json={"start_date": "2026-12-01", "end_date": "2026-12-15"},
                cookies=cookies,
            )
            self.assertEqual(r_unauth.status_code, 401)

        with patch.object(api_mod, "is_google_authenticated", return_value=True):
            r_bad_dates = self.client.post(
                "/api/sync",
                json={"start_date": "2026-12-20", "end_date": "2026-12-01"},
                cookies=cookies,
            )
            self.assertEqual(r_bad_dates.status_code, 400)

            r_bad_cat = self.client.post(
                "/api/sync",
                json={"start_date": "2026-12-01", "end_date": "2026-12-15", "category": "invalid"},
                cookies=cookies,
            )
            self.assertEqual(r_bad_cat.status_code, 422)

            with patch.object(
                api_mod,
                "sync_gmail_for_user",
                return_value={
                    "discovered": 2,
                    "parsed": 2,
                    "saved": 2,
                    "skipped_cached": 0,
                    "failed": [],
                    "engine_mode": "rule",
                    "duration_sec": 0.12,
                },
            ):
                r_ok = self.client.post(
                    "/api/sync",
                    json={"start_date": "2026-12-01", "end_date": "2026-12-15", "category": "commute"},
                    cookies=cookies,
                )
                self.assertEqual(r_ok.status_code, 200)
                self.assertEqual(r_ok.json()["saved"], 2)

            with patch.object(api_mod, "sync_gmail_for_user", side_effect=PermissionError("revoked")):
                r_perm = self.client.post(
                    "/api/sync",
                    json={"start_date": "2026-12-01", "end_date": "2026-12-15"},
                    cookies=cookies,
                )
                self.assertEqual(r_perm.status_code, 401)

    def test_upload_local_mode_and_size_limit(self) -> None:
        receipt_txt = (
            "Uber Trip Receipt\n"
            "Date: 15 Dec 2026\n"
            "Pickup: Park Street\n"
            "Drop: Howrah Station\n"
            "Total Fare: INR 310.00\n"
        ).encode("utf-8")

        res = self.client.post(
            "/api/upload?engine_mode=rule",
            files=[("files", ("uber_receipt.txt", receipt_txt, "text/plain"))],
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["discovered"], 1)
        self.assertEqual(body["saved"], 1)

        # Duplicate re-upload is skipped via SHA-256 hash
        res_dup = self.client.post(
            "/api/upload?engine_mode=rule",
            files=[("files", ("uber_receipt.txt", receipt_txt, "text/plain"))],
        )
        self.assertEqual(res_dup.status_code, 200)
        self.assertEqual(res_dup.json()["skipped_cached"], 1)
        self.assertEqual(res_dup.json()["saved"], 0)

        # Oversized file (>15 MB) rejected with 413
        oversized = b"x" * (api_mod.MAX_UPLOAD_BYTES + 1)
        res_big = self.client.post(
            "/api/upload",
            files=[("files", ("huge.pdf", oversized, "application/pdf"))],
        )
        self.assertEqual(res_big.status_code, 413)

    # ------------------------------------------------------------------
    # Recycle Bin (Soft Delete, Trash, Restore, Purge)
    # ------------------------------------------------------------------
    def test_recycle_bin_lifecycle(self) -> None:
        ws = service_mod.get_workspace_paths(None)
        _seed_claim(ws["db_path"], file_hash="h-1", invoice_id="INV-1", amount_inr=100.0)
        _seed_claim(ws["db_path"], file_hash="h-2", invoice_id="INV-2", amount_inr=200.0)

        # Validation: empty list rejected
        self.assertEqual(self.client.post("/api/claims/delete", json={"claim_ids": []}).status_code, 422)

        # Soft-delete h-1
        r_del = self.client.post("/api/claims/delete", json={"claim_ids": ["h-1"]})
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(r_del.json()["deleted"], 1)

        # Active list shows only h-2
        active = self.client.get("/api/claims?start_date=2026-01-01&end_date=2026-12-31").json()
        self.assertEqual([c["id"] for c in active["claims"]], ["h-2"])

        # Trash shows h-1
        trash = self.client.get("/api/claims/trash").json()
        self.assertEqual(len(trash["items"]), 1)
        self.assertEqual(trash["items"][0]["id"], "h-1")
        self.assertGreaterEqual(trash["items"][0]["days_remaining"], 29)

        # Restore h-1
        r_res = self.client.post("/api/claims/restore", json={"claim_ids": ["h-1"]})
        self.assertEqual(r_res.status_code, 200)
        self.assertEqual(r_res.json()["restored"], 1)
        self.assertEqual(len(self.client.get("/api/claims/trash").json()["items"]), 0)

        # Delete h-1 again and purge permanently
        self.client.post("/api/claims/delete", json={"claim_ids": ["h-1"]})
        r_purge = self.client.post("/api/claims/purge", json={"claim_ids": ["h-1"]})
        self.assertEqual(r_purge.status_code, 200)
        self.assertEqual(r_purge.json()["purged"], 1)
        self.assertEqual(len(self.client.get("/api/claims/trash").json()["items"]), 0)

    # ------------------------------------------------------------------
    # Exports & Runs
    # ------------------------------------------------------------------
    def test_exports_zip_xlsx_csv_pdf_and_invalid_format(self) -> None:
        ws = service_mod.get_workspace_paths(None)
        _seed_claim(ws["db_path"], file_hash="exp-1", provider="Uber", amount_inr=500.0)

        payload = {"start_date": "2026-12-01", "end_date": "2026-12-31", "claim_ids": ["exp-1"]}

        r_bad = self.client.post("/api/export/xml", json=payload)
        self.assertEqual(r_bad.status_code, 400)

        r_pdf = self.client.post("/api/export/pdf", json=payload)
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf.headers["content-type"], "application/pdf")
        self.assertIn("CommuteKit_Spend_Analysis_", r_pdf.headers["content-disposition"])
        self.assertTrue(r_pdf.content.startswith(b"%PDF-"))
        self.assertGreater(len(r_pdf.content), 2000)

        r_zip = self.client.post("/api/export/zip", json=payload)
        self.assertEqual(r_zip.status_code, 200)
        self.assertEqual(r_zip.headers["content-type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
            names = zf.namelist()
            self.assertTrue(any(n.endswith(".xlsx") for n in names))
            self.assertTrue(any(n.endswith(".csv") for n in names))

        r_xlsx = self.client.post("/api/export/xlsx", json=payload)
        self.assertEqual(r_xlsx.status_code, 200)
        wb = load_workbook(io.BytesIO(r_xlsx.content))
        self.assertGreaterEqual(len(wb.sheetnames), 1)

        r_csv = self.client.post("/api/export/csv", json=payload)
        self.assertEqual(r_csv.status_code, 200)
        text = r_csv.content.decode("utf-8")
        self.assertIn("Uber", text)

    def test_runs_endpoint_local_mode(self) -> None:
        res = self.client.get("/api/runs")
        self.assertEqual(res.status_code, 200)
        self.assertIn("runs", res.json())
        self.assertIsInstance(res.json()["runs"], list)

    def test_update_claim_and_file_preview(self) -> None:
        from src.service import get_workspace_paths

        ws = get_workspace_paths(None)
        _seed_claim(
            ws["db_path"],
            file_hash="hash_edit_1",
            claim_date="2026-12-10",
            category="commute",
            provider="Uber",
            invoice_id="UB-EDIT-1",
            amount_inr=210.0,
            pickup="",
            drop="",
            source_file="uber_edit_test.pdf",
        )
        r_upd = self.client.patch(
            "/api/claims/hash_edit_1",
            json={"provider": "Rapido", "pickup": "Home", "drop": "Office"},
        )
        self.assertEqual(r_upd.status_code, 200)
        self.assertTrue(r_upd.json()["ok"])

        r_get = self.client.get("/api/claims?start_date=2026-12-01&end_date=2026-12-31")
        self.assertEqual(r_get.status_code, 200)
        claim = next(c for c in r_get.json()["claims"] if c["id"] == "hash_edit_1")
        self.assertEqual(claim["provider"], "Rapido")
        self.assertEqual(claim["pickup"], "Home")
        self.assertEqual(claim["drop"], "Office")

        r_missing_upd = self.client.patch("/api/claims/does_not_exist", json={"provider": "Uber"})
        self.assertEqual(r_missing_upd.status_code, 404)

        r_file_404 = self.client.get("/api/claims/hash_edit_1/file")
        self.assertEqual(r_file_404.status_code, 404)

        # Write a real PDF into workspace claims_dir and verify inline serving
        pdf_path = ws["claims_dir"] / "uber_edit_test.pdf"
        pdf_path.write_bytes(b"%PDF-1.4\n%test\n")
        r_file = self.client.get("/api/claims/hash_edit_1/file")
        self.assertEqual(r_file.status_code, 200)
        self.assertEqual(r_file.headers["content-type"], "application/pdf")
        self.assertIn("inline;", r_file.headers["content-disposition"])
        # File preview uses frame-ancestors instead of X-Frame-Options: DENY
        self.assertNotIn("x-frame-options", {k.lower() for k in r_file.headers})
        self.assertIn("frame-ancestors", r_file.headers.get("content-security-policy", ""))
        self.assertIn("no-store", r_file.headers.get("cache-control", ""))
        self.assertEqual(r_file.headers["x-content-type-options"], "nosniff")

    def test_request_id_cache_control_and_rate_limit(self) -> None:
        r = self.client.get("/api/claims")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers.get("x-request-id"))
        self.assertIn("no-store", r.headers.get("cache-control", ""))
        self.assertEqual(r.headers.get("pragma"), "no-cache")
        self.assertEqual(
            r.headers.get("cross-origin-opener-policy"),
            "same-origin-allow-popups",
        )

        # Safe caller-provided request ID is echoed; malicious one is replaced
        r_ok = self.client.get("/api/claims", headers={"X-Request-ID": "req_abc-123"})
        self.assertEqual(r_ok.headers.get("x-request-id"), "req_abc-123")
        r_bad = self.client.get("/api/claims", headers={"X-Request-ID": "bad\nvalue!!!"})
        self.assertNotEqual(r_bad.headers.get("x-request-id"), "bad\nvalue!!!")

        # Sliding-window rate limit triggers 429 with Retry-After and X-Request-ID
        api_mod._RATE_LIMIT_BUCKETS.clear()
        try:
            with patch.dict(os.environ, {"DISABLE_RATE_LIMIT": "false"}):
                for _ in range(20):
                    resp = self.client.get("/api/auth/login")
                    self.assertNotEqual(resp.status_code, 429)
                blocked = self.client.get("/api/auth/login")
                self.assertEqual(blocked.status_code, 429)
                self.assertTrue(blocked.headers.get("retry-after"))
                self.assertTrue(blocked.headers.get("x-request-id"))
                self.assertIn("request_id", blocked.json())
        finally:
            api_mod._RATE_LIMIT_BUCKETS.clear()


if __name__ == "__main__":
    unittest.main()
