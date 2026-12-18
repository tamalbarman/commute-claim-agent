from __future__ import annotations

import hashlib
import html as html_lib
import io
import os
import secrets
import sys
import tempfile
import time
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
from pypdf import PdfReader
import streamlit as st

from src.emailer import build_claim_zip_bytes
from src.extractor import (
    ClaimDocument,
    apply_guardrails,
    check_cloud_llm_status,
    check_ollama_status,
    fallback_rule_based_parse,
    parse_document_text,
    smart_hybrid_parse,
)
from src.gmail_oauth import (
    build_authorization_url,
    exchange_code_for_token,
    fetch_gmail_oauth_pdfs,
    get_google_user_email,
    get_google_user_profile,
    get_oauth_last_status,
    is_authenticated as is_google_authenticated,
    is_oauth_configured,
    revoke_oauth_access,
    start_local_oauth_listener,
)
from src.ledger import (
    ClaimLedger,
    file_sha256,
    load_historical_claims_from_db,
    save_items_to_ledger,
    tighten_permissions,
)
from src.logger import (
    current_local_datetime,
    end_lifecycle_run,
    get_recent_lifecycle_runs,
    read_module_log,
    start_lifecycle_run,
)
from src.reporter import (
    assign_trip_directions,
    filter_and_dedupe_claims,
    filter_claims_by_route,
    filter_claims_by_schedule_type,
    write_claim_reports,
)

def _load_env_file() -> None:
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

    # Also bridge Streamlit Cloud Secrets into os.environ when present
    try:
        for k, v in st.secrets.items():
            if isinstance(v, (str, int, float, bool)):
                os.environ.setdefault(str(k), str(v))
    except Exception:
        pass


_load_env_file()

PUBLIC_MODE = os.getenv("PUBLIC_MODE", "false").strip().lower() in ("1", "true", "yes")
OAUTH_REDIRECT_URI = os.getenv("OAUTH_REDIRECT_URI", "").strip() or "http://localhost:8088"

# Server-wide PKCE verifier cache (persists across Streamlit reruns & OAuth redirect tabs)
@st.cache_resource
def _get_pkce_cache() -> dict[str, tuple[float, str]]:
    return {}


# Server-wide opaque session store so browser refresh (F5) keeps the user signed in
@st.cache_resource
def _get_auth_session_store() -> dict[str, dict]:
    return {}


def _save_auth_session(token_store: dict) -> str | None:
    token_data = token_store.get("google_oauth_token")
    if not token_data:
        return None
    store = _get_auth_session_store()
    now = time.time()
    expired = [k for k, v in store.items() if now - v.get("ts", 0) > 86400]
    for k in expired:
        store.pop(k, None)
    sid = token_store.get("_auth_sid") or secrets.token_urlsafe(32)
    store[sid] = {
        "ts": now,
        "google_oauth_token": token_data,
        "google_user_profile": token_store.get("google_user_profile"),
        "google_user_email": token_store.get("google_user_email"),
    }
    token_store["_auth_sid"] = sid
    return sid


def _restore_auth_session(sid: str | None, token_store: dict) -> bool:
    if not sid:
        return False
    entry = _get_auth_session_store().get(sid)
    if not entry or (time.time() - entry.get("ts", 0) > 86400):
        _get_auth_session_store().pop(sid, None)
        return False
    token_store["_auth_sid"] = sid
    token_store["google_oauth_token"] = entry["google_oauth_token"]
    if entry.get("google_user_profile"):
        token_store["google_user_profile"] = entry["google_user_profile"]
    if entry.get("google_user_email"):
        token_store["google_user_email"] = entry["google_user_email"]
    return True


def _destroy_auth_session(token_store: dict | None) -> None:
    if token_store is not None:
        sid = token_store.pop("_auth_sid", None)
        if sid:
            _get_auth_session_store().pop(sid, None)
        token_store.pop("google_oauth_token", None)
        token_store.pop("google_user_email", None)
        token_store.pop("google_user_profile", None)


def _cache_pkce_state(state: str, code_verifier: str) -> None:
    cache = _get_pkce_cache()
    now = time.time()
    expired = [k for k, (ts, _) in cache.items() if now - ts > 600]
    for k in expired:
        cache.pop(k, None)
    if len(cache) >= 500:
        oldest_key = min(cache, key=lambda k: cache[k][0])
        cache.pop(oldest_key, None)
    cache[state] = (now, code_verifier)


def _pop_pkce_verifier(state: str | None) -> str | None:
    if not state:
        return None
    entry = _get_pkce_cache().pop(state, None)
    if not entry:
        return None
    ts, verifier = entry
    return verifier if (time.time() - ts <= 600) else None


if PUBLIC_MODE:
    if "_session_tmpdir" not in st.session_state:
        st.session_state._session_tmpdir = tempfile.TemporaryDirectory(prefix="claim_session_")
    _session_root = Path(st.session_state._session_tmpdir.name)
    DB_PATH = _session_root / "claims.db"
    DATA_DIR = _session_root / "data"
    OUTPUT_DIR = _session_root / "claims"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    OAUTH_TOKEN_STORE: dict | None = st.session_state
else:
    DB_PATH = PROJECT_ROOT / "data" / "claims.db"
    DATA_DIR = PROJECT_ROOT / "data"
    OUTPUT_DIR = PROJECT_ROOT / "claims"
    OAUTH_TOKEN_STORE = None

st.set_page_config(
    page_title="Reimbursement Claim Assistant",
    layout="wide",
    initial_sidebar_state="auto",
)

