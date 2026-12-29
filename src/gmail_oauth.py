from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import html as html_lib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from email.utils import getaddresses
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse

import requests

from src.fetcher import COMMUTE_KEYWORDS, sanitize_filename, sha256_file
from src.ledger import tighten_permissions
from src.logger import get_module_logger

logger = get_module_logger("gmail_oauth")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS_FILE = PROJECT_ROOT / "credentials.json"
TOKEN_FILE = PROJECT_ROOT / "token.json"

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly openid email profile"
MAX_PDF_BYTES = 15 * 1024 * 1024

_COMMUTE_SENDER_DOMAINS = (
    "uber.com",
    "ubereats.com",
    "olacabs.com",
    "rapido.bike",
    "yatrisathi.in",
    "indrive.com",
    "snapecabs.com",
    "blusmart.in",
    "meru.in",
    "savaari.com",
    "quickride.in",
)
_BROADBAND_SENDER_DOMAINS = (
    "jio.com",
    "airtel.in",
    "airtel.com",
)
_ALLOWED_RECEIPT_DOMAINS = _COMMUTE_SENDER_DOMAINS + _BROADBAND_SENDER_DOMAINS


def _get_allowed_sender_domains(category_filter: str = "all") -> tuple[str, ...]:
    if category_filter == "commute":
        return _COMMUTE_SENDER_DOMAINS
    if category_filter == "broadband":
        return _BROADBAND_SENDER_DOMAINS
    return _ALLOWED_RECEIPT_DOMAINS


def _extract_single_sender_domain(from_header: str) -> str | None:
    """Extracts a normalized domain only when From header contains exactly one valid address."""
    raw = (from_header or "").strip()
    if not raw or "\r" in raw or "\n" in raw:
        return None
    addresses = [addr.strip() for _, addr in getaddresses([raw]) if addr and addr.strip()]
    if len(addresses) != 1 or "@" not in addresses[0]:
        return None
    local, domain = addresses[0].rsplit("@", 1)
    domain = domain.strip().lower().rstrip(".")
    if not local or not domain or "." not in domain or " " in domain:
        return None
    return domain


def is_allowed_sender_email(from_header: str, category_filter: str = "all") -> bool:
    """Verifies the single actual From address (ignoring display name) matches an allowlisted provider domain."""
    domain = _extract_single_sender_domain(from_header)
    if not domain:
        return False
    allowed = _get_allowed_sender_domains(category_filter)
    return any(domain == d or domain.endswith(f".{d}") for d in allowed)


def has_failed_email_auth(headers: dict[str, str]) -> bool:
    """Returns True when Gmail Authentication-Results explicitly flags DMARC or SPF+DKIM failure."""
    auth_results = (headers.get("authentication-results") or "").lower()
    if not auth_results:
        return False
    if "dmarc=fail" in auth_results:
        return True
    return "spf=fail" in auth_results and "dkim=fail" in auth_results
_RECEIPT_URL_HINT_RE = re.compile(r"(pdf|receipt|invoice|trip|download|bill|statement)", re.IGNORECASE)
_HREF_RE = re.compile(r'href=["\'](https://[^"\'\s<>]+)["\']', re.IGNORECASE)
_PLAIN_URL_RE = re.compile(r'https://[^\s<>"\']+', re.IGNORECASE)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _is_allowed_receipt_url(url: str) -> bool:
    """Validates that a receipt URL is HTTPS on an allowlisted provider domain (SSRF guard)."""
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or re.fullmatch(r"[\d.]+", host) or ":" in host:
        return False
    return any(host == d or host.endswith(f".{d}") for d in _ALLOWED_RECEIPT_DOMAINS)


