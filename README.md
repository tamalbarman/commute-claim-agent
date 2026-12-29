<div align="center">

<img src="frontend/public/logo.png" alt="CommuteKit" width="320" />

### Expense claims, without the spreadsheets.

A privacy-first, mobile-friendly web app that connects to Gmail, finds your ride & broadband receipts, extracts GST splits and trip routes automatically, and exports audit-ready `.zip` reimbursement packages in seconds.

**Built for Kolkata's daily commute & broadband ecosystem — Uber, Ola, Yatri Sathi, Rapido, inDrive, Snap-E, JioFiber & Airtel Xstream.**

![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Vite-2563EB?style=flat-square&logo=react&logoColor=white)
![Tailwind](https://img.shields.io/badge/UI-Tailwind%20CSS-0EA5E9?style=flat-square&logo=tailwindcss&logoColor=white)
![OAuth 2.0](https://img.shields.io/badge/Auth-Google%20OAuth%202.0%20PKCE-111827?style=flat-square&logo=google&logoColor=white)
![Docker](https://img.shields.io/badge/Deploy-Render%20%2B%20Vercel%20(%E2%82%B90%2Fmo)-4F46E5?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-10B981?style=flat-square)

</div>

---

## Screenshots

<p align="center">
  <img src="doc/screenshots/overview.png" alt="CommuteKit Overview Dashboard" width="100%" />
</p>

<p align="center">
  <img src="doc/screenshots/insights.png" alt="CommuteKit Spend Analysis & Insights" width="49%" />
  <img src="doc/screenshots/activity.png" alt="CommuteKit Activity Feed & Review Queue" width="49%" />
</p>

*(Personal route addresses and ride IDs are blurred for privacy.)*

---

## Why CommuteKit?

Every month, employees waste hours digging through Gmail for Uber invoices, downloading broadband bills, squinting at CGST/SGST splits, and pasting rows into Excel — only to miss a receipt or double-claim a ride.

**CommuteKit automates the entire workflow in one click:**
- Connects securely with **read-only Google OAuth 2.0 (PKCE)**.
- Scans Gmail PDF attachments **and** email-body / official receipt links.
- Extracts **amounts, dates, GSTIN, CGST/SGST/IGST splits, ride times, and pickup → drop routes**.
- Deduplicates automatically using SHA-256 file hashes & invoice IDs.
- Bundles selected **PDFs + formatted Excel (`.xlsx`) + CSV** into a single ready-to-submit `.zip`.

---

## Supported Providers (Kolkata Focus)

| Category | Supported Out of the Box |
|---|---|
| **Commute & Rides** | **Uber** · **Ola** · **Yatri Sathi** · **Rapido** · **inDrive** · **Snap-E Cabs** |
| **Broadband & Wi-Fi** | **JioFiber** · **Airtel Xstream** |

*(Broadband scanning is intentionally restricted to **JioFiber** and **Airtel** right now; additional providers are added one by one after verifying their official sender domains to protect user privacy.)*

---

## Product Highlights

- **Ultra-Clean Fintech UI**: Inspired by Mercury & Revolut — bold tabular balances, smooth Trend/Bars toggle, merchant share donut chart, and month-grouped activity feeds.
- **Mobile-First & Responsive**: Designed for phones first with a fixed bottom navigation bar, tappable receipt cards (zero horizontal table scrolling), and slide-up bottom sheets — while scaling seamlessly to tablets and desktops.
- **Smart Hybrid Extraction**: Fast deterministic regex/rule engine runs first; optional free-tier Cloud LLM fallback (**Gemini** or **Groq**) or local **Ollama** handles messy edge cases automatically.
- **Human-in-the-Loop Controls**: Built-in **Review Queue** for receipts needing a quick check, inline quick-edit, **Undo delete**, and a **30-day Recycle Bin** — automation does the heavy lifting while you stay in control.
- **Branded A4 Insights PDF & Deep Filters**: Generate ReportLab spend-analysis statements, filter by date range, financial year, category, merchant, pickup/drop route, **Up / Down** trip direction, office days, or late-night rides.
- **Selective Bulk Export**: Check individual receipts, see your live selected ₹ total in the floating dock, and download a clean `.zip`, `.xlsx`, or `.csv`.
- **PWA-Ready & Feedback-Friendly**: Installable web app manifest, live PDF preview, and privacy-safe one-click diagnostics + feedback form.
- **Two Runtime Modes**:
  - **Public Cloud Mode (`PUBLIC_MODE=true`)**: Google Sign-In landing gate, isolated per-user workspaces, `HttpOnly` session cookies, uploads & audit logs hidden.
  - **Local Studio Mode (`PUBLIC_MODE=false`)**: Single-user workspace with direct drag-and-drop PDF/TXT uploads and optional local Ollama support.

> **Early Access (Personal Project):** CommuteKit is a free, open-source (MIT) personal project currently in **Google OAuth Testing mode** (up to 100 test users). Use a **personal Gmail** account to sign in once added to the allowlist, or self-host locally with `PUBLIC_MODE=false`. Share bugs or ideas via the [feedback form](https://forms.gle/d2hCgZcstk3bTDwL7).

---

## Architecture

```mermaid
flowchart LR
    U["User Browser<br/>(Phone / Tablet / Desktop)"] --> FE["React + Vite + Tailwind UI<br/>(Vercel — Free)"]
    FE -- "REST + HttpOnly Cookie" --> API["FastAPI Backend<br/>(Render Docker — Free)"]
    API --> SVC["Shared Service Layer<br/>src/service.py"]
    SVC --> GO["Google OAuth 2.0 PKCE<br/>& Gmail REST API"]
    SVC --> EXT["Hybrid Extractor<br/>Rules + Gemini / Groq / Ollama"]
    SVC --> DB["Isolated SQLite Ledger<br/>SHA-256 Dedupe"]
    SVC --> EXP["Report & ZIP Builder<br/>PDFs + XLSX + CSV"]
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, Recharts, Lucide Icons |
| **Backend** | Python 3.12, FastAPI, Uvicorn, Pydantic |
| **Extraction** | `pypdf`, Deterministic Rule Engine, Gemini / Groq (optional), Ollama (local) |
| **Data & Reports** | SQLite (parameterized queries), `pandas`, `openpyxl`, `zipfile` |
| **Auth & Security** | Google OAuth 2.0 PKCE (`gmail.readonly`), `HttpOnly` session cookies, SHA-256 dedupe |
| **Hosting (₹0/mo)** | Vercel (Frontend CDN) + Render (Docker Web Service) |
| **CI / Security** | GitHub Actions, `pip-audit`, `gitleaks`, Vite production build check |

---

## Security & Privacy by Design

- **Read-only Gmail scope** — CommuteKit can never send, edit, or delete your emails.
- **Strict sender-domain allowlist** — Gmail sync queries and header checks only inspect emails whose actual `From:` address (ignoring display names) matches an allowlisted provider domain (`uber.com`, `olacabs.com`, `rapido.bike`, `jio.com`, `airtel.in`, etc.).
- **No password storage** — Authentication uses Google OAuth 2.0 with PKCE (`S256`) and CSRF `state` validation.
- **Prompt-injection quarantine** — Untrusted receipt text is wrapped inside `<untrusted_receipt_text>` delimiters before any LLM call.
- **Header-only API keys** — `GEMINI_API_KEY` is passed via `x-goog-api-key` header (never URL query strings).
- **Hard limits & sanitization** — 15 MB / 50-page PDF caps, strict redirect allowlisting, parameterized SQLite queries, `sanitize_filename()`, and spreadsheet formula-injection protection.
- **Per-user isolation** — In `PUBLIC_MODE=true`, each signed-in user gets an isolated `0700` workspace keyed by `sha256(email)[:16]`.

---

## Quick Start (Local Development)

### Prerequisites
- Python 3.11+ (tested on 3.12)
- Node.js 18+ & npm
- A Google Cloud OAuth 2.0 **Web application** client (for Gmail sync)

### 1. Clone & configure environment
```bash
git clone https://github.com/tamalbarman/commute-claim-agent.git
cd commute-claim-agent
cp .env.example .env
```

Set these key values in `.env`:
```env
PUBLIC_MODE=false
GOOGLE_CLIENT_ID=your-web-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-web-client-secret
FRONTEND_URL=http://localhost:5173
OAUTH_REDIRECT_URI=http://localhost:8000/api/auth/callback
# Optional: enables Hybrid LLM fallback
GEMINI_API_KEY=
```

In **Google Cloud Console → APIs & Services → Credentials → Authorized redirect URIs**, add:
```
http://localhost:8000/api/auth/callback
```

### 2. Start the FastAPI backend (Terminal 1)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn src.api:app --reload --port 8000
```
- Health check: `http://localhost:8000/api/health`
- Interactive Swagger docs: `http://localhost:8000/api/docs`

### 3. Start the React frontend (Terminal 2)
```bash
cd frontend
npm install
npm run dev
```
Open **`http://localhost:5173`** (Vite proxies `/api` → `http://localhost:8000` automatically).

---

## Free Cloud Deployment (₹0/month)

| Service | Platform | Config File |
|---|---|---|
| **Backend API** | [Render](https://render.com) (Free Docker Web Service) | `render.yaml` + `Dockerfile` |
| **Frontend UI** | [Vercel](https://vercel.com) (Free Hobby) | `frontend/vercel.json` |

1. **Deploy API on Render**: Create a Blueprint from your repo → set `PUBLIC_MODE=true`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OAUTH_REDIRECT_URI=https://<your-api>.onrender.com/api/auth/callback`, and optional `GEMINI_API_KEY`.
2. **Deploy UI on Vercel**: Set Root Directory to `frontend`, Build Command to `npm run build`, Output Directory to `dist`, and add `VITE_API_URL=https://<your-api>.onrender.com`.
3. **Wire Redirects**: Set `FRONTEND_URL=https://<your-app>.vercel.app` on Render and add `https://<your-api>.onrender.com/api/auth/callback` to Google Cloud Console's **Authorized redirect URIs**.

> **Free-tier note:** Render's free tier sleeps after 15 min idle and has an ephemeral filesystem (users can tap **Sync Gmail** anytime to rebuild history, or you can connect a free Turso/Neon/Supabase database for permanent persistence).

---

## Repository Structure

```text
commute-claim-agent/
├── frontend/                   # React + Vite + Tailwind CSS UI
│   ├── src/
│   │   ├── components/
│   │   │   ├── BrandLogo.tsx   # Official Kolkata provider logos
│   │   │   ├── LoginGate.tsx   # Landing page & Google Sign-In gate
│   │   │   ├── ReceiptDrawer.tsx # Receipt tax/route detail drawer & bottom sheet
│   │   │   └── SyncModal.tsx   # Gmail sync modal with quick date presets
│   │   ├── App.tsx             # Responsive fintech dashboard shell
│   │   ├── api.ts              # Typed REST API client
│   │   └── types.ts            # Shared TypeScript interfaces
│   └── vercel.json             # SPA routing config for Vercel
├── src/                        # FastAPI backend & core Python engine
│   ├── api.py                  # REST API, OAuth PKCE sessions, export endpoints
│   ├── service.py              # UI-agnostic ingestion, analytics & workspace service
│   ├── extractor.py            # Rule engine + Gemini / Groq / Ollama fallback
│   ├── gmail_oauth.py          # Google OAuth 2.0 & Gmail REST fetcher
│   ├── ledger.py               # Parameterized SQLite persistence
│   ├── reporter.py             # Filtering, deduplication, CSV/XLSX generation
│   ├── emailer.py              # ZIP claim bundler & SMTP summary emailer
│   ├── fetcher.py              # Keyword catalog, filename sanitization, IMAP
│   └── logger.py               # IST-localized structured & audit logging
├── tests/                      # Unit, security & FastAPI smoke tests
├── Dockerfile                  # Production FastAPI container
├── render.yaml                 # One-click Render Blueprint
├── requirements.txt            # Backend Python dependencies
└── .github/workflows/ci.yml    # Tests, API boot check, pip-audit, frontend build, gitleaks
```

---

## Running Checks & Tests

```bash
# Backend unit & API smoke tests
python -m unittest discover -s tests -p "test_*.py" -v

# Frontend type-check & production build
cd frontend && npm run build
```

---

## Local MCP Server (Optional)

Connect AI tools like **Claude Desktop**, **Cursor**, **VS Code Copilot**, or **Antigravity** to your **local** CommuteKit workspace via the Model Context Protocol (`stdio`):

```bash
pip install mcp
python -m src.mcp_server
```

Available tools:
- `list_claims` — filter commute & broadband receipts by date, category, provider, route, or search term
- `get_spend_summary` — total spend, GST split, provider share, and top route corridors
- `export_claim_report` — build `.zip`, `.xlsx`, or `.csv` reports into local `data/exports/`

*(Example MCP client config:)*
```json
{
  "mcpServers": {
    "commutekit": {
      "command": "python",
      "args": ["-m", "src.mcp_server"],
      "cwd": "/path/to/commute-claim-agent"
    }
  }
}
```

> **Security note:** `src/mcp_server.py` is strictly for local single-user mode (`PUBLIC_MODE=false`) and refuses to start when `PUBLIC_MODE=true`. No destructive delete tools are exposed.

---

## License & Creator

Built as a personal open-source project by [Tamal Barman](https://www.linkedin.com/in/tammalbarman/) and released under the [MIT License](LICENSE). Feel free to fork, adapt, and reference it for your own automation projects.