# Minimalist design system (Theme-adaptive for both Light & Dark / Black themes)
st.markdown(
    """
    <style>
    /* Global Typography & Spacing - inherit theme colors */
    html, body, [class*="css"] {
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    }
    [data-testid="stAppViewContainer"],
    [data-testid="stMain"],
    [data-testid="stMainBlockContainer"] {
        max-width: 100% !important;
        overflow-x: hidden !important;
        box-sizing: border-box !important;
    }
    [data-testid="stVegaLiteChart"],
    [data-testid="stArrowVegaLiteChart"],
    [data-testid="stDataFrame"] {
        max-width: 100% !important;
        overflow-x: auto !important;
    }
    .subdued-box, .metric-card {
        max-width: 100% !important;
        box-sizing: border-box !important;
        overflow-wrap: anywhere;
    }
    .main .block-container {
        padding-top: 2rem;
        padding-bottom: 3rem;
        max-width: 1200px;
    }

    /* Fluid Animation Keyframes */
    @keyframes tabFadeIn {
        from {
            opacity: 0;
            transform: translateY(6px);
        }
        to {
            opacity: 1;
            transform: translateY(0);
        }
    }
    @keyframes subtlePop {
        from {
            opacity: 0;
            transform: scale(0.99);
        }
        to {
            opacity: 1;
            transform: scale(1);
        }
    }

    /* Tab switching animation */
    [data-baseweb="tab-panel"] {
        animation: tabFadeIn 0.25s cubic-bezier(0.16, 1, 0.3, 1) forwards;
    }

    /* Minimalist Metric Cards - Adaptive, Color-Accented & Animated */
    .metric-card {
        background: var(--secondary-background-color, rgba(128, 128, 128, 0.06));
        border: 1px solid rgba(128, 128, 128, 0.18);
        border-top: 3px solid #3b82f6;
        border-radius: 12px;
        padding: 18px 20px;
        margin-bottom: 10px;
        transition: transform 0.22s cubic-bezier(0.16, 1, 0.3, 1),
                    border-color 0.22s ease,
                    box-shadow 0.22s ease;
        will-change: transform, box-shadow;
    }
    .metric-card.accent-indigo { border-top-color: #6366f1; }
    .metric-card.accent-blue { border-top-color: #0ea5e9; }
    .metric-card.accent-violet { border-top-color: #8b5cf6; }
    .metric-card.accent-emerald { border-top-color: #10b981; }
    .metric-card:hover {
        transform: translateY(-3px);
        border-color: rgba(99, 102, 241, 0.4);
        box-shadow: 0 10px 24px rgba(15, 23, 42, 0.08);
    }
    .metric-header {
        font-size: 11px;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--text-color, inherit);
        opacity: 0.65;
        margin-bottom: 6px;
    }
    .metric-val {
        font-size: 26px;
        font-weight: 600;
        letter-spacing: -0.02em;
        color: var(--text-color, inherit);
        line-height: 1.2;
    }
    .metric-sub {
        font-size: 12px;
        color: var(--text-color, inherit);
        opacity: 0.65;
        margin-top: 6px;
    }

    /* Status indicators */
    .status-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-size: 12px;
        font-weight: 500;
        padding: 4px 10px;
        border-radius: 9999px;
        transition: all 0.2s ease;
    }
    .status-badge.online {
        background: rgba(34, 197, 94, 0.12);
        color: #22c55e;
        border: 1px solid rgba(34, 197, 94, 0.3);
    }
    .status-badge.offline {
        background: rgba(148, 163, 184, 0.12);
        color: var(--text-color, inherit);
        opacity: 0.75;
        border: 1px solid rgba(148, 163, 184, 0.25);
    }
    .status-dot {
        width: 6px;
        height: 6px;
        border-radius: 50%;
        display: inline-block;
    }
    .status-dot.online {
        background: #16a34a;
    }
    .status-dot.offline {
        background: #94a3b8;
    }

    /* Clean Minimalist Tabs (Silky transitions) */
    .stTabs [data-baseweb="tab-highlight"] {
        display: none !important;
    }
    .stTabs [data-baseweb="tab-border"] {
        display: none !important;
    }
    .stTabs [data-baseweb="tab-list"] {
        border-bottom: 1px solid rgba(128, 128, 128, 0.15);
        gap: 6px;
        margin-bottom: 1.2rem;
    }
    .stTabs [data-baseweb="tab"] {
        font-size: 14px;
        font-weight: 500;
        color: var(--text-color, inherit) !important;
        opacity: 0.65;
        padding: 8px 16px;
        border-radius: 6px;
        border: none !important;
        background: transparent !important;
        transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1) !important;
        cursor: pointer;
    }
    .stTabs [data-baseweb="tab"]:hover {
        opacity: 0.95;
        background: rgba(128, 128, 128, 0.08) !important;
        transform: translateY(-0.5px);
    }
    .stTabs [aria-selected="true"] {
        color: var(--text-color, inherit) !important;
        opacity: 1 !important;
        font-weight: 600;
        background: rgba(128, 128, 128, 0.14) !important;
        border: none !important;
        transform: none !important;
    }

    /* Tactile Button Micro-interactions */
    .stButton > button,
    button[data-testid="baseButton-primary"],
    button[data-testid="baseButton-secondary"],
    .stDownloadButton > button,
    a[data-testid="stLinkButton"] {
        transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1) !important;
        border-radius: 8px !important;
        font-weight: 500 !important;
    }
    button[data-testid="baseButton-primary"],
    .stDownloadButton > button[kind="primary"],
    a[data-testid="stLinkButton"][kind="primary"] {
        background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%) !important;
        border: none !important;
        box-shadow: 0 4px 14px rgba(37, 99, 235, 0.25) !important;
    }
    .stButton > button:hover,
    button[data-testid="baseButton-primary"]:hover,
    button[data-testid="baseButton-secondary"]:hover,
    .stDownloadButton > button:hover,
    a[data-testid="stLinkButton"]:hover {
        transform: translateY(-1.5px);
        box-shadow: 0 6px 16px rgba(37, 99, 235, 0.18) !important;
    }
    .stButton > button:active,
    button[data-testid="baseButton-primary"]:active,
    button[data-testid="baseButton-secondary"]:active,
    .stDownloadButton > button:active {
        transform: translateY(0px);
        box-shadow: none !important;
    }

    /* Smooth Chart & Dataframe Transitions */
    [data-testid="stArrowVegaLiteChart"],
    [data-testid="stDataFrame"],
    [data-testid="stTable"] {
        animation: tabFadeIn 0.28s cubic-bezier(0.16, 1, 0.3, 1) forwards;
    }

    /* Subdued Info Box - Adaptive to theme + Hero & Step Cards */
    .subdued-box {
        background: var(--secondary-background-color, rgba(128, 128, 128, 0.06));
        border: 1px solid rgba(128, 128, 128, 0.18);
        border-radius: 12px;
        padding: 18px 20px;
        margin-bottom: 16px;
        transition: border-color 0.2s ease, box-shadow 0.2s ease;
    }
    .subdued-box:hover {
        border-color: rgba(99, 102, 241, 0.35);
    }
    .hero-card {
        background: linear-gradient(135deg, rgba(37, 99, 235, 0.08) 0%, rgba(99, 102, 241, 0.06) 100%);
        border: 1px solid rgba(99, 102, 241, 0.25);
        border-radius: 14px;
        padding: 24px;
        margin-bottom: 16px;
    }
    .pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: 12px;
    }
    .provider-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-size: 12px;
        font-weight: 600;
        padding: 5px 11px 5px 6px;
        border-radius: 9999px;
        background: var(--secondary-background-color, rgba(99, 102, 241, 0.10));
        border: 1px solid rgba(99, 102, 241, 0.28);
        color: var(--text-color, inherit);
        transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
        animation: subtlePop 0.35s ease backwards;
    }
    .provider-pill:hover {
        transform: translateY(-2px);
        box-shadow: 0 4px 12px rgba(59, 130, 246, 0.16);
        border-color: rgba(59, 130, 246, 0.55);
    }
    .provider-icon {
        width: 20px;
        height: 20px;
        border-radius: 50%;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        font-size: 10px;
        font-weight: 800;
        color: #ffffff;
        flex-shrink: 0;
    }
    @keyframes workingShimmer {
        0% { background-position: 200% 0; }
        100% { background-position: -200% 0; }
    }
    .working-bar {
        height: 4px;
        width: 100%;
        border-radius: 9999px;
        margin: 14px 0 6px 0;
        background: linear-gradient(90deg, rgba(59,130,246,0.18) 0%, #3b82f6 35%, #6366f1 50%, #3b82f6 65%, rgba(59,130,246,0.18) 100%);
        background-size: 200% 100%;
        animation: workingShimmer 2.4s linear infinite;
    }
    .upcoming-card {
        background: var(--secondary-background-color, rgba(128, 128, 128, 0.04));
        border: 1px dashed rgba(99, 102, 241, 0.32);
        border-radius: 12px;
        padding: 14px 16px;
        margin-top: 14px;
        font-size: 13px;
    }
    .step-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
        gap: 10px;
        margin-bottom: 16px;
    }
    .step-card {
        background: var(--secondary-background-color, rgba(128, 128, 128, 0.05));
        border: 1px solid rgba(128, 128, 128, 0.16);
        border-radius: 10px;
        padding: 12px 14px;
        font-size: 13px;
    }
    .step-num {
        display: inline-block;
        font-size: 11px;
        font-weight: 700;
        color: #4f46e5;
        background: rgba(79, 70, 229, 0.12);
        border-radius: 9999px;
        padding: 2px 8px;
        margin-bottom: 4px;
    }
    .subdued-box-title {
        font-weight: 600;
        font-size: 13.5px;
        color: var(--text-color, inherit);
        margin-bottom: 4px;
    }
    .subdued-box-desc {
        font-size: 13px;
        color: var(--text-color, inherit);
        opacity: 0.75;
        line-height: 1.5;
    }

    /* Tablet (iPad) & Mobile (iPhone) Responsive Layout for Streamlit 1.68+ */
    @media (max-width: 1024px) {
        [data-testid="stMainBlockContainer"] {
            padding: 1.25rem 1rem 2rem 1rem !important;
            max-width: 100% !important;
        }
        [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
            gap: 0.75rem !important;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            min-width: 0 !important;
            flex: 1 1 46% !important;
            width: auto !important;
        }
        .stTabs [data-baseweb="tab-list"] {
            overflow-x: auto;
            flex-wrap: nowrap;
            -webkit-overflow-scrolling: touch;
        }
        .stTabs [data-baseweb="tab"] {
            font-size: 13px;
            padding: 8px 12px;
            white-space: nowrap;
        }
    }
    @media (max-width: 768px) {
        [data-testid="stMainBlockContainer"] {
            padding: 0.75rem 0.65rem 2rem 0.65rem !important;
        }
        h1 {
            font-size: clamp(1.4rem, 5vw, 1.9rem) !important;
            line-height: 1.2 !important;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            flex: 1 1 100% !important;
            width: 100% !important;
        }
        .hero-card {
            padding: 16px 14px !important;
            border-radius: 12px !important;
        }
        .step-grid {
            grid-template-columns: 1fr !important;
            gap: 8px !important;
        }
        .pill-row {
            gap: 5px !important;
        }
        .provider-pill {
            font-size: 11px !important;
            padding: 4px 9px 4px 5px !important;
        }
        .metric-card,
        [data-testid="stMetric"] {
            padding: 10px 12px !important;
        }
        .metric-val,
        [data-testid="stMetricValue"] {
            font-size: 20px !important;
        }
        input, select, textarea, [data-baseweb="select"] {
            font-size: 16px !important;
        }
        .stButton > button,
        .stDownloadButton > button,
        a[data-testid="stLinkButton"] {
            width: 100% !important;
            min-height: 44px !important;
        }
        [data-testid="stDataFrame"],
        [data-testid="stDataEditor"] {
            -webkit-overflow-scrolling: touch !important;
        }
    }
    @media (max-width: 480px) {
        [data-testid="stMainBlockContainer"] {
            padding: 0.6rem 0.5rem 1.75rem 0.5rem !important;
        }
        .stTabs [data-baseweb="tab"] {
            font-size: 12px !important;
            padding: 7px 10px !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Initialize Session State
if "processed_items" not in st.session_state:
    st.session_state.processed_items = []
if "last_run_summary" not in st.session_state:
    st.session_state.last_run_summary = None

# Handle Google OAuth web redirect callback (?code=...&state=...) in PUBLIC_MODE
if PUBLIC_MODE and "code" in st.query_params:
    _cb_code = st.query_params.get("code")
    _cb_state = st.query_params.get("state")
    _verifier = _pop_pkce_verifier(_cb_state)
    _new_sid: str | None = None
    if not _verifier:
        st.session_state._oauth_flash = (
            False,
            "Invalid or expired OAuth state. Please click 'Sign in with Google' again.",
        )
    elif _cb_code:
        _ok, _msg = exchange_code_for_token(
            _cb_code,
            redirect_uri=OAUTH_REDIRECT_URI,
            token_store=OAUTH_TOKEN_STORE,
            code_verifier=_verifier,
        )
        st.session_state._oauth_flash = (_ok, _msg)
        if _ok and OAUTH_TOKEN_STORE is not None:
            get_google_user_profile(token_store=OAUTH_TOKEN_STORE)
            _new_sid = _save_auth_session(OAUTH_TOKEN_STORE)
    st.query_params.clear()
    if _new_sid:
        st.query_params["sid"] = _new_sid
    st.rerun()

# Restore session across browser refresh (F5) via opaque ?sid= token
if PUBLIC_MODE and OAUTH_TOKEN_STORE is not None and not OAUTH_TOKEN_STORE.get("google_oauth_token"):
    _q_sid = st.query_params.get("sid")
    if _q_sid and not _restore_auth_session(_q_sid, OAUTH_TOKEN_STORE):
        st.query_params.clear()

# In PUBLIC_MODE, route each signed-in user to their own persistent isolated workspace
# so they pick up right where they left off across logouts and logins.
CURRENT_USER_EMAIL: str | None = None
CURRENT_USER_PROFILE: dict | None = None
IS_AUTHENTICATED = is_google_authenticated(token_store=OAUTH_TOKEN_STORE)
if PUBLIC_MODE and IS_AUTHENTICATED:
    CURRENT_USER_PROFILE = get_google_user_profile(token_store=OAUTH_TOKEN_STORE)
    CURRENT_USER_EMAIL = CURRENT_USER_PROFILE.get("email") if CURRENT_USER_PROFILE else get_google_user_email(token_store=OAUTH_TOKEN_STORE)
    if CURRENT_USER_EMAIL:
        _user_hash = hashlib.sha256(CURRENT_USER_EMAIL.encode("utf-8")).hexdigest()[:16]
        _user_root = PROJECT_ROOT / "data" / "users" / _user_hash
        DB_PATH = _user_root / "claims.db"
        DATA_DIR = _user_root / "data"
        OUTPUT_DIR = _user_root / "claims"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        tighten_permissions(_user_root, is_dir=True)
        tighten_permissions(DATA_DIR, is_dir=True)
        tighten_permissions(OUTPUT_DIR, is_dir=True)

# Ensure SQLite ledger exists for the active workspace
if not DB_PATH.exists():
    ClaimLedger(DB_PATH).close()


def extract_from_pdf_stream(
    stream: io.BytesIO | Path,
    filename: str,
    engine_mode: str = "rule",
) -> ClaimDocument:
    """Extracts text and runs parsing on any PDF file, text receipt, or in-memory upload."""
    if filename.lower().endswith(".txt"):
        if isinstance(stream, Path):
            doc_text = stream.read_text(encoding="utf-8", errors="ignore").strip()
        else:
            raw = stream.read()
            doc_text = raw.decode("utf-8", errors="ignore").strip() if isinstance(raw, bytes) else str(raw).strip()
    else:
        if isinstance(stream, Path):
            reader = PdfReader(str(stream))
        else:
            reader = PdfReader(stream)
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
        doc_text = "\n\n".join(t for t in pages if t).strip()
    if not doc_text:
        return ClaimDocument(provider="Unknown", amount_inr=0.0)

    if engine_mode == "rule":
        doc = fallback_rule_based_parse(doc_text, filename=filename)
        return apply_guardrails(doc, doc_text, filename=filename)
    if engine_mode == "hybrid":
        return smart_hybrid_parse(doc_text, filename=filename)
    return parse_document_text(doc_text, filename=filename)


def run_ingestion_pipeline(
    source_label: str,
    run_action: str,
    engine_mode: str,
    file_paths: list[Path] | None = None,
    uploaded_files: list | None = None,
    fetch_fn=None,
    category_filter: str = "all",
) -> None:
    """Runs ingestion with live step-by-step progress, completion status, and persistent state."""
    run_ctx = start_lifecycle_run(action=run_action, source="web")
    started_at = time.perf_counter()
    engine_label = {
        "rule": "Deterministic Rule Engine",
        "hybrid": "Smart Hybrid (Rules + LLM Fallback)",
        "ollama": "Ollama Local LLM",
    }.get(engine_mode, "Deterministic Rule Engine")

    # Build quick lookup cache of already-verified claims in SQLite (skip re-parsing / LLM!)
    cached_by_hash = {
        item["file_hash"]: item
        for item in load_historical_claims_from_db(DB_PATH)
        if item.get("file_hash")
    }

    with st.status(f"Running: {source_label}...", expanded=True) as status_box:
        try:
            docs_to_parse: list[tuple[str, io.BytesIO | Path, str]] = []

            if fetch_fn is not None:
                st.write("Connecting to Gmail API and downloading PDF / email receipts...")
                fetched_paths = fetch_fn()
                st.write(f"Downloaded {len(fetched_paths)} receipt(s). Starting extraction...")
                for p in fetched_paths:
                    docs_to_parse.append((p.name, p, file_sha256(p)))
            elif file_paths is not None:
                st.write(f"Scanning {len(file_paths)} local PDF file(s)...")
                for p in file_paths:
                    docs_to_parse.append((p.name, p, file_sha256(p)))
            elif uploaded_files is not None:
                st.write(f"Reading {len(uploaded_files)} uploaded PDF file(s)...")
                for up_file in uploaded_files:
                    raw_bytes = up_file.read()
                    if len(raw_bytes) > 15 * 1024 * 1024:
                        st.warning(f"Skipped `{up_file.name}` (exceeds 15MB limit).")
                        continue
                    digest = hashlib.sha256(raw_bytes).hexdigest()
                    docs_to_parse.append((up_file.name, io.BytesIO(raw_bytes), digest))

            total_docs = len(docs_to_parse)
            parsed_list: list[dict] = []

            if total_docs > 0:
                progress_bar = st.progress(0.0, text=f"Preparing {total_docs} file(s) using {engine_label}...")
                cache_hits = 0
                for idx, (fname, stream_or_path, digest) in enumerate(docs_to_parse, start=1):
                    if digest in cached_by_hash:
                        cached = dict(cached_by_hash[digest])
                        # Re-extract commute receipts if route locations or ride timing weren't captured previously
                        if not (cached.get("category") == "commute" and (not cached.get("pickup") or not cached.get("ride_time"))):
                            cache_hits += 1
                            progress_bar.progress(
                                idx / total_docs,
                                text=f"Cached {idx}/{total_docs}: {fname}",
                            )
                            cached["source_file"] = fname
                            parsed_list.append(cached)
                            continue

                    progress_bar.progress(
                        idx / total_docs,
                        text=f"Parsing {idx}/{total_docs}: {fname}",
                    )
                    doc = extract_from_pdf_stream(stream_or_path, filename=fname, engine_mode=engine_mode)
                    record = doc.model_dump()
                    record["source_file"] = fname
                    record["file_hash"] = digest
                    parsed_list.append(record)
                if cache_hits:
                    st.write(f"Skipped re-extraction for {cache_hits} already-verified file(s) from database cache.")
                progress_bar.progress(1.0, text=f"Completed {total_docs}/{total_docs} file(s).")
            else:
                st.write("No matching PDF receipts found for this selection.")

            if category_filter in ("commute", "broadband") and parsed_list:
                parsed_list = [
                    r for r in parsed_list
                    if str(r.get("category", "")).lower() == category_filter
                ]

            elapsed = round(time.perf_counter() - started_at, 2)
            total_inr = float(sum((r.get("amount_inr", 0.0) for r in parsed_list)))

            saved_to_db = 0
            if parsed_list:
                saved_to_db = save_items_to_ledger(
                    parsed_list,
                    batch_name=f"web_{date.today().isoformat()}",
                    db_path=DB_PATH,
                )
                st.write(f"Database updated: {saved_to_db} new record(s) saved to `data/claims.db`.")

            st.session_state.processed_items = parsed_list
            st.session_state.last_run_summary = {
                "source": source_label,
                "count": len(parsed_list),
                "saved_count": saved_to_db,
                "total_inr": total_inr,
                "duration": elapsed,
                "engine": engine_label,
                "completed_at": current_local_datetime().strftime("%H:%M:%S %Z"),
            }

            end_lifecycle_run(
                run_ctx,
                status="SUCCESS",
                items_count=len(parsed_list),
                total_amount_inr=total_inr,
            )

            status_box.update(
                label=f"Done: {len(parsed_list)} receipt(s) processed in {elapsed}s",
                state="complete",
                expanded=False,
            )
            st.toast(f"Done: {len(parsed_list)} receipt(s) processed in {elapsed}s")

        except PermissionError as exc:
            end_lifecycle_run(run_ctx, status="FAILED", details=str(exc))
            status_box.update(label="Stopped: Authorization required", state="error", expanded=True)
            st.warning(str(exc))
        except Exception as exc:
            end_lifecycle_run(run_ctx, status="FAILED", details=str(exc))
            status_box.update(label=f"Failed: {exc}", state="error", expanded=True)
            st.error(f"Processing error: {exc}")


# ==========================================
# Sidebar: Engine & Services
# ==========================================
with st.sidebar:
    cloud_status = check_cloud_llm_status()
    if PUBLIC_MODE:
        st.markdown("### Assistant Info")
        if cloud_status["online"]:
            selected_engine = "hybrid"
            st.caption(f"Extraction: Smart AI-Assisted (`{cloud_status['provider']}`)")
        else:
            selected_engine = "rule"
            st.caption("Extraction: Instant Rule Engine")
    else:
        st.markdown("### Settings")
        st.markdown("**Extraction Engine**")
        eng_status = check_ollama_status()
        engine_choice = st.radio(
            "Parser Selection:",
            [
                "Deterministic Rule Engine (Recommended)",
                "Smart Hybrid (Rules + LLM Fallback)",
                "Cloud / Local LLM",
            ],
            index=0,
            help=(
                "Rule Engine is instant and 100% deterministic. "
                "Smart Hybrid runs instant rules first and only calls the LLM if a receipt is unknown. "
                "Cloud / Local LLM runs AI (Gemini/Groq free tier or local Ollama) on every uncached receipt."
            ),
            label_visibility="collapsed",
        )
        if "Smart Hybrid" in engine_choice:
            selected_engine = "hybrid"
        elif "LLM" in engine_choice:
            selected_engine = "ollama"
        else:
            selected_engine = "rule"

        if selected_engine in ("ollama", "hybrid"):
            if cloud_status["online"]:
                st.caption(f"Status: Cloud LLM Ready ({cloud_status['provider']}: `{cloud_status['model']}`)")
            elif eng_status["available"] and eng_status["has_model"]:
                st.caption(f"Status: Local Ollama Active (`{eng_status['model']}`)")
            elif eng_status["available"]:
                st.caption(f"Warning: Local model `{eng_status['model']}` not found.")
            else:
                st.caption("Status: No LLM active (Rule Engine fallback active)")
        else:
            st.caption("Status: Deterministic Rule Engine Active")

    st.markdown("---")
    st.markdown("**Supported Services**")
    st.caption(
        "Commute: Uber, Rapido, Ola, Yatri Sathi, inDrive, Snap-E, Infu Rides\n\n"
        "Broadband: JioFiber, Airtel Xstream, ACT Fibernet, BSNL, Hathway"
    )
    if PUBLIC_MODE:
        st.markdown("---")
        if CURRENT_USER_PROFILE:
            st.markdown(f"**{CURRENT_USER_PROFILE.get('name', 'User')}**")
            st.caption(f"`{CURRENT_USER_PROFILE.get('email', '')}`")
        elif CURRENT_USER_EMAIL:
            st.caption(f"Signed in as: `{CURRENT_USER_EMAIL}`")
        st.caption("Privacy: Your synced receipts and analytics are isolated to your Google account.")

# ==========================================
# Production Login Gate (PUBLIC_MODE when not signed in)
# ==========================================
if PUBLIC_MODE and not IS_AUTHENTICATED:
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"], [data-testid="collapsedControl"] { display: none !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    _, col_center, _ = st.columns([1, 2.8, 1])
    with col_center:
        if "_oauth_flash" in st.session_state:
            _f_ok, _f_msg = st.session_state.pop("_oauth_flash")
            if _f_ok:
                st.success(_f_msg)
            else:
                st.error(_f_msg)

        st.markdown(
            """
            <div style="text-align:center; margin-bottom: 4px;">
                <span class="status-badge online">
                    <span class="status-dot online"></span>100% Free · Read-Only Gmail · India &amp; Global Ready
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.title("Reimbursement Claim Assistant")
        st.caption("Turn Uber, Ola, Rapido, Yatri Sathi & Wi-Fi receipts into audit-ready .zip claim packages in seconds.")
        st.markdown(
            """
            <div class="hero-card">
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 14px;">
                    <div class="step-card" style="margin:0;">
                        <strong>Auto-Discover Receipts</strong><br>
                        <span style="opacity:0.8; font-size:12.5px;">Syncs Gmail PDF attachments &amp; link-based ride receipts automatically.</span>
                    </div>
                    <div class="step-card" style="margin:0;">
                        <strong>Route, Time &amp; Up/Down</strong><br>
                        <span style="opacity:0.8; font-size:12.5px;">Filter by <em>From / To</em>, <em>Up / Down</em> trips, Mon–Fri Office Days, or Late-Night (&ge; 8 PM).</span>
                    </div>
                    <div class="step-card" style="margin:0;">
                        <strong>India &amp; Global Tax Ready</strong><br>
                        <span style="opacity:0.8; font-size:12.5px;">Extracts GSTIN, CGST/SGST/IGST splits &amp; supports FY (Apr–Mar) cycles.</span>
                    </div>
                    <div class="step-card" style="margin:0;">
                        <strong>Selective .zip Export</strong><br>
                        <span style="opacity:0.8; font-size:12.5px;">Pick exact rides &amp; download organized PDFs + styled Excel &amp; CSV reports.</span>
                    </div>
                </div>
                <div style="font-size: 11.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; opacity: 0.65; margin-top: 6px;">
                    Supported Commute &amp; Broadband Providers
                </div>
                <div class="pill-row">
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#09091A"/><path d="M7 7v6a5 5 0 0 0 10 0V7h-2.6v6a2.4 2.4 0 0 1-4.8 0V7H7z" fill="#FFFFFF"/></svg>
                        Uber
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#111827"/><circle cx="12" cy="12" r="6.5" fill="none" stroke="#A3E635" stroke-width="3"/><circle cx="12" cy="12" r="2.2" fill="#FFFFFF"/></svg>
                        Ola
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#FACC15"/><path d="M6 14.5a6 6 0 0 1 12 0H6z" fill="#111827"/><path d="M12 8.5l4 3.5h-4V8.5z" fill="#FEF08A"/><rect x="8" y="15.5" width="8" height="2" rx="1" fill="#111827"/></svg>
                        Rapido
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#1D4ED8"/><path d="M5.5 13.5l2-4.5h9l2 4.5v4h-2v-1.5h-9v1.5h-2v-4z" fill="#FACC15"/><circle cx="8" cy="14" r="1.1" fill="#1E293B"/><circle cx="16" cy="14" r="1.1" fill="#1E293B"/></svg>
                        Yatri Sathi
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#16A34A"/><path d="M12 5.5a4.5 4.5 0 0 0-4.5 4.5c0 3.3 4.5 8.5 4.5 8.5s4.5-5.2 4.5-8.5A4.5 4.5 0 0 0 12 5.5zm0 6.2a1.7 1.7 0 1 1 0-3.4 1.7 1.7 0 0 1 0 3.4z" fill="#FFFFFF"/></svg>
                        inDrive
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#059669"/><path d="M13.2 4.5L7.5 13h4.2l-1 6.5 5.8-8.5h-4.2l.9-6.5z" fill="#ECFDF5"/></svg>
                        Snap-E
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="#0F3CC9"/><path d="M8.5 15.5c2-2 5-2 7 0M6.5 12.5c3.2-3.2 7.8-3.2 11 0M11 17.5a1 1 0 1 0 2 0 1 1 0 0 0-2 0z" fill="none" stroke="#FFFFFF" stroke-width="1.8" stroke-linecap="round"/></svg>
                        JioFiber
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#DC2626"/><path d="M16.5 14.5c0 2.5-2.2 4-4.8 4-2.5 0-4.2-1.4-4.2-3.6 0-3.4 4-6.4 6.5-8.9 1.5 1.8 2.5 5.2 2.5 8.5z" fill="#FFFFFF"/><circle cx="12" cy="14.5" r="1.6" fill="#DC2626"/></svg>
                        Airtel
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#EA580C"/><path d="M12 5.5l5.5 12h-2.6l-1.1-2.6H10.2L9.1 17.5H6.5L12 5.5zm0 4.2l-1.1 2.8h2.2L12 9.7z" fill="#FFFFFF"/></svg>
                        ACT
                    </span>
                    <span class="provider-pill">
                        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#0284C7"/><circle cx="12" cy="12" r="6" fill="none" stroke="#FFFFFF" stroke-width="1.6"/><ellipse cx="12" cy="12" rx="2.8" ry="6" fill="none" stroke="#FFFFFF" stroke-width="1.4"/><line x1="6" y1="12" x2="18" y2="12" stroke="#FFFFFF" stroke-width="1.4"/></svg>
                        BSNL
                    </span>
                </div>
                <div class="working-bar" title="Automated sync, extraction, and export pipeline"></div>
                <div style="font-size: 11.5px; opacity: 0.72; text-align: center;">
                    <span class="status-dot online" style="margin-right: 5px;"></span>
                    Live Pipeline: Gmail Sync &rarr; Route, Time &amp; GST Extraction &rarr; Selective .zip Export
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if not is_oauth_configured():
            st.warning("Google OAuth is not configured on this server yet. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in App Secrets.")
        else:
            _pkce_tmp: dict = {}
            auth_url = build_authorization_url(redirect_uri=OAUTH_REDIRECT_URI, pkce_store=_pkce_tmp)
            _cache_pkce_state(_pkce_tmp["oauth_state"], _pkce_tmp["oauth_code_verifier"])
            st.link_button("Sign in with Google", auth_url, type="primary", use_container_width=True)

        st.markdown(
            """
            <div class="step-grid" style="margin-top: 14px;">
                <div class="step-card">
                    <span class="step-num">CORPORATE HR</span><br>
                    <strong>Office &amp; Late-Night Claims</strong><br>
                    <span style="opacity:0.78;">Filter Mon–Fri office commutes, late-night cabs (&ge; 8 PM), and Up/Down trips.</span>
                </div>
                <div class="step-card">
                    <span class="step-num">FREELANCERS &amp; CA</span><br>
                    <strong>FY (Apr–Mar) &amp; GST Packs</strong><br>
                    <span style="opacity:0.78;">Export annual or monthly travel &amp; Wi-Fi summaries with GSTIN splits.</span>
                </div>
                <div class="step-card">
                    <span class="step-num">PERSONAL</span><br>
                    <strong>Monthly Spend Insights</strong><br>
                    <span style="opacity:0.78;">Track Uber, Ola, Rapido, Yatri Sathi &amp; broadband costs in one place.</span>
                </div>
            </div>
            <div class="upcoming-card">
                <div style="font-weight: 600; margin-bottom: 6px;">Upcoming Features</div>
                <div style="opacity: 0.85; line-height: 1.5;">
                    • <strong>Scheduled Route Email Summaries:</strong> Automated Daily/Weekly/Monthly route summaries with <code>.zip</code> attachments.<br>
                    • <strong>Metro, Rail, Fuel &amp; FASTag:</strong> Parsers for Kolkata Metro, DMRC, IRCTC/UTS, FASTag, and fuel bills.<br>
                    • <strong>Photo Receipt OCR &amp; HRMS Presets:</strong> Camera receipt scanning and Zoho Expense / Keka / Darwinbox templates.
                </div>
            </div>
            <div style="text-align: center; opacity: 0.65; font-size: 12px; margin-top: 12px;">
                Read-only Gmail access (<code>gmail.readonly</code>) · Zero passwords · Log out anytime
            </div>
            """,
            unsafe_allow_html=True,
        )
    st.stop()

# ==========================================
# Top Header
# ==========================================
c_title, c_badge, c_logout = st.columns([4, 2, 1])
with c_title:
    st.title("Reimbursement Claim Assistant")
    st.caption("Receipt synchronization, spending analytics, and HR reimbursement packages.")
with c_badge:
    st.write("")
    if IS_AUTHENTICATED:
        if CURRENT_USER_PROFILE:
            _u_name = html_lib.escape(CURRENT_USER_PROFILE.get("name", "User"))
            _u_email = html_lib.escape(CURRENT_USER_PROFILE.get("email", ""))
            st.markdown(
                f'<div style="padding-top: 2px;">'
                f'<span class="status-badge online"><span class="status-dot online"></span>{_u_name}</span>'
                f'<div style="font-size: 11px; opacity: 0.65; margin-top: 2px; overflow-wrap: anywhere;">{_u_email}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
        else:
            _badge_text = html_lib.escape(CURRENT_USER_EMAIL or "Google Connected")
            st.markdown(
                f'<div style="padding-top: 6px;">'
                f'<span class="status-badge online"><span class="status-dot online"></span>{_badge_text}</span>'
                f'</div>',
                unsafe_allow_html=True,
            )
    else:
        st.markdown(
            '<div style="padding-top: 10px;">'
            '<span class="status-badge offline"><span class="status-dot offline"></span>Offline Mode</span>'
            '</div>',
            unsafe_allow_html=True,
        )
with c_logout:
    st.write("")
    if IS_AUTHENTICATED and PUBLIC_MODE and st.button("Log out", key="btn_top_logout"):
        _destroy_auth_session(OAUTH_TOKEN_STORE)
        st.session_state.processed_items = []
        st.session_state.last_run_summary = None
        st.query_params.clear()
        st.rerun()

# ==========================================
# Navigation Tabs
# ==========================================
if PUBLIC_MODE:
    tab_sync, tab_analytics, tab_reports = st.tabs(
        [
            "Sync & Ingestion",
            "Spending Analytics",
            "Reimbursement Reports",
        ]
    )
    tab_logs = None
else:
    tab_sync, tab_analytics, tab_reports, tab_logs = st.tabs(
        [
            "Sync & Ingestion",
            "Spending Analytics",
            "Reimbursement Reports",
            "Audit Logs",
        ]
    )

# ----------------------------------------------------
# TAB 1: Sync & Ingestion
# ----------------------------------------------------
with tab_sync:
    if PUBLIC_MODE:
        st.markdown(
            """
            <div class="step-grid">
                <div class="step-card">
                    <span class="step-num">STEP 1</span><br>
                    <strong>Choose Window &amp; Type</strong><br>
                    <span style="opacity:0.75;">Pick 15/30 days &amp; Rides or Wi-Fi</span>
                </div>
                <div class="step-card">
                    <span class="step-num">STEP 2</span><br>
                    <strong>Sync Invoices</strong><br>
                    <span style="opacity:0.75;">Auto-extracts fares, GST &amp; routes</span>
                </div>
                <div class="step-card">
                    <span class="step-num">STEP 3</span><br>
                    <strong>Download .zip Package</strong><br>
                    <span style="opacity:0.75;">PDFs + Excel ready for HR</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown("#### Google Workspace Sync")
        st.caption("Sign in with Google to sync and parse your commute & broadband receipts.")
        in_sub_google = st.container()
        in_sub_upload = None
        in_sub_local = None
    else:
        st.markdown("#### Ingestion Source")
        st.caption("Select a source to discover and parse your receipts. All files process locally.")
        in_sub_google, in_sub_upload, in_sub_local = st.tabs(
            [
                "Google Workspace Sync",
                "Upload Files",
                "Local Directory",
            ]
        )

    # 1. Google Workspace Sync
    with in_sub_google:
        if "_oauth_flash" in st.session_state:
            _f_ok, _f_msg = st.session_state.pop("_oauth_flash")
            if _f_ok:
                st.success(_f_msg)
            else:
                st.error(_f_msg)

        if not is_oauth_configured():
            st.markdown(
                """
                <div class="subdued-box">
                    <div class="subdued-box-title">Google OAuth Setup Required</div>
                    <div class="subdued-box-desc">
                        To enable direct Gmail synchronization, place your Google Cloud <code>credentials.json</code>
                        in the project root directory, or set <code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code> in <code>.env</code>.
                        <br><br>
                        1. Visit Google Cloud Console Credentials.<br>
                        2. Enable the Gmail API (free, zero billing required).<br>
                        3. Create a Desktop OAuth Client ID and save the JSON file.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        elif not is_google_authenticated(token_store=OAUTH_TOKEN_STORE):
            if PUBLIC_MODE:
                _pkce_tmp: dict = {}
                auth_url = build_authorization_url(redirect_uri=OAUTH_REDIRECT_URI, pkce_store=_pkce_tmp)
                _cache_pkce_state(_pkce_tmp["oauth_state"], _pkce_tmp["oauth_code_verifier"])
                _storage_note = "• Ephemeral Session: Tokens & receipts stay only in your browser session"
            else:
                start_local_oauth_listener(port=8088)
                auth_url = build_authorization_url(redirect_uri="http://localhost:8088")
                _storage_note = "• Local Storage: Tokens stored in local token.json"

            col_auth_left, col_auth_right = st.columns([3, 2])
            with col_auth_left:
                st.markdown(
                    f"""
                    <div class="subdued-box">
                        <div class="subdued-box-title">Connect Google Account</div>
                        <div class="subdued-box-desc">
                            Authorize read-only access to query receipt attachments in your inbox.
                            {"Tokens and receipts are isolated to your current session." if PUBLIC_MODE else "Credentials and tokens are encrypted locally on this machine."}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                st.link_button("Sign in with Google", auth_url, type="primary")
                if not PUBLIC_MODE:
                    if st.button("Check Connection Status", key="btn_check_oauth"):
                        if is_google_authenticated(token_store=OAUTH_TOKEN_STORE):
                            st.success("Google Account successfully connected.")
                            st.rerun()
                        else:
                            last_st = get_oauth_last_status()
                            if last_st and not last_st[0]:
                                st.error(last_st[1])
                            else:
                                st.info("Waiting for approval in browser. Complete sign-in and click Check Connection Status.")

            with col_auth_right:
                st.markdown(
                    f"""
                    <div class="subdued-box">
                        <div class="subdued-box-title">Security & Scope</div>
                        <div class="subdued-box-desc">
                            {_storage_note}<br>
                            • Read-Only: Scope restricted to gmail.readonly<br>
                            • Targeted: Queries PDF invoices from ride and utility providers<br>
                            • Zero Passwords: Pure OAuth 2.0 PKCE flow
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            if not PUBLIC_MODE:
                with st.expander("Manual Authorization Code Fallback"):
                    manual_in = st.text_input("Paste callback URL or code:", placeholder="http://localhost:8088/?code=4/0A...")
                    if st.button("Submit Code"):
                        if manual_in.strip():
                            ok, msg = exchange_code_for_token(manual_in.strip())
                            if ok:
                                st.success(msg)
                                st.rerun()
                            else:
                                st.error(msg)
        else:
            # Connected State
            st.markdown(
                """
                <div class="subdued-box">
                    <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px;">
                        <div>
                            <div class="subdued-box-title">Google Account: Connected</div>
                            <div class="subdued-box-desc">Ready to query inbox for commute receipts and broadband bills.</div>
                        </div>
                        <span class="status-badge online"><span class="status-dot online"></span>Active</span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            c_win, c_type, c_act, c_disc = st.columns([2, 1.6, 1, 1])
            with c_win:
                oa_preset = st.selectbox(
                    "Search Window:",
                    [
                        f"Current Month ({date.today().strftime('%B %Y')})",
                        "Last 15 Days",
                        "Last 30 Days",
                        "Last 60 Days",
                        "Today Only",
                    ],
                    key="oa_preset_win",
                )
            with c_type:
                oa_type = st.selectbox(
                    "Receipt Type:",
                    [
                        "All (Rides & Wi-Fi)",
                        "Rides / Commute Only",
                        "Broadband / Wi-Fi Only",
                    ],
                    key="oa_type_filter",
                )
                if "Rides" in oa_type:
                    sync_cat_filter = "commute"
                elif "Broadband" in oa_type:
                    sync_cat_filter = "broadband"
                else:
                    sync_cat_filter = "all"
            with c_act:
                st.write("")
                st.write("")
                btn_sync_gmail = st.button("Sync Invoices", type="primary", key="btn_sync_gmail")
            with c_disc:
                st.write("")
                st.write("")
                if st.button("Disconnect", key="btn_disc_oauth"):
                    revoke_oauth_access(token_store=OAUTH_TOKEN_STORE)
                    _destroy_auth_session(OAUTH_TOKEN_STORE)
                    st.query_params.clear()
                    st.info("Google Account disconnected.")
                    st.rerun()

            if btn_sync_gmail:
                now_dt = datetime.now()
                if "Current Month" in oa_preset:
                    start_fetch = datetime(now_dt.year, now_dt.month, 1)
                elif "Last 15 Days" in oa_preset:
                    start_fetch = now_dt - timedelta(days=15)
                elif "Last 30 Days" in oa_preset:
                    start_fetch = now_dt - timedelta(days=30)
                elif "Last 60 Days" in oa_preset:
                    start_fetch = now_dt - timedelta(days=60)
                else:
                    start_fetch = datetime(now_dt.year, now_dt.month, now_dt.day)

                invoices_sync_dir = OUTPUT_DIR / f"sync_oauth_{date.today().isoformat()}" / "invoices"
                run_ingestion_pipeline(
                    source_label=f"Gmail Sync ({oa_preset} · {oa_type})",
                    run_action=f"WEB_GMAIL_SYNC_{oa_preset.replace(' ', '_')}",
                    engine_mode=selected_engine,
                    category_filter=sync_cat_filter,
                    fetch_fn=lambda: fetch_gmail_oauth_pdfs(
                        start_date=start_fetch,
                        end_date=now_dt,
                        out_dir=invoices_sync_dir,
                        token_store=OAUTH_TOKEN_STORE,
                        category_filter=sync_cat_filter,
                    ),
                )

    # 2. Upload Files (local mode only)
    if in_sub_upload is not None:
        with in_sub_upload:
            uploaded_files = st.file_uploader(
                "Select receipt PDFs to parse:",
                type=["pdf"],
                accept_multiple_files=True,
                key="uploader_drop",
                label_visibility="collapsed",
            )
            if uploaded_files:
                if st.button("Process Uploads", type="primary"):
                    run_ingestion_pipeline(
                        source_label=f"Uploaded Files ({len(uploaded_files)})",
                        run_action=f"WEB_UPLOAD_{len(uploaded_files)}_FILES",
                        engine_mode=selected_engine,
                        uploaded_files=uploaded_files,
                    )

    # 3. Local Directory (local mode only)
    if in_sub_local is not None:
        with in_sub_local:
            local_pdfs = sorted(DATA_DIR.glob("*.pdf"))
            st.write(f"Found {len(local_pdfs)} PDF files in local `{DATA_DIR.name}/` folder.")
            if st.button("Process Local Files", type="primary" if local_pdfs else "secondary"):
                run_ingestion_pipeline(
                    source_label=f"Local Directory ({len(local_pdfs)} files)",
                    run_action="WEB_SCAN_LOCAL_DATA",
                    engine_mode=selected_engine,
                    file_paths=local_pdfs,
                )

    # Persistent Run Status & Clear Batch Control
    if st.session_state.last_run_summary or st.session_state.processed_items:
        st.markdown("---")
        c_stat_msg, c_stat_clr = st.columns([4, 1])
        with c_stat_msg:
            summary = st.session_state.last_run_summary
            if summary:
                st.markdown(
                    f"""
                    <div class="subdued-box" style="margin-bottom: 0;">
                        <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px;">
                            <div>
                                <div class="subdued-box-title">
                                    <span class="status-dot online" style="margin-right: 6px;"></span>
                                    Done — {html_lib.escape(str(summary['source']))}
                                </div>
                                <div class="subdued-box-desc">
                                    Processed <strong>{summary['count']}</strong> receipt(s) (Total: ₹{summary['total_inr']:,.2f}) in <strong>{summary['duration']}s</strong> using {html_lib.escape(str(summary['engine']))} at {html_lib.escape(str(summary['completed_at']))}.
                                </div>
                            </div>
                            <span class="status-badge online">Complete</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.caption(f"{len(st.session_state.processed_items)} items active in current session.")
        with c_stat_clr:
            st.write("")
            if st.button("Clear Session", key="btn_clear_batch"):
                st.session_state.processed_items = []
                st.session_state.last_run_summary = None
                st.rerun()

        skipped_items = [
            r for r in st.session_state.processed_items
            if float(r.get("amount_inr") or 0.0) <= 0.0 or not r.get("claim_date")
        ]
        if skipped_items:
            with st.expander(f"Needs Review / Skipped ({len(skipped_items)} file(s))"):
                st.caption("These PDFs had ₹0.00 amount or no detectable date, so they were excluded from totals and database commits.")
                skip_rows = [
                    {
                        "File": r.get("source_file", "-"),
                        "Provider": r.get("provider", "-"),
                        "Date": r.get("claim_date") or "Missing",
                        "Amount (INR)": r.get("amount_inr", 0.0),
                    }
                    for r in skipped_items
                ]
                st.dataframe(pd.DataFrame(skip_rows), width="stretch", hide_index=True)

# ----------------------------------------------------
# TAB 2: Spending Analytics
# ----------------------------------------------------
with tab_analytics:
    st.markdown("#### Spending Analytics")
    st.caption("Expenditure breakdown across commute providers and broadband recharges.")

    historical_items = load_historical_claims_from_db(DB_PATH)
    current_items = st.session_state.processed_items

    if not current_items and not historical_items:
        st.info("No receipts found. Use the Sync tab to upload receipts or connect Google Workspace.")
    else:
        c_src_toggle, c_save_ledger = st.columns([3, 2])
        with c_src_toggle:
            data_source = st.radio(
                "Data Source:",
                [
                    f"Current Ingestion Batch ({len(current_items)} items)" if current_items else "Current Ingestion Batch (0 items)",
                    f"All-Time Database History ({len(historical_items)} items)",
                ],
                index=0 if current_items else 1,
                horizontal=True,
                label_visibility="collapsed",
            )

        items_for_analysis = current_items if "Current Ingestion Batch" in data_source else historical_items

        if "Current Ingestion Batch" in data_source and current_items:
            with c_save_ledger:
                st.write("")
                if st.button("Save Batch to Database"):
                    saved_n = save_items_to_ledger(
                        current_items,
                        batch_name=f"batch_{date.today().isoformat()}",
                        db_path=DB_PATH,
                    )
                    st.success(f"Committed {saved_n} item(s) to database (`data/claims.db`).")

        if not items_for_analysis:
            st.warning("No records found in the selected view.")
        else:
            deduped_analysis = filter_and_dedupe_claims(
                items_for_analysis,
                start_date=date(2000, 1, 1),
                end_date=date(2099, 12, 31),
            )
            records = []
            for item in deduped_analysis:
                amt = float(item["amount_decimal"])
                d_str = item["date"]
                month_str = d_str[:7] if len(d_str) >= 7 else "Unknown"

                gstin = item.get("gstin")
                has_gstin = bool(gstin and str(gstin).strip() not in ("-", "None", ""))

                records.append(
                    {
                        "Date": d_str,
                        "Month": month_str,
                        "Category": str(item.get("category", "commute")).title(),
                        "Provider": str(item.get("provider", "Unknown")),
                        "From": item.get("details_a") or "-",
                        "To": item.get("details_b") or "-",
                        "Amount": amt,
                        "Invoice_ID": item.get("invoice_id") or "-",
                        "Has_GSTIN": has_gstin,
                        "Source_File": item.get("source_file", "-"),
                    }
                )

            df_spend = pd.DataFrame(records)

            if df_spend.empty:
                st.warning("No positive amounts found in records.")
            else:
                total_spent = df_spend["Amount"].sum()
                commute_spent = df_spend[df_spend["Category"] == "Commute"]["Amount"].sum()
                broadband_spent = df_spend[df_spend["Category"] == "Broadband"]["Amount"].sum()
                reimbursable_gst = df_spend[df_spend["Has_GSTIN"]]["Amount"].sum()
                personal_pocket = total_spent - reimbursable_gst

                k1, k2, k3, k4 = st.columns(4)
                with k1:
                    st.markdown(
                        f"""
                        <div class="metric-card accent-indigo">
                            <div class="metric-header">Total Spend</div>
                            <div class="metric-val">₹{total_spent:,.2f}</div>
                            <div class="metric-sub">{len(df_spend)} total records</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with k2:
                    st.markdown(
                        f"""
                        <div class="metric-card accent-blue">
                            <div class="metric-header">Commute</div>
                            <div class="metric-val">₹{commute_spent:,.2f}</div>
                            <div class="metric-sub">{len(df_spend[df_spend['Category'] == 'Commute'])} rides</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with k3:
                    st.markdown(
                        f"""
                        <div class="metric-card accent-violet">
                            <div class="metric-header">Broadband</div>
                            <div class="metric-val">₹{broadband_spent:,.2f}</div>
                            <div class="metric-sub">{len(df_spend[df_spend['Category'] == 'Broadband'])} recharges</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with k4:
                    st.markdown(
                        f"""
                        <div class="metric-card accent-emerald">
                            <div class="metric-header">Tax Invoice (GST)</div>
                            <div class="metric-val">₹{reimbursable_gst:,.2f}</div>
                            <div class="metric-sub">₹{personal_pocket:,.2f} passenger receipts</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                st.write("")
                st.markdown("---")

                # Charts
                c_ch1, c_ch2 = st.columns([3, 2])
                with c_ch1:
                    st.markdown("##### Monthly Expenditure Trend")
                    piv_month = df_spend.pivot_table(
                        index="Month",
                        columns="Category",
                        values="Amount",
                        aggfunc="sum",
                        fill_value=0.0,
                    ).sort_index()
                    st.bar_chart(piv_month)

                with c_ch2:
                    st.markdown("##### Spending by Provider")
                    prov_summary = (
                        df_spend.groupby("Provider")["Amount"]
                        .sum()
                        .sort_values(ascending=False)
                    )
                    st.bar_chart(prov_summary)

                # Monthly Table
                st.markdown("---")
                st.markdown("##### Monthly Breakdown")
                month_summary = (
                    df_spend.groupby("Month")
                    .agg(
                        Total_Spend=("Amount", "sum"),
                        Commute_Spend=("Amount", lambda s: s[df_spend.loc[s.index, "Category"] == "Commute"].sum()),
                        Broadband_Spend=("Amount", lambda s: s[df_spend.loc[s.index, "Category"] == "Broadband"].sum()),
                        Rides_Count=("Amount", lambda s: (df_spend.loc[s.index, "Category"] == "Commute").sum()),
                        Bills_Count=("Amount", lambda s: (df_spend.loc[s.index, "Category"] == "Broadband").sum()),
                    )
                    .reset_index()
                    .sort_values("Month", ascending=False)
                )

                formatted_month_summary = month_summary.copy()
                formatted_month_summary["Total (INR)"] = formatted_month_summary["Total_Spend"].map("₹{:,.2f}".format)
                formatted_month_summary["Commute (INR)"] = formatted_month_summary["Commute_Spend"].map("₹{:,.2f}".format)
                formatted_month_summary["Broadband (INR)"] = formatted_month_summary["Broadband_Spend"].map("₹{:,.2f}".format)
                formatted_month_summary["Rides"] = formatted_month_summary["Rides_Count"]
                formatted_month_summary["Invoices"] = formatted_month_summary["Bills_Count"]

                st.dataframe(
                    formatted_month_summary[["Month", "Total (INR)", "Commute (INR)", "Broadband (INR)", "Rides", "Invoices"]],
                    width="stretch",
                    hide_index=True,
                )

                # Transaction Detail Filter
                st.markdown("##### Transaction Details")
                c_f_mo, c_f_cat = st.columns(2)
                with c_f_mo:
                    avail_months = ["All Months"] + sorted(list(df_spend["Month"].unique()), reverse=True)
                    sel_mo = st.selectbox("Filter Month:", avail_months)
                with c_f_cat:
                    sel_cat = st.selectbox("Filter Category:", ["All Categories", "Commute Only", "Broadband Only"])

                df_filtered = df_spend.copy()
                if sel_mo != "All Months":
                    df_filtered = df_filtered[df_filtered["Month"] == sel_mo]
                if sel_cat == "Commute Only":
                    df_filtered = df_filtered[df_filtered["Category"] == "Commute"]
                elif sel_cat == "Broadband Only":
                    df_filtered = df_filtered[df_filtered["Category"] == "Broadband"]

                display_df = df_filtered.copy()
                display_df["Amount (INR)"] = display_df["Amount"].map("₹{:,.2f}".format)
                display_df["Tax Status"] = display_df["Has_GSTIN"].map(lambda x: "GST Invoice" if x else "Passenger Ticket")

                st.dataframe(
                    display_df[["Date", "Category", "Provider", "From", "To", "Invoice_ID", "Amount (INR)", "Tax Status", "Source_File"]],
                    width="stretch",
                    hide_index=True,
                )

# ----------------------------------------------------
# TAB 3: Reimbursement Reports
# ----------------------------------------------------
with tab_reports:
    st.markdown("#### Reimbursement Reports")
    st.caption("Generate formal Excel (.xlsx) and CSV reports formatted for corporate finance submission.")

    items_to_export = st.session_state.processed_items or load_historical_claims_from_db(DB_PATH)

    if not items_to_export:
        st.info("No claims currently loaded. Ingest receipts or connect Google Workspace.")
    else:
        c_exp_l, c_exp_cat, c_exp_r = st.columns([2, 1.5, 1])
        with c_exp_l:
            rep_period = st.selectbox(
                "Report Period:",
                ["All Dates", "Current Month", "Last 15 Days", "Last 30 Days", "Current FY (Apr–Mar)", "Custom Date Range"],
                index=2 if PUBLIC_MODE else 0,
                key="rep_period_select",
            )
        with c_exp_cat:
            rep_cat = st.selectbox(
                "Category:",
                ["All (Rides & Wi-Fi)", "Rides / Commute Only", "Broadband / Wi-Fi Only"],
                key="rep_cat_select",
            )
        with c_exp_r:
            st.write("")
            st.write("")
            mask_opt = st.checkbox(
                "Mask Account IDs",
                value=False,
                help="Masks broadband account numbers in export (e.g. 29********23) for privacy.",
            )

        today_d = date.today()
        if rep_period == "Current Month":
            start_dt = date(today_d.year, today_d.month, 1)
            end_dt = today_d
        elif rep_period == "Last 15 Days":
            start_dt = today_d - timedelta(days=14)
            end_dt = today_d
        elif rep_period == "Last 30 Days":
            start_dt = today_d - timedelta(days=29)
            end_dt = today_d
        elif rep_period == "Current FY (Apr–Mar)":
            fy_year = today_d.year if today_d.month >= 4 else today_d.year - 1
            start_dt = date(fy_year, 4, 1)
            end_dt = today_d
        elif rep_period == "Custom Date Range":
            c_d1, c_d2 = st.columns(2)
            with c_d1:
                start_dt = st.date_input("Start Date:", value=date(today_d.year, today_d.month, 1), key="rep_start_d")
            with c_d2:
                end_dt = st.date_input("End Date:", value=today_d, key="rep_end_d")
        else:
            start_dt = date(2020, 1, 1)
            end_dt = date(2030, 12, 31)

        verified = filter_and_dedupe_claims(
            items_to_export,
            start_date=start_dt,
            end_date=end_dt,
            mask_account=mask_opt,
        )
        if "Rides" in rep_cat:
            verified = [r for r in verified if r.get("category") == "commute"]
        elif "Broadband" in rep_cat:
            verified = [r for r in verified if r.get("category") == "broadband"]

        verified = assign_trip_directions(verified)

        available_providers = sorted({r.get("provider", "Other") for r in verified})
        from_suggestions = sorted(
            {
                (r.get("details_a") or "").strip()
                for r in verified
                if (r.get("details_a") or "").strip() not in ("", "-")
            }
        )
        to_suggestions = sorted(
            {
                (r.get("details_b") or "").strip()
                for r in verified
                if (r.get("details_b") or "").strip() not in ("", "-")
            }
        )

        c_q, c_dir, c_sched, c_from_sel, c_to_sel, c_prov_flt = st.columns([1.3, 1.0, 1.1, 1.1, 1.1, 0.9])
        with c_q:
            route_search = st.text_input(
                "Search Route / Location",
                value="",
                placeholder="e.g. Ruby, Newtown, Uber...",
                key="rep_route_search",
            ).strip().lower()
        with c_dir:
            trip_dir_filter = st.selectbox(
                "Trip Direction",
                ["All", "Up (First Ride)", "Down (Return)"],
                key="rep_trip_dir_filter",
                help="First ride of each day is marked Up; subsequent rides that day are marked Down.",
            )
        with c_sched:
            day_timing_filter = st.selectbox(
                "Day / Timing",
                ["All Days", "Office Days (Mon–Fri)", "Late-Night (≥ 8 PM)"],
                key="rep_day_timing_filter",
                help="Filter to weekday commutes or late-night rides (8:00 PM – 5:00 AM).",
            )
        with c_from_sel:
            selected_from = st.selectbox(
                "From (Pickup)",
                options=["All"] + from_suggestions,
                key="rep_from_select",
            )
        with c_to_sel:
            selected_to = st.selectbox(
                "To (Drop)",
                options=["All"] + to_suggestions,
                key="rep_to_select",
            )
        with c_prov_flt:
            selected_provider = st.selectbox(
                "Provider",
                options=["All"] + available_providers,
                key="rep_provider_select",
            )

        include_round_trip = False
        if selected_from != "All" or selected_to != "All":
            include_round_trip = st.checkbox(
                "Include Return Trips (Up & Down) for selected From / To",
                value=True,
                key="rep_round_trip",
            )

        verified = filter_claims_by_route(
            verified,
            from_terms=[] if selected_from == "All" else [selected_from],
            to_terms=[] if selected_to == "All" else [selected_to],
            include_round_trip=include_round_trip,
            providers=[] if selected_provider == "All" else [selected_provider],
        )

        if route_search:
            verified = [
                r for r in verified
                if route_search in (r.get("details_a") or "").lower()
                or route_search in (r.get("details_b") or "").lower()
                or route_search in (r.get("provider") or "").lower()
            ]

        if trip_dir_filter.startswith("Up"):
            verified = [r for r in verified if r.get("trip_direction") == "Up"]
        elif trip_dir_filter.startswith("Down"):
            verified = [r for r in verified if r.get("trip_direction") == "Down"]

        verified = filter_claims_by_schedule_type(verified, day_timing_filter)

        if not verified:
            st.warning("No valid claims match the selected filters.")
        else:
            if "rep_selected_map" not in st.session_state:
                st.session_state["rep_selected_map"] = {}
            if "rep_editor_version" not in st.session_state:
                st.session_state["rep_editor_version"] = 0

            # Build deterministic unique keys for each verified claim so selections
            # survive filter changes and reruns cleanly.
            seen_key_counts: dict[str, int] = {}
            row_keys: list[str] = []
            for r in verified:
                base_key = "|".join(
                    [
                        str(r.get("source_file", "")),
                        str(r.get("invoice_id", "")),
                        str(r.get("date", "")),
                        str(r.get("amount_decimal", "")),
                    ]
                )
                occ = seen_key_counts.get(base_key, 0)
                seen_key_counts[base_key] = occ + 1
                row_keys.append(f"{base_key}#{occ}")

            # Render Summary & Download bar ABOVE the table using a container slot
            # so it stays in view while reflecting live checkbox edits with zero lag.
            summary_slot = st.container()

            st.markdown("##### Select Claims to Include")
            needs_time_backfill = any(
                r.get("category") == "commute" and (r.get("ride_time") == "-" or r.get("details_a") == "-")
                for r in verified
            )
            b_sel_all, b_desel_all, b_refresh, b_hint = st.columns([1, 1, 1.5, 2.5])
            with b_sel_all:
                if st.button("Select All", key="rep_select_all_btn", width="stretch"):
                    for k in row_keys:
                        st.session_state["rep_selected_map"][k] = True
                    st.session_state["rep_editor_version"] += 1
                    st.rerun()
            with b_desel_all:
                if st.button("Deselect All", key="rep_deselect_all_btn", width="stretch"):
                    for k in row_keys:
                        st.session_state["rep_selected_map"][k] = False
                    st.session_state["rep_editor_version"] += 1
                    st.rerun()
            with b_refresh:
                if needs_time_backfill and st.button(
                    "Refresh Routes & Times",
                    key="rep_backfill_btn",
                    help="Re-extract pickup, drop, and ride timing for previously saved receipts.",
                    width="stretch",
                ):
                    ledger = ClaimLedger(DB_PATH)
                    updated_cnt = 0
                    try:
                        for r in verified:
                            if r.get("category") != "commute":
                                continue
                            src_name = Path(r.get("source_file", "")).name
                            if not src_name:
                                continue
                            candidate = next(OUTPUT_DIR.rglob(src_name), None)
                            if candidate is None and (DATA_DIR / src_name).exists():
                                candidate = DATA_DIR / src_name
                            if candidate is not None and candidate.is_file():
                                doc = extract_from_pdf_stream(candidate, filename=src_name, engine_mode="rule")
                                ledger.update_route_and_time(
                                    file_hash=r.get("file_hash", ""),
                                    invoice_id=r.get("invoice_id"),
                                    pickup=doc.pickup,
                                    drop_loc=doc.drop,
                                    ride_time=doc.ride_time,
                                )
                                updated_cnt += 1
                    finally:
                        ledger.close()
                    st.session_state.processed_items = []
                    st.success(f"Refreshed route & timing for {updated_cnt} receipt(s).")
                    st.rerun()
            with b_hint:
                st.caption("Check or uncheck individual rides and bills below. Totals and downloads update automatically.")

            selected_map = st.session_state["rep_selected_map"]
            table_rows = [
                {
                    "Claim?": bool(selected_map.get(k, True)),
                    "Date": r["date"],
                    "Time": r.get("ride_time", "-"),
                    "Trip": r.get("trip_direction", "-"),
                    "Category": r["category"].title(),
                    "Provider": r["provider"],
                    "From / Account": r.get("details_a", "-"),
                    "To / Period": r.get("details_b", "-"),
                    "Invoice / Ride ID": r["invoice_id"],
                    "GSTIN": r["gstin"],
                    "Amount (INR)": f"₹{r['amount_decimal']:.2f}",
                    "Source PDF": r["source_file"],
                }
                for k, r in zip(row_keys, verified)
            ]
            readonly_cols = [c for c in table_rows[0].keys() if c != "Claim?"]
            edited_df = st.data_editor(
                pd.DataFrame(table_rows),
                width="stretch",
                hide_index=True,
                disabled=readonly_cols,
                column_config={
                    "Claim?": st.column_config.CheckboxColumn(
                        "Claim?",
                        help="Include this receipt in the reimbursement ZIP & reports",
                        default=True,
                        width="small",
                    ),
                    "Date": st.column_config.TextColumn("Date", width="small"),
                    "Time": st.column_config.TextColumn("Time", width="small"),
                    "Trip": st.column_config.TextColumn("Trip", width="small"),
                    "Category": st.column_config.TextColumn("Category", width="small"),
                    "Provider": st.column_config.TextColumn("Provider", width="small"),
                    "Amount (INR)": st.column_config.TextColumn("Amount (INR)", width="small"),
                },
                key=f"rep_items_editor_{st.session_state['rep_editor_version']}",
            )

            selection_flags = [bool(v) for v in edited_df["Claim?"].tolist()]
            for k, flag in zip(row_keys, selection_flags):
                selected_map[k] = flag

            selected_claims = [r for r, flag in zip(verified, selection_flags) if flag]

            missing_gstin = [r for r in selected_claims if r["gstin"] == "-"]
            if missing_gstin:
                st.caption(
                    f"Note: {len(missing_gstin)} selected passenger receipt(s) (e.g. Rapido auto/cab receipts) do not carry a GSTIN. "
                    "These are official passenger travel vouchers compliant with standard reimbursement guidelines."
                )

            with summary_slot:
                if not selected_claims:
                    st.warning("No claims selected. Check at least one item below to generate your reimbursement package.")
                else:
                    out_folder = OUTPUT_DIR / f"claim_{date.today().isoformat()}"
                    csv_file, xlsx_file = write_claim_reports(selected_claims, start_dt, end_dt, out_folder)

                    total_amt = sum((r["amount_decimal"] for r in selected_claims), Decimal("0.00"))
                    commute_sub = sum((r["amount_decimal"] for r in selected_claims if r["category"] == "commute"), Decimal("0.00"))
                    broadband_sub = sum((r["amount_decimal"] for r in selected_claims if r["category"] == "broadband"), Decimal("0.00"))
                    gst_sub = sum(
                        (
                            (r["cgst_decimal"] or Decimal("0.00"))
                            + (r["sgst_decimal"] or Decimal("0.00"))
                            + (r["igst_decimal"] or Decimal("0.00"))
                        )
                        for r in selected_claims
                    )

                    with st.container(border=True):
                        if rep_period != "All Dates":
                            st.caption(f"Filtered to **{rep_period}** ({start_dt.isoformat()} to {end_dt.isoformat()}). Switch Report Period to **All Dates** to match All-Time Spend.")
                        m1, m2, m3, m4 = st.columns(4)
                        m1.metric("Total Claimable", f"₹{total_amt:,.2f}", f"{len(selected_claims)} of {len(verified)} selected")
                        m2.metric("Commute Total", f"₹{commute_sub:,.2f}")
                        m3.metric("Broadband Total", f"₹{broadband_sub:,.2f}")
                        m4.metric("GST Eligible (ITC)", f"₹{gst_sub:,.2f}")

                        zip_bytes, xlsx_bytes, csv_bytes, included_pdfs = build_claim_zip_bytes(
                            selected_claims,
                            start_dt,
                            end_dt,
                            OUTPUT_DIR,
                            DATA_DIR,
                        )
                        period_slug = f"{start_dt.isoformat()}_to_{end_dt.isoformat()}"

                        d1, d2, d3 = st.columns([2, 2, 2])
                        with d1:
                            st.download_button(
                                label=f"Download Package (.zip · {included_pdfs} PDFs)",
                                data=zip_bytes,
                                file_name=f"Claim_{period_slug}.zip",
                                mime="application/zip",
                                type="primary",
                                width="stretch",
                            )
                        with d2:
                            st.download_button(
                                label="Download Excel Report (.xlsx)",
                                data=xlsx_bytes,
                                file_name=f"Reimbursement_Claim_{period_slug}.xlsx",
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                width="stretch",
                            )
                        with d3:
                            st.download_button(
                                label="Download Summary CSV (.csv)",
                                data=csv_bytes,
                                file_name=f"Reimbursement_Claim_{period_slug}.csv",
                                mime="text/csv",
                                width="stretch",
                            )

            st.markdown("---")
            with st.expander("Upcoming Features", expanded=False):
                st.markdown(
                    """
- **Scheduled Route Email Summaries:** Automated Daily, Weekly, or Monthly route summaries (e.g. *Ruby ↔ Newtown*) with the `.zip` claim package emailed to your inbox.
- **Metro, Rail, Fuel & FASTag Parsers:** Support for `Kolkata Metro`, `DMRC`, `Namma Metro`, `IRCTC/UTS`, `FASTag` tolls, and `HPCL / IOCL / BPCL` fuel receipts.
- **Image / Photo Receipt OCR:** Extract fares and routes from camera photos and scanned receipts.
- **HRMS Portal Export Presets:** One-click `.csv` / `.xlsx` templates tailored for `Zoho Expense`, `Keka`, `Darwinbox`, `greytHR`, and `SAP Concur`.
                    """.strip()
                )

# ----------------------------------------------------
# TAB 4: Audit Logs (local mode only)
# ----------------------------------------------------
if tab_logs is not None:
    with tab_logs:
        st.markdown("#### Audit & Execution Logs")
        st.caption("Execution lifecycles, user context, host runtime, and module logs.")

        recent_runs = get_recent_lifecycle_runs(limit=25)
        if recent_runs:
            st.markdown("##### Recent Runs")
            run_table_rows = []
            for r in recent_runs:
                status_text = "Success" if r.get("status") == "SUCCESS" else "Failed"
                run_table_rows.append(
                    {
                        "Status": status_text,
                        "Start Time": r.get("start_time", "-"),
                        "Action": r.get("action", "-"),
                        "Source": r.get("source", "-"),
                        "User": r.get("user", "-"),
                        "Duration": f"{r.get('duration_seconds', 0):.2f}s",
                        "Items": r.get("items_count", 0),
                        "Amount (INR)": f"₹{r.get('total_amount_inr', 0.0):,.2f}",
                        "Run ID": r.get("run_id", "-"),
                    }
                )
            st.dataframe(pd.DataFrame(run_table_rows), width="stretch", hide_index=True)
        else:
            st.caption("No execution runs recorded yet.")

        st.markdown("---")
        st.markdown("##### Module Log Viewer")
        c_log_mod, c_log_lines, c_log_btn = st.columns([2, 1, 1])
        with c_log_mod:
            selected_mod = st.selectbox(
                "Module:",
                [
                    ("audit", "audit.log — Full Lifecycle Audit"),
                    ("main", "main.log — CLI & Core Processing"),
                    ("dashboard", "dashboard.log — Dashboard"),
                    ("extractor", "extractor.log — Extraction & Guardrails"),
                    ("gmail_oauth", "gmail_oauth.log — Google API"),
                    ("ledger", "ledger.log — SQLite Ledger"),
                ],
                format_func=lambda x: x[1],
                key="log_viewer_module_v3",
            )
        with c_log_lines:
            line_count = st.number_input("Max lines:", min_value=20, max_value=500, value=100, step=20)
        with c_log_btn:
            st.write("")
            st.write("")
            st.button("Refresh", key="btn_refresh_log_v3")

        mod_key = selected_mod[0]
        log_content = read_module_log(mod_key, max_lines=int(line_count))
        st.code(log_content, language="log")