def _html_to_clean_text(raw_html: str) -> str:
    """Strips scripts/styles/tags from HTML email bodies and normalizes whitespace."""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", raw_html)
    cleaned = re.sub(r"<(br|p|div|tr|li|h[1-6])\b[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _extract_email_bodies_and_links(payload: dict) -> tuple[str, list[str]]:
    """Extracts readable receipt text and candidate HTTPS receipt links from a Gmail message payload."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    def _walk(part: dict) -> None:
        if part.get("parts"):
            for sub in part["parts"]:
                _walk(sub)
        mime = part.get("mimeType", "").lower()
        data = part.get("body", {}).get("data")
        if not data or part.get("body", {}).get("attachmentId"):
            return
        try:
            decoded = base64.urlsafe_b64decode(data.encode("utf-8")).decode("utf-8", errors="ignore")
        except Exception:
            return
        if mime == "text/plain":
            plain_parts.append(decoded)
        elif mime == "text/html":
            html_parts.append(decoded)

    _walk(payload)

    raw_html = "\n".join(html_parts)
    raw_plain = "\n".join(plain_parts)

    candidate_urls: list[str] = []
    seen_urls: set[str] = set()
    for url in _HREF_RE.findall(raw_html) + _PLAIN_URL_RE.findall(raw_plain):
        clean_url = html_lib.unescape(url).rstrip(".,;)")
        if clean_url in seen_urls:
            continue
        if _is_allowed_receipt_url(clean_url) and _RECEIPT_URL_HINT_RE.search(clean_url):
            seen_urls.add(clean_url)
            candidate_urls.append(clean_url)

    html_text = _html_to_clean_text(raw_html) if raw_html else ""
    plain_text = raw_plain.strip()
    body_text = html_text if len(html_text) > len(plain_text) else plain_text
    return body_text, candidate_urls


def _try_download_linked_pdf(url: str) -> bytes | None:
    """Attempts to download a direct/signed PDF receipt from an allowlisted HTTPS URL."""
    current_url = url
    max_redirects = 3
    try:
        for _ in range(max_redirects + 1):
            if not _is_allowed_receipt_url(current_url):
                return None
            resp = requests.get(
                current_url,
                timeout=12,
                allow_redirects=False,
                stream=True,
                headers={"User-Agent": "CommuteClaimAgent/1.0"},
            )
            if resp.status_code in (301, 302, 303, 307, 308):
                location = (resp.headers.get("Location") or "").strip()
                resp.close()
                if not location:
                    return None
                current_url = urljoin(current_url, location)
                continue
            try:
                if resp.status_code != 200:
                    return None
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_PDF_BYTES:
                        return None
                    chunks.append(chunk)
                pdf_bytes = b"".join(chunks)
                if pdf_bytes.startswith(b"%PDF-"):
                    return pdf_bytes
                return None
            finally:
                resp.close()
    except Exception as exc:
        logger.debug("Linked PDF fetch skipped for %s: %s", url, exc)
    return None


def _render_email_receipt_pdf(meta_lines: list[str], body_text: str) -> bytes:
    """Renders a body-only email receipt as a structured A4 PDF (replaces legacy .txt output)."""
    import io
    import textwrap

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    def _safe_ascii(text: str) -> str:
        # Built-in Helvetica lacks the ₹ glyph; render INR cleanly instead of missing-glyph boxes.
        return (
            text.replace("₹", "INR ")
            .replace("\u20b9", "INR ")
            .replace("→", "->")
            .replace("—", "-")
            .replace("–", "-")
            .replace("\u00a0", " ")
        )

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    margin_x = 16 * mm
    content_w = width - 2 * margin_x
    page_num = 1

    def _draw_footer(num: int) -> None:
        c.setStrokeColorRGB(0.84, 0.87, 0.92)
        c.setLineWidth(0.5)
        c.line(margin_x, 14 * mm, width - margin_x, 14 * mm)
        c.setFillColorRGB(0.42, 0.46, 0.54)
        c.setFont("Helvetica", 7.5)
        c.drawString(
            margin_x,
            9.5 * mm,
            "Rendered from the Gmail email body (no PDF attachment was included by the sender).",
        )
        c.drawRightString(width - margin_x, 9.5 * mm, f"Page {num}")

    def _new_page() -> float:
        nonlocal page_num
        _draw_footer(page_num)
        c.showPage()
        page_num += 1
        c.setFillColorRGB(0.11, 0.14, 0.20)
        return height - 18 * mm

    # Header band
    header_h = 18 * mm
    c.setFillColorRGB(0.09, 0.16, 0.28)
    c.rect(0, height - header_h, width, header_h, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(margin_x, height - 10.5 * mm, "CommuteKit - Email Receipt")
    c.setFont("Helvetica", 8)
    c.setFillColorRGB(0.78, 0.85, 0.96)
    c.drawRightString(width - margin_x, height - 10.2 * mm, "No PDF attachment in original email")

    y = height - header_h - 8 * mm

    if meta_lines:
        wrapped_meta: list[tuple[str, str]] = []
        for line in meta_lines:
            safe_line = _safe_ascii(line).strip()
            if not safe_line:
                continue
            if ":" in safe_line:
                k, v = safe_line.split(":", 1)
                wrapped_meta.append((k.strip(), v.strip()))
            else:
                wrapped_meta.append(("", safe_line))

        meta_rows: list[tuple[str, str]] = []
        for k, v in wrapped_meta:
            parts = textwrap.wrap(v, width=78) or [""]
            meta_rows.append((k, parts[0]))
            for extra in parts[1:]:
                meta_rows.append(("", extra))

        box_h = max(10 * mm, len(meta_rows) * 4.8 * mm + 5 * mm)
        c.setFillColorRGB(0.95, 0.97, 0.99)
        c.setStrokeColorRGB(0.84, 0.87, 0.92)
        c.setLineWidth(0.5)
        c.roundRect(margin_x, y - box_h, content_w, box_h, 3, stroke=1, fill=1)

        row_y = y - 5.2 * mm
        for k, v in meta_rows:
            if k:
                c.setFillColorRGB(0.28, 0.33, 0.42)
                c.setFont("Helvetica-Bold", 8.5)
                c.drawString(margin_x + 4 * mm, row_y, f"{k}:")
                c.setFillColorRGB(0.11, 0.14, 0.20)
                c.setFont("Helvetica", 8.5)
                c.drawString(margin_x + 30 * mm, row_y, v)
            else:
                c.setFillColorRGB(0.11, 0.14, 0.20)
                c.setFont("Helvetica", 8.5)
                c.drawString(margin_x + 30 * mm, row_y, v)
            row_y -= 4.8 * mm
        y -= box_h + 7 * mm

    c.setFillColorRGB(0.11, 0.14, 0.20)
    c.setFont("Helvetica", 9.5)
    key_label_re = re.compile(
        r"^(total|fare|amount|paid|subtotal|tax|cgst|sgst|igst|date|time|pickup|drop|from|to|receipt|invoice|trip|booking|driver|vehicle)\b[^:]{0,20}:",
        re.IGNORECASE,
    )

    for raw_line in body_text.splitlines():
        clean = _safe_ascii(raw_line).strip()
        if not clean:
            y -= 2.8 * mm
            if y < 20 * mm:
                y = _new_page()
            continue

        is_key_line = bool(key_label_re.match(clean))
        font_name = "Helvetica-Bold" if is_key_line else "Helvetica"
        c.setFont(font_name, 9.2 if is_key_line else 9.0)
        c.setFillColorRGB(0.08, 0.11, 0.16) if is_key_line else c.setFillColorRGB(0.18, 0.22, 0.28)
        for wrapped in textwrap.wrap(clean, width=96) or [""]:
            if y < 20 * mm:
                y = _new_page()
                c.setFont(font_name, 9.2 if is_key_line else 9.0)
            c.drawString(margin_x, y, wrapped)
            y -= 4.6 * mm

    _draw_footer(page_num)
    c.save()
    return buf.getvalue()


def get_oauth_client_config() -> dict | None:
    """Loads Google OAuth Client ID and Secret from env/secrets or credentials.json."""
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    csecret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if cid and csecret:
        redirect = os.environ.get("OAUTH_REDIRECT_URI", "").strip() or "http://localhost:8088"
        return {
            "client_id": cid,
            "client_secret": csecret,
            "redirect_uris": [redirect],
        }

    if CREDENTIALS_FILE.exists():
        tighten_permissions(CREDENTIALS_FILE, is_dir=False)
        try:
            data = json.loads(CREDENTIALS_FILE.read_text(encoding="utf-8"))
            client_info = data.get("installed") or data.get("web") or {}
            client_id = client_info.get("client_id")
            client_secret = client_info.get("client_secret")
            if client_id and client_secret:
                return {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uris": client_info.get("redirect_uris", ["http://localhost:8088"]),
                }
        except Exception as exc:
            logger.warning("Could not parse credentials.json: %s", exc)

    return None


def is_oauth_configured() -> bool:
    """Returns True if Google OAuth Client credentials are available."""
    return get_oauth_client_config() is not None


def is_authenticated(token_store: dict | None = None) -> bool:
    """Returns True if a valid token exists or can be refreshed."""
    return get_valid_access_token(token_store=token_store) is not None


def has_gmail_readonly_scope(token_store: dict | None = None) -> bool:
    """Returns False when the stored OAuth token explicitly omits gmail.readonly."""
    data = get_token_data(token_store=token_store)
    if not data or "scope" not in data:
        return True
    scopes = set(str(data.get("scope") or "").split())
    return "https://www.googleapis.com/auth/gmail.readonly" in scopes


def get_token_data(token_store: dict | None = None) -> dict | None:
    """Reads stored token from session token_store (if provided) or token.json."""
    if token_store is not None:
        return token_store.get("google_oauth_token")
    if not TOKEN_FILE.exists():
        return None
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_token_data(token_data: dict, token_store: dict | None = None) -> None:
    """Saves OAuth tokens to session token_store (if provided) or token.json with 0600 permissions."""
    if token_store is not None:
        token_store["google_oauth_token"] = token_data
        logger.info("Saved Google OAuth token to session store.")
        return
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    tighten_permissions(TOKEN_FILE, is_dir=False)
    logger.info("Saved and secured token.json with 0600 permissions.")


def get_valid_access_token(token_store: dict | None = None) -> str | None:
    """Returns a valid access token, automatically refreshing it if expired."""
    data = get_token_data(token_store=token_store)
    if not data:
        return None

    access_token = data.get("access_token")
    expires_at = data.get("expires_at", 0)

    # If access token has at least 60 seconds of validity left
    if access_token and time.time() < (expires_at - 60):
        return access_token

    # Need refresh
    refresh_token = data.get("refresh_token")
    if not refresh_token:
        logger.warning("No refresh_token found in token.json")
        return None

    cfg = get_oauth_client_config()
    if not cfg:
        logger.warning("Cannot refresh token: missing OAuth client configuration.")
        return None

    try:
        payload = {
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        resp = requests.post(TOKEN_ENDPOINT, data=payload, timeout=10)
        if resp.status_code == 200:
            new_data = resp.json()
            data["access_token"] = new_data["access_token"]
            data["expires_at"] = time.time() + new_data.get("expires_in", 3600)
            save_token_data(data, token_store=token_store)
            logger.info("Successfully refreshed Google OAuth access token.")
            return data["access_token"]
        else:
            logger.error("Token refresh failed (%d): %s", resp.status_code, resp.text)
    except Exception as exc:
        logger.error("Error refreshing token: %s", exc)

    return None


def build_authorization_url(
    redirect_uri: str = "http://localhost:8088",
    pkce_store: dict | None = None,
) -> str:
    """Constructs the Google OAuth 2.0 consent URL with CSRF state and PKCE."""
    global _oauth_state, _oauth_code_verifier
    cfg = get_oauth_client_config()
    if not cfg:
        raise ValueError("Google OAuth is not configured. Provide credentials.json or GOOGLE_CLIENT_ID in .env.")

    state = secrets.token_urlsafe(24)
    code_verifier = secrets.token_urlsafe(48)
    code_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    if pkce_store is not None:
        pkce_store["oauth_state"] = state
        pkce_store["oauth_code_verifier"] = code_verifier
    else:
        _oauth_state = state
        _oauth_code_verifier = code_verifier

    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": READONLY_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_ENDPOINT}?{urlencode(params)}"


def extract_auth_code_and_redirect(
    raw_input: str,
    default_redirect: str = "http://localhost:8088",
) -> tuple[str, str]:
    """Extracts clean authorization code and matches the redirect URI even if
    the user pastes the full redirected callback URL with fragments/encodings."""
    cleaned = raw_input.strip().strip("'\"`")
    redirect_uri = default_redirect

    if "#" in cleaned:
        cleaned = cleaned.split("#", 1)[0].strip()

    # If user copied address bar without scheme (e.g. localhost:8088/?code=...)
    # Check if string starts with a URL scheme (ignore schemes in query params like &scope=https://...)
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", cleaned):
        if cleaned.startswith("localhost") or cleaned.startswith("127.0.0.1"):
            cleaned = f"http://{cleaned}"

    if cleaned.startswith("http://") or cleaned.startswith("https://"):
        parsed = urlparse(cleaned)
        port_part = f":{parsed.port}" if parsed.port else ""
        redirect_uri = f"{parsed.scheme}://{parsed.hostname}{port_part}"
        qs = parse_qs(parsed.query)
        if "code" in qs:
            cleaned = qs["code"][0]
    elif "code=" in cleaned:
        parts = cleaned.split("code=", 1)[1]
        cleaned = parts.split("&", 1)[0]

    cleaned = unquote(cleaned).strip()
    if "&" in cleaned:
        cleaned = cleaned.split("&", 1)[0].strip()

    # Auto-repair common Chrome double-click selection where '4/' is skipped:
    # Google OAuth auth codes start with '4/0A...' (or '4/0B...').
    # Double-clicking in Chrome selects word boundary, dropping '4/'.
    if not cleaned.startswith("4/") and (cleaned.startswith("0A") or cleaned.startswith("0B")) and len(cleaned) >= 30:
        logger.info("Auto-restoring missing '4/' prefix from Chrome word selection.")
        cleaned = f"4/{cleaned}"

    cleaned = cleaned.strip(" .,;:\n\r\t")
    return cleaned, redirect_uri


def extract_auth_code(raw_input: str) -> str:
    code, _ = extract_auth_code_and_redirect(raw_input)
    return code


_oauth_server: HTTPServer | None = None
_oauth_server_port: int | None = None
_oauth_server_lock = threading.Lock()
_oauth_last_status: tuple[bool, str] | None = None
_oauth_state: str | None = None
_oauth_code_verifier: str | None = None


class OAuthCallbackHandler(BaseHTTPRequestHandler):
    """Handles Google OAuth loopback redirects on localhost:8088."""

    def do_GET(self) -> None:
        global _oauth_last_status
        parsed = urlparse(self.path)
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        qs = parse_qs(parsed.query)
        if "code" in qs:
            if _oauth_state is not None:
                incoming_state = qs.get("state", [""])[0]
                if not incoming_state or not secrets.compare_digest(incoming_state, _oauth_state):
                    _oauth_last_status = (False, "OAuth state mismatch (possible CSRF).")
                    self.send_response(400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"<h1>Invalid OAuth State</h1><p>Please restart sign-in from the dashboard.</p>")
                    return
            code = qs["code"][0]
            ok, msg = exchange_code_for_token(code, redirect_uri="http://localhost:8088")
            _oauth_last_status = (ok, msg)
            if ok:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Account Connected</title>
  <style>
    :root {
      --primary: #0f172a;
      --primary-hover: #1e293b;
      --text-main: #0f172a;
      --text-muted: #64748b;
      --bg: #f8fafc;
      --card-bg: #ffffff;
      --border: #e2e8f0;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      background: var(--bg);
      color: var(--text-main);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 24px;
      -webkit-font-smoothing: antialiased;
    }
    .container {
      width: 100%;
      max-width: 440px;
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 12px;
      box-shadow: 0 4px 12px rgba(15, 23, 42, 0.04);
      padding: 36px 32px;
      text-align: center;
    }
    .status-badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: #f0fdf4;
      color: #166534;
      padding: 3px 10px;
      border-radius: 9999px;
      font-size: 11.5px;
      font-weight: 500;
      letter-spacing: 0.02em;
      text-transform: uppercase;
      margin-bottom: 16px;
      border: 1px solid #bbf7d0;
    }
    .status-dot {
      width: 6px;
      height: 6px;
      background: #16a34a;
      border-radius: 50%;
    }
    h1 {
      font-size: 20px;
      font-weight: 600;
      color: var(--text-main);
      margin-bottom: 8px;
      letter-spacing: -0.02em;
    }
    p.lead {
      font-size: 14px;
      color: var(--text-muted);
      line-height: 1.5;
      margin-bottom: 22px;
    }
    .details-box {
      background: #f8fafc;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 16px;
      margin-bottom: 22px;
      text-align: left;
    }
    .details-row {
      display: flex;
      justify-content: space-between;
      font-size: 12.5px;
      color: #334155;
      padding: 5px 0;
    }
    .details-row:not(:last-child) {
      border-bottom: 1px solid #edf2f7;
    }
    .details-row span.label {
      color: var(--text-muted);
    }
    .btn-primary {
      display: inline-block;
      width: 100%;
      background: var(--primary);
      color: #ffffff;
      font-size: 14px;
      font-weight: 500;
      padding: 10px 20px;
      border-radius: 6px;
      text-decoration: none;
      transition: background 0.15s ease;
      cursor: pointer;
    }
    .btn-primary:hover {
      background: var(--primary-hover);
    }
    .subtext {
      font-size: 12px;
      color: #94a3b8;
      margin-top: 16px;
      line-height: 1.4;
    }
  </style>
</head>
<body>
  <div class="container">
    <div class="status-badge">
      <span class="status-dot"></span>
      Authenticated
    </div>
    <h1>Account Connected</h1>
    <p class="lead">
      Google authentication was verified successfully. Read-only permissions are active.
    </p>

    <div class="details-box">
      <div class="details-row">
        <span class="label">Token Storage</span>
        <span>Local Encrypted File (token.json)</span>
      </div>
      <div class="details-row">
        <span class="label">Access Scope</span>
        <span>Read-Only (gmail.readonly)</span>
      </div>
      <div class="details-row">
        <span class="label">Sync Readiness</span>
        <span>Ready</span>
      </div>
    </div>

    <a href="http://localhost:8501" class="btn-primary">Return to Dashboard</a>
    <p class="subtext">You can safely close this browser window.</p>
  </div>
</body>
</html>"""
                self.wfile.write(html.encode("utf-8"))
            else:
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                err_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Sign-In Issue | Claim Assistant</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #f8fafc;
      color: #0f172a;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }}
    .card {{
      max-width: 460px;
      background: white;
      border: 1px solid #fee2e2;
      border-radius: 16px;
      box-shadow: 0 10px 25px -5px rgba(239, 68, 68, 0.08);
      padding: 36px 28px;
      text-align: center;
    }}
    .badge {{
      display: inline-block;
      background: #fef2f2;
      color: #b91c1c;
      font-size: 12px;
      font-weight: 600;
      padding: 4px 12px;
      border-radius: 9999px;
      margin-bottom: 14px;
      border: 1px solid #fecaca;
    }}
    h1 {{ font-size: 20px; color: #991b1b; margin-bottom: 12px; }}
    p {{ font-size: 14px; color: #475569; line-height: 1.5; margin-bottom: 20px; }}
    .error-box {{
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      padding: 12px;
      font-family: monospace;
      font-size: 12px;
      color: #dc2626;
      word-break: break-all;
      margin-bottom: 24px;
      text-align: left;
    }}
    .btn {{
      display: inline-block;
      background: #2563eb;
      color: white;
      text-decoration: none;
      padding: 10px 20px;
      border-radius: 8px;
      font-weight: 600;
      font-size: 14px;
    }}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">SIGN-IN ATTENTION NEEDED</div>
    <h1>Could Not Complete Google Sign-In</h1>
    <p>Google returned an authorization message during the exchange process:</p>
    <div class="error-box">{html_lib.escape(str(msg), quote=True)}</div>
    <a href="http://localhost:8501" class="btn">Return to Dashboard & Retry</a>
  </div>
</body>
</html>"""
                self.wfile.write(err_html.encode("utf-8"))
        elif "error" in qs:
            err = qs["error"][0]
            safe_err = html_lib.escape(str(err), quote=True)
            _oauth_last_status = (False, f"Google OAuth error: {err}")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            cancel_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Sign-In Cancelled</title>
  <style>
    body {{ font-family: -apple-system, sans-serif; background: #f8fafc; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
    .card {{ background: white; border: 1px solid #e2e8f0; border-radius: 12px; padding: 32px; text-align: center; max-width: 400px; }}
    h1 {{ font-size: 20px; color: #334155; margin-bottom: 8px; }}
    p {{ font-size: 14px; color: #64748b; margin-bottom: 20px; }}
    a {{ color: #2563eb; text-decoration: none; font-weight: 600; font-size: 14px; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Sign-In Window Closed</h1>
    <p>Sign-in was cancelled ({safe_err}). You can re-open it anytime from your dashboard.</p>
    <a href="http://localhost:8501">Return to Dashboard →</a>
  </div>
</body>
</html>"""
            self.wfile.write(cancel_html.encode("utf-8"))
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h1>OAuth Callback Server Active</h1><p>Waiting for Google redirect...</p>")

    def log_message(self, format: str, *args: object) -> None:
        pass


def start_local_oauth_listener(port: int = 8088) -> bool:
    """Starts a background HTTP daemon on localhost:port to automatically capture Google's OAuth redirect."""
    global _oauth_server, _oauth_server_port
    with _oauth_server_lock:
        if _oauth_server is not None:
            if _oauth_server_port == port:
                return True
            try:
                _oauth_server.shutdown()
                _oauth_server.server_close()
            except Exception:
                pass
            _oauth_server = None
            _oauth_server_port = None

        try:
            server = HTTPServer(("127.0.0.1", port), OAuthCallbackHandler)
            _oauth_server = server
            _oauth_server_port = port
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            logger.info("Started background OAuth callback server on http://localhost:%d", port)
            return True
        except OSError as exc:
            logger.warning("Could not start OAuth callback server on port %d: %s", port, exc)
            return False


def stop_local_oauth_listener() -> None:
    """Stops the local OAuth callback server if running."""
    global _oauth_server, _oauth_server_port
    with _oauth_server_lock:
        if _oauth_server is not None:
            try:
                _oauth_server.shutdown()
                _oauth_server.server_close()
            except Exception:
                pass
            _oauth_server = None
            _oauth_server_port = None


def get_oauth_last_status() -> tuple[bool, str] | None:
    """Returns the last status recorded by the callback server, if any."""
    return _oauth_last_status


def exchange_code_for_token(
    code_or_url: str,
    redirect_uri: str = "http://localhost:8088",
    token_store: dict | None = None,
    code_verifier: str | None = None,
) -> tuple[bool, str]:
    """Exchanges an authorization code (or full redirected callback URL) for access and refresh tokens."""
    cfg = get_oauth_client_config()
    if not cfg:
        return False, "Google OAuth is not configured. Please provide credentials.json in the project root."

    code, matched_redirect = extract_auth_code_and_redirect(code_or_url, default_redirect=redirect_uri)
    if not code:
        return False, "Empty or invalid authorization code."

    # Try token exchange with matched redirect URI
    payload = {
        "code": code,
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "redirect_uri": matched_redirect,
        "grant_type": "authorization_code",
    }
    verifier = code_verifier if code_verifier is not None else _oauth_code_verifier
    if verifier:
        payload["code_verifier"] = verifier

    try:
        resp = requests.post(TOKEN_ENDPOINT, data=payload, timeout=15)
        # If redirect_uri mismatch, retry with alternative (http://localhost:8088 vs http://localhost)
        if resp.status_code != 200 and "redirect_uri_mismatch" in resp.text and "localhost" in matched_redirect:
            alt_redirect = "http://localhost" if ":8088" in matched_redirect else "http://localhost:8088"
            payload["redirect_uri"] = alt_redirect
            resp = requests.post(TOKEN_ENDPOINT, data=payload, timeout=15)

        if resp.status_code == 200:
            token_json = resp.json()
            token_json["expires_at"] = time.time() + token_json.get("expires_in", 3600)
            save_token_data(token_json, token_store=token_store)
            return True, "Authentication successful! Google OAuth token saved."
        else:
            err_text = resp.text
            try:
                err_data = resp.json()
                err_desc = err_data.get("error_description", "")
                err_code = err_data.get("error", "")
                if "Malformed auth code" in err_desc or err_code == "invalid_grant":
                    return False, (
                        "Google rejected the authorization code ('Malformed auth code' or code already redeemed/expired). "
                        "Google authorization codes can only be used ONCE and expire within a few minutes. "
                        "Please click the Google Sign-In link above to generate a fresh sign-in."
                    )
            except Exception:
                pass
            return False, f"Google token exchange failed: {err_text}"
    except Exception as exc:
        return False, f"Error connecting to Google token endpoint: {exc}"


def authenticate_interactive(port: int = 8088, timeout_seconds: int = 120) -> bool:
    """Interactively authenticates with Google OAuth in CLI mode:
    starts the local listener, opens the browser, and waits for the redirect."""
    import webbrowser

    if is_authenticated():
        logger.info("Already authenticated.")
        return True

    auth_url = build_authorization_url(redirect_uri=f"http://localhost:{port}")
    start_local_oauth_listener(port=port)

    print("\n" + "=" * 60)
    print("  🔒 Google OAuth 2.0 Sign-In")
    print("=" * 60)
    print("Opening Google Sign-In in your browser...")
    print(f"\nIf the browser does not open automatically, visit this URL:\n\n{auth_url}\n")
    print("-" * 60)

    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    print("Waiting for Google approval redirect on http://localhost:8088...")
    print("(Press Ctrl+C to cancel)\n")

    start_wait = time.time()
    try:
        while time.time() - start_wait < timeout_seconds:
            if is_authenticated():
                print("\n✅ Google Sign-In Successful! Token saved.\n")
                return True
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nAuthentication cancelled by user.")
        return False

    if is_authenticated():
        return True

    print("\nTimed out waiting for browser redirect.")
    return False


def _format_name_from_email(email_addr: str) -> str:
    local = email_addr.split("@", 1)[0]
    parts = [p for p in re.split(r"[._\-+]+", local) if p and not p.isdigit()]
    return " ".join(p.capitalize() for p in parts) if parts else email_addr


def get_google_user_profile(token_store: dict | None = None) -> dict | None:
    """Returns {'email': ..., 'name': ..., 'picture': ...} for the authenticated Google user."""
    if token_store is not None and token_store.get("google_user_profile"):
        return token_store["google_user_profile"]

    access_token = get_valid_access_token(token_store=token_store)
    if not access_token:
        return None

    headers = {"Authorization": f"Bearer {access_token}"}
    email_addr = ""
    name = ""
    picture = ""

    # 1. Try standard OIDC userinfo endpoint (available when openid/profile/email scopes are granted)
    try:
        resp = requests.get("https://www.googleapis.com/oauth2/v3/userinfo", headers=headers, timeout=8)
        if resp.status_code == 200:
            info = resp.json()
            email_addr = (info.get("email") or "").strip().lower()
            name = (info.get("name") or "").strip()
            picture = (info.get("picture") or "").strip()
    except Exception as exc:
        logger.debug("OIDC userinfo lookup skipped: %s", exc)

    # 2. Fallback to Gmail profile endpoint for emailAddress
    if not email_addr:
        try:
            resp = requests.get(f"{GMAIL_API_BASE}/profile", headers=headers, timeout=10)
            if resp.status_code == 200:
                email_addr = (resp.json().get("emailAddress") or "").strip().lower()
        except Exception as exc:
            logger.warning("Could not fetch Google user profile: %s", exc)

    if not email_addr:
        return None

    profile = {
        "email": email_addr,
        "name": name or _format_name_from_email(email_addr),
        "picture": picture,
    }
    if token_store is not None:
        token_store["google_user_profile"] = profile
        token_store["google_user_email"] = email_addr
    return profile


def get_google_user_email(token_store: dict | None = None) -> str | None:
    """Returns the authenticated user's Gmail address."""
    profile = get_google_user_profile(token_store=token_store)
    return profile.get("email") if profile else None


def revoke_oauth_access(token_store: dict | None = None) -> tuple[bool, str]:
    """Revokes the current token at Google and removes it from token_store or token.json."""
    data = get_token_data(token_store=token_store)
    if not data:
        return True, "No active token to revoke."

    token = data.get("refresh_token") or data.get("access_token")
    if token:
        try:
            requests.post(REVOKE_ENDPOINT, params={"token": token}, timeout=10)
        except Exception:
            pass

    if token_store is not None:
        token_store.pop("google_oauth_token", None)
        token_store.pop("google_user_email", None)
        token_store.pop("google_user_profile", None)
        return True, "Google OAuth access revoked and session token cleared."

    if TOKEN_FILE.exists():
        TOKEN_FILE.unlink()

    return True, "Google OAuth access revoked and local token.json removed."


def fetch_gmail_oauth_pdfs(
    start_date: datetime,
    end_date: datetime,
    out_dir: Path,
    token_store: dict | None = None,
    category_filter: str = "all",
) -> list[Path]:
    """Searches and downloads commute/broadband PDF receipts via the official Gmail REST API."""
    access_token = get_valid_access_token(token_store=token_store)
    if not access_token:
        raise PermissionError("Not authenticated with Google OAuth. Please connect your Google account.")

    out_dir.mkdir(parents=True, exist_ok=True)
    tighten_permissions(out_dir, is_dir=True)

    headers = {"Authorization": f"Bearer {access_token}"}
    saved_pdfs: list[Path] = []
    seen_hashes: set[str] = set()

    # Build Gmail query filter using strict provider sender-domain allowlist
    after_str = start_date.strftime("%Y/%m/%d")
    # before is exclusive in Gmail search, so add 1 day to include end_date
    before_str = (end_date + timedelta(days=1)).strftime("%Y/%m/%d")
    allowed_domains = _get_allowed_sender_domains(category_filter)
    from_clause = " OR ".join(allowed_domains)
    gmail_query = f"after:{after_str} before:{before_str} filename:pdf from:({from_clause})"

    logger.info("Searching Gmail with query: %s", gmail_query)

    try:
        search_url = f"{GMAIL_API_BASE}/messages"
        resp = requests.get(
            search_url,
            headers=headers,
            params={"q": gmail_query, "maxResults": 100},
            timeout=20,
        )

        if resp.status_code == 403:
            err_detail = ""
            try:
                err_detail = resp.json().get("error", {}).get("message", "")
            except Exception:
                err_detail = resp.text

            proj_id = ""
            if not os.environ.get("GOOGLE_CLIENT_ID") and CREDENTIALS_FILE.exists():
                try:
                    c_data = json.loads(CREDENTIALS_FILE.read_text(encoding="utf-8"))
                    c_info = c_data.get("installed") or c_data.get("web") or {}
                    proj_id = c_info.get("project_id", "")
                except Exception:
                    pass

            if "insufficient" in err_detail.lower() or "scope" in err_detail.lower():
                msg = (
                    "Gmail read-only permission was not granted on the Google consent screen. "
                    "Please go to Settings -> Disconnect Account, click Sign in with Google again, "
                    "and check the box to allow viewing your email messages."
                )
            else:
                enable_url = (
                    f"https://console.cloud.google.com/apis/library/gmail.googleapis.com?project={proj_id}"
                    if proj_id
                    else "https://console.cloud.google.com/apis/library/gmail.googleapis.com"
                )
                msg = (
                    f"Google returned 403 Forbidden: {err_detail or 'Access denied'}.\n\n"
                    f"If the Gmail API is not enabled on this OAuth client's project, enable it here (100% Free):\n{enable_url}\n\n"
                    "Once enabled (or after granting the Gmail permission checkbox), click 'Sync Invoices' again!"
                )
            logger.error("Gmail API 403 Forbidden: %s | Detail: %s", msg, err_detail)
            raise PermissionError(msg)

        resp.raise_for_status()
        messages = resp.json().get("messages", [])
        seen_msg_ids = {m["id"] for m in messages if "id" in m}

        if category_filter in ("all", "commute"):
            commute_from = " OR ".join(_COMMUTE_SENDER_DOMAINS)
            ride_query = (
                f"after:{after_str} before:{before_str} -filename:pdf "
                f"from:({commute_from}) "
                '("receipt" OR "trip" OR "invoice" OR "fare" OR "ride" OR "booking" OR "payment" OR "ticket" OR "bill" OR "summary")'
            )
            logger.info("Searching Gmail for link/body ride receipts: %s", ride_query)
            ride_resp = requests.get(
                search_url,
                headers=headers,
                params={"q": ride_query, "maxResults": 50},
                timeout=20,
            )
            if ride_resp.status_code == 200:
                for m in ride_resp.json().get("messages", []):
                    if m.get("id") and m["id"] not in seen_msg_ids:
                        seen_msg_ids.add(m["id"])
                        messages.append(m)

        logger.info("Found %d matching messages via Gmail API.", len(messages))

        def extract_pdf_parts(part_list: list) -> list:
            found = []
            for p in part_list:
                if p.get("parts"):
                    found.extend(extract_pdf_parts(p["parts"]))
                fname = p.get("filename", "").lower()
                mime = p.get("mimeType", "").lower()
                if (fname.endswith(".pdf") or mime == "application/pdf") and p.get("body", {}).get("attachmentId"):
                    found.append(p)
            return found

        session = requests.Session()
        session.headers.update(headers)

        def fetch_message_pdfs(msg_item: dict) -> list[tuple[str, str, bytes]]:
            msg_id = msg_item["id"]
            msg_url = f"{GMAIL_API_BASE}/messages/{msg_id}"
            m_resp = session.get(msg_url, timeout=15)
            if m_resp.status_code != 200:
                return []

            msg_data = m_resp.json()
            payload = msg_data.get("payload", {})
            hdrs = {
                h.get("name", "").lower(): h.get("value", "")
                for h in payload.get("headers", [])
            }
            sender_header = hdrs.get("from", "")
            if not is_allowed_sender_email(sender_header, category_filter=category_filter):
                sender_domain = _extract_single_sender_domain(sender_header) or "unparseable"
                logger.info("Skipping message %s from non-allowlisted domain: %s", msg_id, sender_domain)
                return []
            if has_failed_email_auth(hdrs):
                logger.warning("Skipping message %s due to failed sender authentication (DMARC/SPF/DKIM).", msg_id)
                return []

            parts = payload.get("parts", [payload])
            results: list[tuple[str, str, bytes]] = []

            for part in extract_pdf_parts(parts):
                filename = part.get("filename") or f"receipt_{msg_id}.pdf"
                att_id = part["body"]["attachmentId"]
                att_url = f"{GMAIL_API_BASE}/messages/{msg_id}/attachments/{att_id}"
                att_resp = session.get(att_url, timeout=20)
                if att_resp.status_code != 200:
                    continue

                raw_base64 = att_resp.json().get("data", "")
                pdf_bytes = base64.urlsafe_b64decode(raw_base64.encode("utf-8"))
                if len(pdf_bytes) > MAX_PDF_BYTES:
                    logger.warning("Skipping attachment %s: exceeds 15MB safety limit.", filename)
                    continue
                if not pdf_bytes.startswith(b"%PDF-"):
                    logger.warning("Skipping attachment %s: invalid PDF header.", filename)
                    continue
                results.append((msg_id, filename, pdf_bytes))

            if not results:
                body_text, candidate_urls = _extract_email_bodies_and_links(payload)
                for url in candidate_urls[:3]:
                    linked_pdf = _try_download_linked_pdf(url)
                    if linked_pdf is not None:
                        results.append((msg_id, f"linked_receipt_{msg_id}.pdf", linked_pdf))
                        break
                if not results and len(body_text) >= 60:
                    if re.search(r"(?:₹|INR|Rs\.?|Total|Fare|Trip|Receipt|Invoice|Amount|Paid|Booking)", body_text, re.IGNORECASE):
                        meta_lines = []
                        if hdrs.get("subject"):
                            meta_lines.append(f"Subject: {hdrs['subject']}")
                        if hdrs.get("date"):
                            meta_lines.append(f"Email-Date: {hdrs['date']}")
                        if candidate_urls:
                            meta_lines.append(f"Receipt-Link: {candidate_urls[0]}")
                        pdf_bytes = _render_email_receipt_pdf(meta_lines, body_text)
                        results.append((msg_id, f"email_receipt_{msg_id}.pdf", pdf_bytes))

            return results

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(fetch_message_pdfs, m) for m in messages]
            for fut in as_completed(futures):
                for msg_id, filename, pdf_bytes in fut.result():
                    safe_name = sanitize_filename(filename)
                    target_path = out_dir / f"{msg_id}_{safe_name}"
                    target_path.write_bytes(pdf_bytes)

                    digest = sha256_file(target_path)
                    if digest in seen_hashes:
                        target_path.unlink()
                        continue

                    seen_hashes.add(digest)
                    saved_pdfs.append(target_path)

    except Exception as exc:
        logger.error("Gmail API fetch error: %s", exc)
        raise

    return saved_pdfs
