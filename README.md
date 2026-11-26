# Commute & Broadband Claim Agent

A **local-first, privacy-preserving commute & broadband expense automation agent** tailored for Indian ride receipts (`Uber`, `Ola`, `Rapido`, `Yatri Sathi`, `inDrive`, `Snap-E Cabs`, `Traker`, `Infu Rides`, etc.) and broadband/Wi-Fi bills (`JioFiber`, `Airtel Xstream`, `ACT Fibernet`, `BSNL`, `Hathway`, etc.).

It ingests invoices via **Google OAuth 2.0 (Gmail API)**, legacy IMAP, or local storage, extracts structured fields (including **GSTIN** and **CGST / SGST / IGST** tax splits) using a **fast Deterministic Rule Engine** (with optional local Ollama LLM support and anti-hallucination guardrails), persists history in SQLite (`data/claims.db`), visualizes **month-wise personal spending analytics**, tracks **IST-localized lifecycle audit logs**, and exports HR-ready `.csv` and styled `.xlsx` reports.

---

## Documentation

* **[Step-by-Step User Guide](doc/USER_GUIDE.md)** — Beginner-friendly guide on how to start, sync receipts, view monthly spending, and export reports.
* **[Google Auth A-to-Z Setup Guide](doc/GOOGLE_AUTH_GUIDE.md)** — Step-by-step guide to creating `credentials.json` and connecting Gmail OAuth 2.0.
* **[High-Level Design (HLD)](doc/HLD.md)** — System architecture, data flow, and security model.
* **[Low-Level Design (LLD)](doc/LLD.md)** — Module breakdown, database schema, guardrails, and logging internals.

---

## How to Start & Use (Quick 4-Step Walkthrough)

1. **Launch the App**:
   * **Linux / macOS**: Run `./run.sh` (or `./run.sh --cli` for terminal-only mode).
   * **Windows**: Double-click `run.bat`.
   * Your browser opens at `http://localhost:8501`.
2. **Add Receipts** (*Sync & Ingestion* tab):
   * **Upload Files**: Drag & drop PDF receipts (`Uber`, `Ola`, `Rapido`, `JioFiber`, `Airtel`) and click **Process Uploads**.
   * **Local Directory**: Drop PDFs into `data/` and click **Process Local Files**.
   * **Google Workspace Sync**: Sign in once with Google (see [Google Auth Guide](doc/GOOGLE_AUTH_GUIDE.md)), pick a date window, and click **Sync Invoices**.
3. **View Monthly Spending** (*Spending Analytics* tab):
   * Inspect month-over-month spend charts, provider totals, and filter individual rides/bills.
4. **Download Report** (*Reimbursement Reports* tab):
   * Select a **Report Period** (`Current Month`, `Last 15 Days`, `Custom`, etc.) and click **Download Excel Report (.xlsx)**.

> For detailed screenshots-free instructions and troubleshooting, see **[doc/USER_GUIDE.md](doc/USER_GUIDE.md)**.

---

