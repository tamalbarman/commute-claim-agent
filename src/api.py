"""FastAPI REST backend for Commute & Broadband Claim Agent.

Provides Google OAuth 2.0 PKCE session endpoints, Gmail receipt sync,
local PDF upload (disabled in PUBLIC_MODE), analytics/filter queries,
and selective ZIP/XLSX/CSV claim package exports.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import threading
import time
from collections import deque
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from src.extractor import check_cloud_llm_status, check_ollama_status
from src.gmail_oauth import (
    build_authorization_url,
    exchange_code_for_token,
    get_google_user_profile,
    has_gmail_readonly_scope,
    is_authenticated as is_google_authenticated,
    is_oauth_configured,
    revoke_oauth_access,
)
from src.logger import current_local_datetime, get_recent_lifecycle_runs
from src.pdf_report import build_spend_analysis_pdf
from src.service import (
    RECYCLE_RETENTION_DAYS,
    default_engine_mode,
    delete_claims_for_user,
    delete_user_workspace,
    export_claim_package,
    find_claim_file_for_user,
    ingest_uploaded_files,
    is_public_mode,
    list_recycle_bin_claims,
    load_env_file,
    purge_claims_for_user,
    query_claims_and_analytics,
    restore_claims_for_user,
    sync_gmail_for_user,
    update_claim_for_user,
)

load_env_file()

logger = logging.getLogger(__name__)

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
OAUTH_REDIRECT_URI = (
    os.getenv("OAUTH_REDIRECT_URI", "").strip()
    or os.getenv("API_PUBLIC_URL", "http://localhost:8000").rstrip("/") + "/api/auth/callback"
)
SESSION_COOKIE_NAME = "claim_agent_sid"
SESSION_IDLE_SECONDS = max(60, int(os.getenv("SESSION_IDLE_MINUTES", "60")) * 60)
SESSION_TTL_SECONDS = max(SESSION_IDLE_SECONDS, int(os.getenv("SESSION_TTL_HOURS", "24")) * 3600)
PKCE_TTL_SECONDS = 60 * 10  # 10 minutes
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB per file

# Persistent opaque session & PKCE stores (survives uvicorn --reload restarts)
import json
from pathlib import Path

_SESSION_FILE = Path(__file__).resolve().parent.parent / "data" / ".sessions.json"


def _get_session_cipher() -> Any | None:
    """Returns a Fernet cipher when SESSION_ENCRYPTION_KEY and cryptography are available."""
    key = os.getenv("SESSION_ENCRYPTION_KEY", "").strip()
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet

        return Fernet(key.encode("utf-8"))
    except Exception:
        return None


def _load_sessions() -> dict[str, dict[str, Any]]:
    try:
        if _SESSION_FILE.exists():
            raw = _SESSION_FILE.read_bytes()
            cipher = _get_session_cipher()
            if cipher and raw.startswith(b"gAAAAA"):
                raw = cipher.decrypt(raw)
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_sessions() -> None:
    try:
        _SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(_SESSIONS).encode("utf-8")
        cipher = _get_session_cipher()
        if cipher:
            payload = cipher.encrypt(payload)
        _SESSION_FILE.write_bytes(payload)
        try:
            os.chmod(_SESSION_FILE, 0o600)
        except Exception:
            pass
    except Exception:
        pass


_SESSIONS: dict[str, dict[str, Any]] = _load_sessions()
_PKCE_CACHE: dict[str, tuple[float, str]] = {}


def _is_https_env() -> bool:
    return FRONTEND_URL.startswith("https://") or OAUTH_REDIRECT_URI.startswith("https://")


def _cleanup_expired() -> None:
    now = time.time()
    changed = False
    for state, (ts, _) in list(_PKCE_CACHE.items()):
        if now - ts > PKCE_TTL_SECONDS:
            _PKCE_CACHE.pop(state, None)
    for sid, sess in list(_SESSIONS.items()):
        created = sess.get("created_at", 0)
        last_seen = sess.get("last_seen", created)
        if (now - created > SESSION_TTL_SECONDS) or (now - last_seen > SESSION_IDLE_SECONDS):
            _SESSIONS.pop(sid, None)
            changed = True
    if changed:
        _save_sessions()


def _allowed_origins() -> list[str]:
    extra = [o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    origins = {FRONTEND_URL, "http://localhost:5173", "http://127.0.0.1:5173"}
    origins.update(extra)
    return sorted(origins)


app = FastAPI(
    title="Commute & Broadband Claim Agent API",
    version="2.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Content-Disposition", "Retry-After"],
)

# Sliding-window rate limits (requests per window_seconds) keyed by client bucket.
_RATE_LIMIT_LOCK = threading.Lock()
_RATE_LIMIT_BUCKETS: dict[str, deque[float]] = {}
_RATE_LIMIT_RULES: tuple[tuple[str, str | None, int, int], ...] = (
    ("/api/auth/login", "GET", 20, 60),
    ("/api/sync", "POST", 10, 60),
    ("/api/export/", "POST", 20, 60),
    ("/api/account", "DELETE", 5, 60),
)
_NO_STORE_PREFIXES = ("/api/auth/", "/api/claims", "/api/export/", "/api/account", "/api/sync")


def _client_key(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    raw_ip = forwarded or (request.client.host if request.client else "unknown")
    # Hash IP so logs and in-memory keys never store raw client addresses.
    return hashlib.sha256(raw_ip.encode("utf-8")).hexdigest()[:12]


def _check_rate_limit(path: str, method: str, client_id: str) -> int | None:
    """Returns retry-after seconds if rate-limited, otherwise None."""
    if os.getenv("DISABLE_RATE_LIMIT", "").lower() in ("1", "true", "yes"):
        return None
    for prefix, required_method, max_req, window_sec in _RATE_LIMIT_RULES:
        if path.startswith(prefix) and (required_method is None or method == required_method):
            bucket_key = f"{client_id}:{prefix}:{method}"
            now = time.monotonic()
            cutoff = now - window_sec
            with _RATE_LIMIT_LOCK:
                dq = _RATE_LIMIT_BUCKETS.get(bucket_key)
                if dq is None:
                    dq = deque()
                    _RATE_LIMIT_BUCKETS[bucket_key] = dq
                while dq and dq[0] <= cutoff:
                    dq.popleft()
                if len(dq) >= max_req:
                    retry_after = max(1, int(window_sec - (now - dq[0])))
                    return retry_after
                dq.append(now)
            return None
    return None


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    req_id = getattr(request.state, "request_id", None) or secrets.token_hex(6)
    logger.exception(
        "unhandled_error request_id=%s method=%s path=%s",
        req_id,
        request.method,
        request.url.path,
    )
    detail = "Internal server error." if is_public_mode() else f"Internal server error ({type(exc).__name__})."
    return JSONResponse(
        status_code=500,
        content={"detail": detail, "request_id": req_id},
        headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    incoming_id = (request.headers.get("x-request-id") or "").strip()
    safe_req_id = (
        incoming_id
        if incoming_id and len(incoming_id) <= 64 and incoming_id.replace("-", "").replace("_", "").isalnum()
        else secrets.token_hex(8)
    )
    request.state.request_id = safe_req_id
    started = time.perf_counter()
    path = request.url.path
    method = request.method
    client_id = _client_key(request)

    retry_after = _check_rate_limit(path, method, client_id)
    if retry_after is not None:
        logger.warning(
            "rate_limited request_id=%s method=%s path=%s client=%s retry_after=%s",
            safe_req_id,
            method,
            path,
            client_id,
            retry_after,
        )
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Please wait and try again.", "request_id": safe_req_id},
            headers={
                "Retry-After": str(retry_after),
                "X-Request-ID": safe_req_id,
                "Cache-Control": "no-store",
            },
        )

    response = await call_next(request)
    duration_ms = round((time.perf_counter() - started) * 1000, 1)

    response.headers.setdefault("X-Request-ID", safe_req_id)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    # Allow inline receipt PDF previews ONLY from our configured frontend origins.
    if path.startswith("/api/claims/") and path.endswith("/file"):
        ancestors = " ".join(["'self'", *_allowed_origins()])
        response.headers.setdefault("Content-Security-Policy", f"frame-ancestors {ancestors}")
    else:
        response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
    if any(path.startswith(prefix) for prefix in _NO_STORE_PREFIXES):
        response.headers.setdefault("Cache-Control", "private, no-store")
        response.headers.setdefault("Pragma", "no-cache")
    if _is_https_env():
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )

    # Privacy-safe structured request log (omits query strings, emails, cookies, and tokens).
    if path != "/api/health":
        logger.info(
            "http_request request_id=%s method=%s path=%s status=%s duration_ms=%s client=%s",
            safe_req_id,
            method,
            path,
            response.status_code,
            duration_ms,
            client_id,
        )
    return response


def _get_session(request: Request, touch: bool = True) -> dict[str, Any] | None:
    _cleanup_expired()
    sid = request.cookies.get(SESSION_COOKIE_NAME)
    if not sid:
        return None
    sess = _SESSIONS.get(sid)
    if not sess:
        return None
    if touch:
        now = time.time()
        if now - sess.get("last_seen", 0) > 60:
            sess["last_seen"] = now
            _save_sessions()
    return sess


def _require_user(request: Request) -> dict[str, Any]:
    sess = _get_session(request)
    if is_public_mode():
        if not sess or not sess.get("token_store"):
            raise HTTPException(status_code=401, detail="Authentication required. Please sign in with Google.")
        return sess
    # Local mode allows viewing/uploading even without Gmail connected
    return sess or {"token_store": {}, "profile": None, "email": None}


def _set_session_cookie(response: Response, sid: str) -> None:
    secure = _is_https_env()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=sid,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=secure,
        samesite="none" if secure else "lax",
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    secure = _is_https_env()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=secure,
        samesite="none" if secure else "lax",
        path="/",
    )


class SyncRequest(BaseModel):
    start_date: date
    end_date: date
    category: str = Field(default="all", pattern="^(all|commute|broadband)$")
    engine_mode: str | None = Field(default=None, pattern="^(rule|hybrid|ollama)$")


class ExportRequest(BaseModel):
    start_date: date
    end_date: date
    claim_ids: list[str] = Field(default_factory=list)
    category: str = "all"
    provider: str = "all"
    pickup: str = ""
    drop: str = ""
    schedule_mode: str = "all"
    direction: str = "all"
    search: str = ""


class DeleteClaimsRequest(BaseModel):
    claim_ids: list[str] = Field(default_factory=list, min_length=1)


class PurgeClaimsRequest(BaseModel):
    claim_ids: list[str] = Field(default_factory=list)


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "service": "Commute & Broadband Claim Agent API",
        "status": "ok",
        "ui_url": FRONTEND_URL,
        "health": "/api/health",
        "docs": "/api/docs",
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    git_sha = (
        os.getenv("RENDER_GIT_COMMIT", "").strip()
        or os.getenv("GIT_SHA", "").strip()
        or None
    )
    return {
        "status": "ok",
        "version": app.version,
        "git_sha": git_sha[:12] if git_sha else None,
        "timestamp": current_local_datetime().isoformat(),
        "public_mode": is_public_mode(),
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    cloud = check_cloud_llm_status()
    ollama = check_ollama_status() if not is_public_mode() else {"available": False}
    git_sha = (
        os.getenv("RENDER_GIT_COMMIT", "").strip()
        or os.getenv("GIT_SHA", "").strip()
        or None
    )
    return {
        "public_mode": is_public_mode(),
        "oauth_configured": is_oauth_configured(),
        "default_engine": default_engine_mode(),
        "engines": {
            "rule": True,
            "hybrid": bool(cloud.get("configured")),
            "ollama": bool(ollama.get("available")),
        },
        "llm_provider": cloud.get("provider"),
        "version": app.version,
        "git_sha": git_sha[:12] if git_sha else None,
    }


@app.get("/api/auth/me")
def auth_me(request: Request, response: Response) -> dict[str, Any]:
    sess = _get_session(request, touch=True)
    if not sess or not is_google_authenticated(token_store=sess.get("token_store")):
        if request.cookies.get(SESSION_COOKIE_NAME):
            _clear_session_cookie(response)
        return {
            "authenticated": False,
            "public_mode": is_public_mode(),
            "user": None,
            "session_expires_in_sec": 0,
            "idle_timeout_min": SESSION_IDLE_SECONDS // 60,
        }
    now = time.time()
    created = sess.get("created_at", now)
    last_seen = sess.get("last_seen", created)
    idle_left = max(0, int(SESSION_IDLE_SECONDS - (now - last_seen)))
    abs_left = max(0, int(SESSION_TTL_SECONDS - (now - created)))
    return {
        "authenticated": True,
        "public_mode": is_public_mode(),
        "user": sess.get("profile") or {"email": sess.get("email"), "name": sess.get("email")},
        "session_expires_in_sec": min(idle_left, abs_left),
        "idle_timeout_min": SESSION_IDLE_SECONDS // 60,
    }


@app.get("/api/auth/login")
def auth_login() -> dict[str, str]:
    if not is_oauth_configured():
        raise HTTPException(
            status_code=503,
            detail="Google OAuth is not configured on the server.",
        )
    pkce_store: dict[str, str] = {}
    url = build_authorization_url(redirect_uri=OAUTH_REDIRECT_URI, pkce_store=pkce_store)
    state = pkce_store.get("oauth_state", "")
    verifier = pkce_store.get("oauth_code_verifier", "")
    if state and verifier:
        _PKCE_CACHE[state] = (time.time(), verifier)
    return {"auth_url": url}


@app.get("/api/auth/callback")
def auth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    _cleanup_expired()
    if error:
        safe_error = quote(error[:100], safe="")
        return RedirectResponse(url=f"{FRONTEND_URL}/?auth_error={safe_error}")
    if not code:
        return RedirectResponse(url=f"{FRONTEND_URL}/?auth_error=missing_code")

    if not state or state not in _PKCE_CACHE:
        return RedirectResponse(url=f"{FRONTEND_URL}/?auth_error=invalid_state")

    _, verifier = _PKCE_CACHE.pop(state)

    token_store: dict[str, Any] = {}
    ok, msg = exchange_code_for_token(
        code_or_url=code,
        redirect_uri=OAUTH_REDIRECT_URI,
        token_store=token_store,
        code_verifier=verifier,
    )
    if not ok:
        logger.warning("OAuth token exchange failed: %s", msg)
        return RedirectResponse(url=f"{FRONTEND_URL}/?auth_error=token_exchange_failed")

    if not has_gmail_readonly_scope(token_store=token_store):
        try:
            revoke_oauth_access(token_store=token_store)
        except Exception:
            pass
        return RedirectResponse(url=f"{FRONTEND_URL}/?auth_error=gmail_scope_required")

    profile = get_google_user_profile(token_store=token_store) or {}
    sid = secrets.token_urlsafe(32)
    now = time.time()
    _SESSIONS[sid] = {
        "created_at": now,
        "last_seen": now,
        "token_store": token_store,
        "profile": profile,
        "email": profile.get("email"),
    }
    _save_sessions()

    resp = RedirectResponse(url=f"{FRONTEND_URL}/")
    _set_session_cookie(resp, sid)
    return resp


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, Any]:
    sid = request.cookies.get(SESSION_COOKIE_NAME)
    if sid and sid in _SESSIONS:
        sess = _SESSIONS.pop(sid)
        _save_sessions()
        try:
            revoke_oauth_access(token_store=sess.get("token_store"))
        except Exception:
            pass
    _clear_session_cookie(response)
    return {"ok": True}


@app.delete("/api/account")
def delete_account(
    request: Request,
    response: Response,
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    """Revokes Google OAuth access and permanently deletes the user's isolated data."""
    user_email = sess.get("email")
    if sess.get("token_store"):
        try:
            revoke_oauth_access(token_store=sess["token_store"])
        except Exception:
            pass
    deleted = delete_user_workspace(user_email=user_email)
    sid = request.cookies.get(SESSION_COOKIE_NAME)
    if sid:
        _SESSIONS.pop(sid, None)
        _save_sessions()
    _clear_session_cookie(response)
    return {"deleted": deleted, "ok": True}


