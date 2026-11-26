# Step-by-Step User Guide

This guide walks you through starting **Commute & Broadband Claim Agent**, importing receipts, viewing monthly spending analytics, and exporting HR-ready reimbursement reports.

---

## 1. Prerequisites

- **Python 3.10+** installed and available in your `PATH`.
- *(Optional)* **[Ollama](https://ollama.com/)** if you want local LLM extraction (`qwen2.5:3b`). If you skip Ollama, the built-in **Deterministic Rule Engine** runs completely offline with zero extra downloads.

---

## 2. Launching the App

### Linux / macOS
```bash
chmod +x run.sh
./run.sh
```

### Windows
Double-click **`run.bat`** in the project folder.

Both launchers automatically:
1. Create a Python virtual environment (`venv/`).
2. Install dependencies from `requirements.txt`.
3. Copy `.env.example` to `.env` if `.env` does not exist.
4. Check for Ollama (optional) and offer to skip to the built-in offline rule engine.
5. Start the Streamlit Web Assistant at **`http://localhost:8501`** and open your browser.

> **Prefer the terminal?** Run `./run.sh --cli` (or `python claim.py`) for an interactive menu, `./run.sh --local` to process PDFs in `data/`, or `./run.sh --days 15` to sync the last 15 days from Gmail.

---

## 3. Adding Receipts (*Sync & Ingestion* Tab)

You have three ways to ingest PDF receipts and broadband bills:

1. **Drag & Drop Upload**:
   - Drag one or more PDF files (e.g. Uber, Ola, Rapido, JioFiber, Airtel) into the upload box and click **Process Uploads**.
   - Files up to **15 MB** are accepted.
2. **Local Folder (`data/`)**:
   - Place PDF files inside the `data/` directory and click **Process Local Files**.
3. **Google Workspace Sync (Gmail OAuth 2.0)**:
   - Complete the one-time setup in [GOOGLE_AUTH_GUIDE.md](GOOGLE_AUTH_GUIDE.md) to place `credentials.json` in the project root.
   - Sign in once via Google, pick a date window, and click **Sync Invoices**.

All processed records are automatically deduplicated (by SHA-256 file hash and invoice ID) and saved to `data/claims.db`.

---

## 4. Viewing Monthly Spending (*Spending Analytics* Tab)

- View month-over-month spend charts and provider-wise totals across commute and broadband categories.
- Filter transactions by date range, category, or provider.

---

## 5. Exporting Reports (*Reimbursement Reports* Tab)

1. Choose a **Report Period** (`Current Month`, `Last 15 Days`, `Custom`, etc.).
2. Click **Download Excel Report (.xlsx)** or **Download CSV**.
3. Reports are also written to `claims/` and include two Excel tabs:
   - **Claims**: Itemized receipts with date, provider, invoice ID, GSTIN, taxable amount, CGST/SGST/IGST, and total INR.
   - **Summary**: Totals grouped by category/provider with a bold **TOTAL** row.

---

## 6. Troubleshooting

- **Port 8501 already in use**: Stop any existing Streamlit process or pass `--server.port 8502` to `streamlit run src/dashboard.py`.
- **View logs**: Check `logs/audit.log`, `logs/lifecycle.jsonl`, or run `./run.sh --logs` in the terminal.
- **Test without modifying the database**: Run `python -m src.main --last-days 14 --dry-run`.
