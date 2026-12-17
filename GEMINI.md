# GEMINI.md — Commute & Broadband Claim Agent

## Overview
A privacy-preserving commute & broadband expense automation agent built with Python and Streamlit. It searches Gmail for ride (`Uber`, `Ola`, `Rapido`, `Yatri Sathi`, `inDrive`, `Snap-E Cabs`, `Infu Rides`, etc.) and broadband (`JioFiber`, `Airtel`, `ACT`, `BSNL`, `Hathway`) PDF receipts, extracts amounts, GST splits, and start-to-end routes, renders spending analytics, and exports `.zip` claim packages (receipt PDFs + `.xlsx` + `.csv`).

## Key Modules
- `src/dashboard.py` — Streamlit UI (`PUBLIC_MODE` Login Gate, Gmail Sync, Spending Analytics, Reimbursement Reports, `.zip` package builder).
- `src/gmail_oauth.py` — Google OAuth 2.0 PKCE (`gmail.readonly openid email profile`), Gmail REST API search/download, and `get_google_user_profile()`.
- `src/extractor.py` — Deterministic Rule Engine (including `_extract_route_locations()`), free-tier Cloud LLM fallback (Gemini `x-goog-api-key` header / Groq), local Ollama support, and `apply_guardrails()`.
- `src/fetcher.py` — Commute keyword list, `sanitize_filename()`, SHA-256 hashing, and legacy IMAP support.
- `src/ledger.py` — SQLite persistence (`ClaimLedger`) with parameterized queries and `0600`/`0700` permission hardening.
- `src/reporter.py` — Filtering, deduplication, formula-injection sanitization, and `.csv`/`.xlsx` generation.
- `src/logger.py` — IST-localized audit & module logging.
- `claim.py` — CLI entry point.

## Runtime Modes
- **Local Mode (`PUBLIC_MODE=false`, `./run.sh`)**: Single-user local workspace (`data/claims.db`, `claims/`, `token.json`), supports Gmail Sync, Upload Files, Local Directory, and local Ollama.
- **Public Cloud Mode (`PUBLIC_MODE=true`)**:
  - Dedicated Login Gate; hides `Upload Files`, `Local Directory`, and `Audit Logs`.
  - Per-user isolated workspaces under `data/users/<sha256(email)[:16]>/` with `0700` permissions.
  - Refresh-safe sessions via `@st.cache_resource` keyed by an opaque 256-bit `?sid=` token (cleared on **Log out** / **Disconnect**).
  - Automatic `hybrid` extraction when `GEMINI_API_KEY` or `GROQ_API_KEY` is configured.

## Security Rules
- **Never** commit `.env`, `credentials.json`, `token.json`, `data/`, `claims/`, or `logs/`.
- Pass `GEMINI_API_KEY` via the `x-goog-api-key` header (never URL query parameters).
- Keep `<untrusted_receipt_text>` prompt-injection quarantine, 15 MB / 50-page PDF limits, `sanitize_filename()`, `sanitize_spreadsheet_cell()`, and `html.escape()` on rendered user/summary strings.

## Testing & CI
- Full test suite: `python -m unittest discover -s tests -p "test_*.py" -v`
- Public UI check: `PUBLIC_MODE=true python -c "from streamlit.testing.v1 import AppTest; at = AppTest.from_file('src/dashboard.py', default_timeout=15); at.run(); assert not at.exception"`
- GitHub Actions (`.github/workflows/ci.yml`) runs unit tests, `PUBLIC_MODE` `AppTest`, `pip-audit`, and `gitleaks` on pushes/PRs to `development` and `main`.

## Git Workflow
Always follow this branch sequence when shipping changes:
1. Commit and push to `development`.
2. Checkout `main`, merge `development`, and push `main`.
3. Checkout `development` so the workspace remains on `development`.
