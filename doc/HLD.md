# High-Level Design (HLD)

## 1. Purpose & Design Principles

**Commute & Broadband Claim Agent** is a local-first expense extraction and reporting tool designed for Indian commute receipts and broadband/Wi-Fi bills:

- **Privacy-First**: PDF parsing, SQLite storage, and analytics run locally. No receipt text leaves your machine.
- **Deterministic by Default**: A fast rule-based parser handles extraction offline without external dependencies; local Ollama (`qwen2.5:3b`) is optional.
- **Defense in Depth**: Untrusted PDFs and email attachments pass through path sanitization, size/page caps, prompt-injection quarantine tags, and financial sanity/hallucination guardrails.

---

## 2. System Architecture

```mermaid
flowchart TD
    subgraph Ingestion ["1. Ingestion Layer"]
        A1["Gmail API (OAuth 2.0 Read-Only)"] --> B2["src/gmail_oauth.py"]
        A2["IMAP SSL"] --> B1["src/fetcher.py"]
        A3["Local Folder (data/*.pdf)"] --> C["src/main.py"]
        A4["Web Drag & Drop"] --> D["src/dashboard.py"]
        B1 --> C
        B2 --> C
        B2 --> D
    end

    subgraph Processing ["2. Processing & Guardrail Layer"]
        C --> L["src/ledger.py (SHA-256 Dedupe)"]
        D --> L
        L --> E["src/extractor.py"]
        E --> G["Deterministic Rule Engine / Optional Ollama"]
        G --> H["apply_guardrails()"]
    end

    subgraph Persistence ["3. Persistence & Reporting Layer"]
        H --> R["src/reporter.py"]
        R --> DB[("data/claims.db")]
        R --> OUT["claims/*.csv & *.xlsx"]
        R --> D
    end
```

---

## 3. End-to-End Data Flow

1. **Ingestion**: Receipts enter via Gmail OAuth 2.0 (`src/gmail_oauth.py`), IMAP (`src/fetcher.py`), local `data/` scan (`src/main.py`), or Streamlit upload (`src/dashboard.py`).
2. **Deduplication**: `src/ledger.py` computes each PDF's SHA-256 hash and checks `data/claims.db` before extraction.
3. **Extraction & Guardrails**: `src/extractor.py` reads PDF text (`pypdf`, max 15 MB / 50 pages), extracts structured fields into `ClaimDocument`, and runs `apply_guardrails()` to enforce non-negative amounts, ceiling limits, digit-presence anti-hallucination checks, and GST math validation.
4. **Normalization & Export**: `src/reporter.py` canonicalizes provider names, deduplicates by hash and invoice ID, optionally masks account IDs (`--mask-account`), neutralizes spreadsheet formula injection, and writes `.csv` and dual-tab `.xlsx` reports.
5. **Audit Logging**: `src/logger.py` records run lifecycles (`logs/lifecycle.jsonl`), audit events (`logs/audit.log`), and per-module logs (`logs/modules/*.log`) in the configured timezone (`LOG_TIMEZONE`, default `Asia/Kolkata`).