## Table of Contents
1. [Core Features](#core-features)
2. [Supported Providers (Kolkata & Pan-India)](#supported-providers-kolkata--pan-india)
3. [Security Architecture & Guardrails](#security-architecture--guardrails)
4. [High-Level Design (HLD)](#high-level-design-hld)
5. [Low-Level Design (LLD)](#low-level-design-lld)
6. [Automated Testing Suite](#automated-testing-suite)
7. [Setup & Installation](#setup--installation)
8. [Quickstart & Easy Usage](#quickstart--easy-usage)
9. [CLI Usage Reference](#cli-usage-reference)
10. [Automated Scheduling (cron)](#automated-scheduling-cron)
11. [Privacy & Security Hardening](#privacy--security-hardening)

---

## Core Features

- **100% Local Processing & Privacy**: PDF text extraction, SQLite persistence, and analytics run entirely on your machine. Zero receipt text or PII ever leaves your workstation.
- **Deterministic Rule Engine (Default) + Optional Ollama LLM**: Instant, hallucination-free regex/pattern parsing by default, with optional local Ollama (`qwen2.5:3b`) extraction protected by `apply_guardrails()`.
- **Passwordless Google OAuth 2.0 Sync**: Connects to Gmail via `gmail.readonly` with automatic loopback redirect (`localhost:8088`) and manual code fallback—no Gmail passwords needed.
- **Month-Wise Personal Spending Analytics**: Track out-of-pocket commute and broadband spend month-by-month, compare providers (`Rapido`, `Uber`, `Ola`, `JioFiber`), and distinguish GST invoices from passenger tickets—ideal even when employers do not reimburse.
- **Minimalist 4-Tab Web Dashboard**: Theme-adaptive (Light & Dark mode) Streamlit interface featuring **Sync & Ingestion**, **Spending Analytics**, **Reimbursement Reports**, and **Audit Logs** with live progress bars and completion status banners.
- **Pure CLI Mode (No Browser Required)**: Run everything directly from the terminal via `./run.sh --cli`, `./run.sh --local`, `./run.sh --days 15`, or `./run.sh --logs`.
- **IST-Localized Lifecycle & Module Logging**: Tracks `run_id`, `user@source` (`cli` / `web`), duration, and module-level logs (`logs/audit.log`, `logs/lifecycle.jsonl`, `logs/modules/*.log`) in `Asia/Kolkata` (`IST`) by default.
- **Smart De-duplication & Auto-Persistence**: Automatically initializes `data/claims.db` and deduplicates by SHA-256 file hash and invoice ID.
- **Portal-Ready CSV & Excel Export**: Generates `.csv` and dual-tab `.xlsx` reports (*Claims* and *Summary*) with bold TOTAL rows and optional customer account masking.

---

## Supported Providers (Kolkata & Pan-India)

### 1. Commute & Ride-Hailing
| Provider | Coverage & Brands | Status |
| :--- | :--- | :--- |
| **Uber** | Uber Moto, Uber Auto, Uber Go, Premier, XL, Uber Shuttle (Sector V / Rajarhat routes) | **Full Support** |
| **Yatri Sathi** | Yellow Cabs, Blue & White AC Cabs, Autos (ONDC / WBTIDCL backed) | **Full Support** |
| **inDrive** | inDrive Cab, inDrive Auto, inDrive City / Courier (bidding model) | **Full Support** |
| **Ola** | Ola Auto, Ola Bike, Ola Mini, Ola Prime, Rentals | **Full Support** |
| **Rapido** | Rapido Bike Taxi, Rapido Auto, Rapido Cab | **Full Support** |
| **Snap-E Cabs** | Kolkata-based EV fleet (ECORIDE) & Airport kiosks | **Full Support** |
| **Traker (Trekker)** | Shared route utility/shuttle vehicles (Garia, Barasat, Suburban Kolkata) | **Full Support** |
| **Infu Rides** | App-based regional Eastern India rides & rentals | **Full Support** |
| **Mega Cabs / Meru Cabs** | Official prepaid airport counters (CCU) and radio taxi fleets | **Full Support** |
| **BluSmart / Quick Ride** | EV fleet rides and corporate carpooling | **Full Support** |
| **Savaari / MakeMyTrip Cabs**| Outstation rentals and airport transfers | **Full Support** |

### 2. Broadband & Wi-Fi
| Provider | Coverage & Brands | Status |
| :--- | :--- | :--- |
| **JioFiber** | Reliance Jio Infocomm Limited broadband invoices | **Full Support** |
| **Airtel** | Bharti Airtel Limited / Airtel Xstream Fiber bills | **Full Support** |
| **ACT Fibernet** | ACT broadband & Wi-Fi tax invoices | **Full Support** |
| **BSNL** | Bharat Sanchar Nigam Limited FTTH bills | **Full Support** |
| **Hathway** | Hathway Cable & Datacom Wi-Fi statements | **Full Support** |

---

## Security Architecture & Guardrails

The agent incorporates multi-layered safety guardrails:

```
┌────────────────────────────────────────────────────────────────────────┐
│                          INCOMING UNTRUSTED DATA                       │
│             (Uploaded PDFs, IMAP Attachments, Local Files)             │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ 1. INGESTION & PATH GUARDRAIL                                          │
│    • Path traversal sanitization (Path(name).name strips ../ and ..\)  │
│    • Null-byte (\0) and control character stripping                    │
│    • 15 MB file size limit to prevent memory exhaustion & PDF bombs    │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ 2. PROMPT INJECTION GUARDRAIL                                          │
│    • Untrusted text quarantined inside <untrusted_receipt_text> tags   │
│    • Explicit system prompt: instructions in document are passive data │
│    • LLM explicitly prohibited from executing text commands            │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ 3. COGNITIVE & FINANCIAL SANITY GUARDRAIL                              │
│    • Negative values auto-reset to 0.0                                 │
│    • Ceiling limits: Commute <= ₹50,000 | Broadband <= ₹25,000         │
│    • Hallucination check: amount digits must exist in raw PDF text     │
│    • GST arithmetic validation: Taxable + CGST + SGST ≈ Total          │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ 4. PERSISTENCE & PRIVACY GUARDRAIL                                     │
│    • Database (claims.db) locked to POSIX 0600 permissions             │
│    • Broadband account numbers masked with mask_identifier()           │
│    • SQL injection prevention via parameterized queries                │
└────────────────────────────────────────────────────────────────────────┘
```

---

## High-Level Design (HLD)

### System Architecture

```mermaid
flowchart TD
    subgraph Ingestion ["1. Ingestion Layer"]
        A1["Email Server / IMAP<br>(imap.gmail.com)"] -->|fetch_commute_pdfs| B["src/fetcher.py"]
        A2["Google Cloud / Gmail API<br>(OAuth 2.0 Read-Only)"] -->|fetch_gmail_oauth_pdfs| B2["src/gmail_oauth.py"]
        A3["Local Folder<br>(data/*.pdf)"] -->|--local-dir| C["src/main.py"]
        A4["Web Drag & Drop<br>(Streamlit)"] -->|PDF Stream| D_UI["src/dashboard.py"]
        B --> C
        B2 --> D_UI
    end

    subgraph Processing ["2. Processing & Guardrail Layer"]
        C -->|SHA-256 Check| L["src/ledger.py<br>(ClaimLedger)"]
        D_UI -->|SHA-256 Check| L
        L -->|New Document| E["src/extractor.py"]
        E -->|Quarantined XML Prompt| F["Local Ollama LLM<br>(qwen2.5:3b)"]
        F -.->|Offline Fallback| G["Deterministic Rule Engine"]
        F --> H["apply_guardrails()"]
        G --> H
        H -->|Sanity, Anti-Hallucination, GST Check| I["Verified ClaimDocument"]
    end

    subgraph Audit ["3. Audit & Persistence Layer"]
        I --> J["src/reporter.py<br>(filter_and_dedupe_claims)"]
        J -->|Deduplicate by Hash & Invoice ID| J
        J -->|Record Claim| L
        L -->|Persist Audit Trail| K[("SQLite DB<br>data/claims.db")]
    end

    subgraph Presentation ["4. Presentation & Export Layer"]
        J -->|Export Reports| M["claims/<window>/<br>• claim_report.csv<br>• claim_report.xlsx"]
        J -->|Interactive View| D_UI
    end
```

### End-to-End Workflow

1. **Trigger**: Execution is initiated via the Unified Launcher (`python claim.py`), CLI (`python -m src.main`), or Web App (`streamlit run src/dashboard.py`).
2. **Date Window Resolution**: Resolves the target claim window from `--today`, `--last-days N`, `--cycle <name>`, or `--start-date` and `--end-date`.
3. **Ingestion & Fetch**:
   - If local mode, scans `data/*.pdf`.
   - If IMAP mode, searches Gmail via IMAP SSL using sanitized keyword matching and downloads attachments.
   - If Web mode, accepts uploaded files in memory with a 15MB size limit.
4. **Ledger Check (Deduplication)**: Computes SHA-256 digest for each PDF. If the file hash exists in `data/claims.db`, the document is skipped.
5. **Extraction with Guardrails**: Extracts text streams with `pypdf`, builds head-tail excerpts, queries local Ollama (or engages deterministic fallback if offline), and applies hallucination/range guardrails.
6. **Data Normalization**: Cleans canonical provider names, normalizes dates, and validates GSTIN regex format.
7. **Reconciliation & Tax Math Audit**: Checks that $\text{Taxable} + \text{CGST} + \text{SGST} + \text{IGST} \approx \text{Total}$ (within ₹1.00 tolerance).
8. **Storage & Export**:
   - Saves records into `data/claims.db`.
   - Generates dual-tab formatted `.xlsx` and `.csv` files under `claims/`.

---

## Low-Level Design (LLD)

### Module Architecture & Tree

```text
commute-claim-agent/
├── claim.py                     # Unified interactive CLI launcher
├── claim_config.example.json    # Cycle definitions template
├── claim_config.json            # Local user cycle definitions
├── requirements.txt             # Python dependencies
├── README.md                    # Comprehensive documentation
├── .gitignore                   # Git exclusion rules
├── data/
│   ├── claims.db                # SQLite audit ledger
│   └── *.pdf                    # Local receipt storage (optional)
├── claims/
│   └── <start>_to_<end>/        # Output reports directory
│       ├── invoices/            # Downloaded PDFs (IMAP mode)
│       ├── claim_report_*.csv   # Exported CSV report
│       └── claim_report_*.xlsx  # Exported Excel report (Claims + Summary tabs)
├── src/
│   ├── __init__.py
│   ├── main.py                  # CLI entry point & workflow orchestrator
│   ├── fetcher.py               # Read-only IMAP fetcher with path sanitization
│   ├── gmail_oauth.py           # Official Google OAuth 2.0 & Gmail REST API client
│   ├── extractor.py             # pypdf reader + Ollama LLM + guardrails + fallback engine
│   ├── ledger.py                # SQLite persistence, schema migration & permissions
│   ├── reporter.py              # Canonical mapping, deduplication & Excel reporting
│   ├── dashboard.py             # 1-page Streamlit Web Assistant
│   └── logger.py                # Security-hardened file logger
└── tests/
    ├── test_extractor.py        # Extractor & provider parsing tests
    ├── test_reporter.py         # Filtering, deduplication & Excel export tests
    ├── test_ledger.py           # SQLite ledger & duplicate check tests
    ├── test_fetcher.py          # Filename sanitization & path traversal tests
    ├── test_gmail_oauth.py      # Google OAuth configuration & token security tests
    ├── test_guardrails.py       # Prompt injection & financial limits tests
    ├── test_dashboard.py        # Streamlit AppTest headless UI tests
    └── run_sample_check.py      # Manual end-to-end sample check script
```

### Database Schema (ER Diagram)

```mermaid
erDiagram
    CLAIMS {
        INTEGER id PK "Auto-increment ID"
        TEXT file_hash "SHA-256 digest of PDF"
        TEXT invoice_id "Invoice / receipt / bill number"
        TEXT category "commute or broadband"
        TEXT provider "Canonical brand name"
        TEXT claim_date "Date in YYYY-MM-DD"
        TEXT amount_inr "Final paid amount in INR"
        TEXT gstin "15-char Indian GSTIN or '-'"
        TEXT taxable_amount_inr "Base taxable amount (INR)"
        TEXT cgst_inr "Central GST amount (INR)"
        TEXT sgst_inr "State GST amount (INR)"
        TEXT igst_inr "Integrated GST amount (INR)"
        TEXT claim_batch "Batch window tag"
        TEXT source_file "Filename of source PDF"
        TEXT created_at "ISO-8601 insertion timestamp"
    }
```

---

## Automated Testing Suite

The repository includes a comprehensive, dependency-free automated testing suite with **44 automated unit and UI tests**:

```bash
# Run all automated tests
./venv/bin/python -m unittest discover tests -v
```

### Test Coverage Highlights:
- **`test_gmail_oauth.py`**: Tests Google OAuth configuration checks, token permissions (`0600`), code extraction edge cases, local listener lifecycle, and revocation.
- **`test_extractor.py`**: Tests GSTIN normalization, prompt injection tags, broadband parsing, and all 13 Kolkata/Pan-India commute providers.
- **`test_reporter.py`**: Tests provider brand cleanup, category routing, account number masking, date range filtering, and openpyxl Excel output.
- **`test_ledger.py`**: Tests SQLite creation, auto-migration of tax columns, duplicate rejection by hash and invoice ID, and POSIX 0600 permission tightening.
- **`test_fetcher.py`**: Tests path traversal defenses (`../../etc/passwd` $\to$ `passwd`), null-byte stripping, and keyword completeness.
- **`test_guardrails.py`**: Tests prompt injection isolation, negative amount auto-correction, and hallucination warnings.
- **`test_logger.py`**: Tests `LOG_TIMEZONE` (`Asia/Kolkata`) formatting, `RunContextFilter`, and `audit.log` / `lifecycle.jsonl` tracking.
- **`test_dashboard.py`**: Tests Streamlit dashboard headless rendering via `AppTest` and database persistence helpers.

---

## Setup & Installation

### 1. Prerequisites
- Python 3.10+
- [Ollama](https://ollama.com/) (Optional, for LLM mode. Fallback engine operates offline).

### 2. Environment Setup
```bash
# Clone the repository
git clone https://github.com/tamalbarman/commute-claim-agent.git
cd commute-claim-agent

# Create and activate virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. (Optional) Run Local Ollama Model
```bash
ollama pull qwen2.5:3b
ollama serve
```

### 4. Configuration
```bash
# Set up environment variables
cp .env.example .env

# (Optional) Set up custom claim cycles
cp claim_config.example.json claim_config.json
```

Edit `.env` if using Gmail IMAP:
```env
IMAP_HOST=imap.gmail.com
IMAP_USER=your.email@gmail.com
IMAP_APP_PASSWORD=your-16-character-app-password
```

---

## Quickstart & Easy Usage

### 1. One-Click Automated Launchers (Zero Manual Setup)

Everything (virtual environment creation, dependencies, Ollama checks, model detection, server boot, and browser opening) is fully automated:

- **Windows**: Simply double-click **`run.bat`**.
- **Linux / macOS**: Run **`./run.sh`** from your terminal.

#### What Both Scripts Handle Automatically:
1. **Python Detection**: Verifies Python 3.10+ is in your PATH.
2. **Virtual Environment**: Automatically builds `venv` and installs packages from `requirements.txt`.
3. **Ollama Check & Auto-Install**:
   - Detects if Ollama is installed.
   - If missing, prompts to automatically download and install Ollama (or offers to skip and use the built-in offline engine).
   - Starts the Ollama background service if not already running.
4. **Model Detection (`qwen2.5:3b`) & Custom Paths**:
   - Checks if `qwen2.5:3b` is pulled.
   - If not found, gives the user three choices:
     1. Automatically pull `qwen2.5:3b` (~1.9 GB).
     2. Point to a folder path where models are already downloaded (`OLLAMA_MODELS`).
     3. Skip and run with the built-in fast offline rule engine (0 MB download).
5. **Starts Web Assistant & Opens Browser**:
   - Automatically opens your default web browser to `http://localhost:8501`.

---

### 2. Interactive Menu & Pure CLI (No Browser Needed)
Run the interactive menu or bypass the browser completely:
```bash
./run.sh --cli
# or
python claim.py
```
```text
=======================================================
  Reimbursement Claim Assistant & Expense Analytics
=======================================================
  1. Process local receipts in 'data/' folder
  2. Sync last 15 days from Gmail (Google OAuth)
  3. Launch Web Dashboard (Browser)
  4. View Execution History & Audit Logs
  5. Exit
-------------------------------------------------------
```

Or pass flags directly:
```bash
./run.sh --local                 # Process local receipts in data/
./run.sh --days 15               # Fetch last 15 days via Gmail API
./run.sh --logs                  # View recent runs & audit logs in terminal
python claim.py --web            # Launch the Web Dashboard
```

---

### 3. Direct Web Dashboard
Launch the 4-tab web dashboard manually at any time:
```bash
streamlit run src/dashboard.py
```
- **Sync & Ingestion**: Google OAuth 2.0 sync, drag-and-drop PDF upload, or local `data/` scan with live progress bars.
- **Spending Analytics**: Month-over-month bar charts, provider breakdown, and filterable transaction ledger.
- **Reimbursement Reports**: 1-click download of formatted `.xlsx` and `.csv` reports.
- **Audit Logs**: Live run history and module-level log viewer.

---

## CLI Usage Reference

The CLI engine is [src/main.py](src/main.py):

```bash
# Process local PDFs from a directory (no IMAP needed)
python -m src.main --start-date 2026-11-01 --end-date 2026-11-30 --local-dir data

# Check today's invoices via IMAP (ideal for nightly cron)
python -m src.main --today

# Catch up on the last 7 days
python -m src.main --last-days 7

# Process a pre-configured cycle from claim_config.json
python -m src.main --cycle first-half

# Dry run: preview parsed data without modifying SQLite
python -m src.main --last-days 14 --dry-run --mask-account

# Force re-processing of already recorded invoices
python -m src.main --start-date 2026-11-01 --end-date 2026-11-30 --reprocess
```

---

## Automated Scheduling (cron)

For automated hands-off runs on Linux / WSL2:

```cron
SHELL=/bin/bash
PATH=/usr/local/bin:/usr/bin:/bin
TZ=Asia/Kolkata

# Nightly 9:00 PM check: fetch today's invoices
0 21 * * * cd /path/to/commute-claim-agent && ./venv/bin/python -m src.main --today >> logs/nightly.log 2>&1

# Mid-month claim run: 13th at 10:00 AM
0 10 13 * * cd /path/to/commute-claim-agent && ./venv/bin/python -m src.main --cycle first-half >> logs/claims.log 2>&1

# Month-end claim run: 27th at 10:00 AM
0 10 27 * * cd /path/to/commute-claim-agent && ./venv/bin/python -m src.main --cycle second-half >> logs/claims.log 2>&1
```

---

## Privacy & Security Hardening

- **Owner-Only POSIX Permissions**: Restricts permissions on sensitive files (`.env`, `data/claims.db`, and log files) to `0o600` (read/write only by owner) and directories (`data/`, `claims/`, `logs/`) to `0o700`.
- **Credential Safety**: IMAP credentials are read from `.env` or system environment variables and are never committed (enforced by [.gitignore](.gitignore)).
- **Account Number Masking**: Passing `--mask-account` masks customer account numbers in reports (e.g. `29********23`).
- **Dry-Run Mode**: Use `--dry-run` to preview extraction results without writing to `data/claims.db`.
- **Sanitized Filenames**: Attachment filenames are stripped of path traversal markers (`../`), null bytes, and non-printable characters.
