# Low-Level Design (LLD)

## 1. Module Breakdown

| File | Responsibility |
| :--- | :--- |
| `claim.py` | Unified interactive CLI menu and quick-flag launcher (`--web`, `--local`, `--days`, `--logs`, `--test-imap`). |
| `src/main.py` | CLI orchestrator, `.env` and `claim_config.json` loader, date window resolver (`--today`, `--last-days`, `--cycle`, `--start-date`/`--end-date`), and pipeline runner. |
| `src/gmail_oauth.py` | Google OAuth 2.0 client (PKCE + `state` verification, loopback server on `localhost:8088`, manual code fallback, token refresh/revocation) and Gmail REST API PDF fetcher. |
| `src/fetcher.py` | Legacy read-only IMAP SSL fetcher, `COMMUTE_KEYWORDS` query list, `sanitize_filename()`, and `sha256_file()`. |
| `src/extractor.py` | `read_pdf_text()` (15 MB / 50-page cap), `ClaimDocument` Pydantic model, `normalize_gstin()`, quarantined XML prompt builder, local Ollama client, deterministic rule-based parser, and `apply_guardrails()`. |
| `src/ledger.py` | `ClaimLedger` SQLite wrapper (`data/claims.db`), automatic schema migration, duplicate checks (`is_already_recorded()`), and POSIX `0600`/`0700` permission hardening (`tighten_permissions()`). |
| `src/reporter.py` | Canonical provider/category mapping, `mask_identifier()`, `filter_and_dedupe_claims()`, formula-injection sanitization, and `.csv` / dual-tab `.xlsx` (`Claims` + `Summary`) export. |
| `src/dashboard.py` | 4-tab Streamlit UI (*Sync & Ingestion*, *Spending Analytics*, *Reimbursement Reports*, *Audit Logs*). |
| `src/logger.py` | Timezone-aware logger (`LOG_TIMEZONE`, default `Asia/Kolkata`), `RunContextFilter`, `logs/audit.log`, `logs/lifecycle.jsonl`, and `logs/modules/*.log`. |

---

## 2. Database Schema (`data/claims.db`)

Table: `claims`

| Column | Type | Notes |
| :--- | :--- | :--- |
| `id` | `INTEGER` | Primary key (`AUTOINCREMENT`) |
| `file_hash` | `TEXT NOT NULL` | SHA-256 digest of source PDF |
| `invoice_id` | `TEXT` | Normalized invoice / receipt number |
| `category` | `TEXT NOT NULL` | `commute` or `broadband` |
| `provider` | `TEXT NOT NULL` | Canonical provider name |
| `claim_date` | `TEXT NOT NULL` | `YYYY-MM-DD` |
| `amount_inr` | `TEXT NOT NULL` | Final paid amount (Decimal string) |
| `gstin` | `TEXT` | 15-char Indian GSTIN or `"-"` |
| `taxable_amount_inr` | `TEXT` | Base taxable amount |
| `cgst_inr` | `TEXT` | Central GST amount |
| `sgst_inr` | `TEXT` | State GST amount |
| `igst_inr` | `TEXT` | Integrated GST amount |
| `claim_batch` | `TEXT NOT NULL` | Batch window tag |
| `source_file` | `TEXT NOT NULL` | Sanitized source PDF filename |
| `created_at` | `TEXT NOT NULL` | ISO-8601 insertion timestamp |

---

## 3. Security & Guardrails Summary

- **Path & Filename Safety**: `sanitize_filename()` strips directory traversal (`../`), null bytes, and non-printable characters.
- **Resource Caps**: PDFs exceeding `MAX_PDF_BYTES` (15 MB) or `MAX_PDF_PAGES` (50 pages) are rejected.
- **Prompt Injection Defense**: Extracted text is wrapped in `<untrusted_receipt_text>` tags with system instructions treating document content as passive data.
- **Financial & Anti-Hallucination Checks**: `apply_guardrails()` resets negative values to `0.0`, caps amounts (Commute ≤ ₹50,000, Broadband ≤ ₹25,000), verifies extracted amount digits appear in raw PDF text, and checks GST arithmetic within ₹1.00 tolerance.
- **Spreadsheet Safety**: Report cells are sanitized against CSV/Excel formula injection.
- **File Permissions**: Sensitive files (`.env`, `credentials.json`, `token.json`, `data/claims.db`, logs) are restricted to `0o600`, and `data/`, `claims/`, `logs/` to `0o700` on POSIX systems.