@app.get("/api/claims")
def list_claims(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    category: str = Query(default="all"),
    provider: str = Query(default="all"),
    pickup: str = Query(default=""),
    drop: str = Query(default=""),
    schedule_mode: str = Query(default="all"),
    direction: str = Query(default="all"),
    search: str = Query(default=""),
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    today = current_local_datetime().date()
    eff_start = start_date or (today - timedelta(days=365))
    eff_end = end_date or today
    return query_claims_and_analytics(
        user_email=sess.get("email"),
        start_date=eff_start,
        end_date=eff_end,
        category=category,
        provider=provider,
        pickup_query=pickup,
        drop_query=drop,
        schedule_mode=schedule_mode,
        direction=direction,
        search=search,
    )


@app.post("/api/sync")
def sync_gmail(
    payload: SyncRequest,
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    token_store = sess.get("token_store") or {}
    if not is_google_authenticated(token_store=token_store):
        raise HTTPException(status_code=401, detail="Connect your Google account before syncing Gmail.")
    if payload.start_date > payload.end_date:
        raise HTTPException(status_code=400, detail="start_date must be before or equal to end_date.")
    try:
        return sync_gmail_for_user(
            user_email=sess.get("email"),
            token_store=token_store,
            start_date=payload.start_date,
            end_date=payload.end_date,
            category_filter=payload.category,
            engine_mode=payload.engine_mode,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except Exception as exc:
        detail = (
            "Gmail sync failed. Please try again later."
            if is_public_mode()
            else f"Gmail sync failed: {exc}"
        )
        raise HTTPException(status_code=500, detail=detail) from exc


@app.post("/api/upload")
async def upload_receipts(
    files: list[UploadFile] = File(...),
    engine_mode: str | None = Query(default=None),
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    if is_public_mode():
        raise HTTPException(status_code=403, detail="Direct file upload is disabled in public mode.")
    read_files: list[tuple[str, bytes]] = []
    for f in files:
        content = await f.read()
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"{f.filename} exceeds the 15 MB limit.")
        safe_name = f.filename or "receipt.pdf"
        if safe_name.lower().endswith(".pdf") and not content.lstrip()[:5].startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail=f"{safe_name} is not a valid PDF file.")
        read_files.append((safe_name, content))
    return ingest_uploaded_files(
        user_email=sess.get("email"),
        files=read_files,
        engine_mode=engine_mode,
    )


class UpdateClaimRequest(BaseModel):
    provider: str | None = None
    category: str | None = None
    pickup: str | None = None
    drop: str | None = None


@app.patch("/api/claims/{claim_id}")
def update_claim(
    claim_id: str,
    payload: UpdateClaimRequest,
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    updated = update_claim_for_user(
        user_email=sess.get("email"),
        claim_id=claim_id,
        provider=payload.provider,
        category=payload.category,
        pickup=payload.pickup,
        drop=payload.drop,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Claim not found or no valid fields to update.")
    return {"ok": True, "id": claim_id}


@app.get("/api/claims/{claim_id}/file")
def get_claim_file(
    claim_id: str,
    sess: dict[str, Any] = Depends(_require_user),
):
    from fastapi.responses import FileResponse

    target = find_claim_file_for_user(user_email=sess.get("email"), claim_id=claim_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Receipt file not available on disk.")
    media = "application/pdf" if target.suffix.lower() == ".pdf" else "text/plain; charset=utf-8"
    return FileResponse(
        path=str(target),
        media_type=media,
        headers={
            "Content-Disposition": f'inline; filename="{target.name.replace(chr(34), "")}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/api/claims/delete")
def delete_claims(
    payload: DeleteClaimsRequest,
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    deleted = delete_claims_for_user(
        user_email=sess.get("email"),
        claim_ids=payload.claim_ids,
    )
    return {"deleted": deleted, "retention_days": RECYCLE_RETENTION_DAYS}


@app.get("/api/claims/trash")
def get_trash(
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    items = list_recycle_bin_claims(user_email=sess.get("email"))
    return {"items": items, "retention_days": RECYCLE_RETENTION_DAYS}


@app.post("/api/claims/restore")
def restore_claims(
    payload: DeleteClaimsRequest,
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    restored = restore_claims_for_user(
        user_email=sess.get("email"),
        claim_ids=payload.claim_ids,
    )
    return {"restored": restored}


@app.post("/api/claims/purge")
def purge_claims(
    payload: PurgeClaimsRequest,
    sess: dict[str, Any] = Depends(_require_user),
) -> dict[str, Any]:
    purged = purge_claims_for_user(
        user_email=sess.get("email"),
        claim_ids=payload.claim_ids or None,
    )
    return {"purged": purged}


@app.post("/api/export/{fmt}")
def export_claims(
    fmt: str,
    payload: ExportRequest,
    sess: dict[str, Any] = Depends(_require_user),
):
    if fmt not in ("zip", "xlsx", "csv", "pdf"):
        raise HTTPException(status_code=400, detail="Unsupported format. Use zip, xlsx, csv, or pdf.")
    slug = f"{payload.start_date.isoformat()}_to_{payload.end_date.isoformat()}"
    if fmt == "pdf":
        analytics = query_claims_and_analytics(
            user_email=sess.get("email"),
            start_date=payload.start_date,
            end_date=payload.end_date,
            category=payload.category,
            provider=payload.provider,
            pickup_query=payload.pickup,
            drop_query=payload.drop,
            schedule_mode=payload.schedule_mode,
            direction=payload.direction,
            search=payload.search,
        )
        if payload.claim_ids:
            wanted = set(payload.claim_ids)
            analytics = {
                **analytics,
                "claims": [c for c in analytics["claims"] if c.get("id") in wanted],
            }
        profile = sess.get("profile") or {}
        pdf_bytes = build_spend_analysis_pdf(
            analytics=analytics,
            start_date=payload.start_date,
            end_date=payload.end_date,
            user_email=sess.get("email"),
            user_name=profile.get("name"),
        )
        return StreamingResponse(
            iter([pdf_bytes]),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="CommuteKit_Spend_Analysis_{slug}.pdf"'},
        )
    zip_bytes, xlsx_bytes, csv_bytes, _ = export_claim_package(
        user_email=sess.get("email"),
        claim_ids=payload.claim_ids or None,
        start_date=payload.start_date,
        end_date=payload.end_date,
        category=payload.category,
        provider=payload.provider,
        pickup_query=payload.pickup,
        drop_query=payload.drop,
        schedule_mode=payload.schedule_mode,
        direction=payload.direction,
        search=payload.search,
    )
    if fmt == "zip":
        return StreamingResponse(
            iter([zip_bytes]),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="Claim_Package_{slug}.zip"'},
        )
    if fmt == "xlsx":
        return StreamingResponse(
            iter([xlsx_bytes]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="Reimbursement_Claim_{slug}.xlsx"'},
        )
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="Reimbursement_Claim_{slug}.csv"'},
    )


@app.get("/api/runs")
def recent_runs(sess: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
    if is_public_mode():
        raise HTTPException(status_code=403, detail="Audit logs are hidden in public mode.")
    return {"runs": get_recent_lifecycle_runs(limit=25)}
