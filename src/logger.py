from __future__ import annotations

import datetime
import getpass
import json
import logging
import os
import socket
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
MODULE_LOG_DIR = LOG_DIR / "modules"
AUDIT_LOG_FILE = LOG_DIR / "audit.log"
LIFECYCLE_JSONL_FILE = LOG_DIR / "lifecycle.jsonl"

_CONFIGURED_LOGGERS: set[str] = set()
_LOCK = threading.Lock()
_RUN_STORAGE = threading.local()


def get_log_timezone() -> datetime.tzinfo:
    """Returns the configured timezone for logs. Defaults to Asia/Kolkata."""
    tz_name = os.environ.get("LOG_TIMEZONE") or os.environ.get("APP_TIMEZONE") or "Asia/Kolkata"
    try:
        return ZoneInfo(tz_name)
    except Exception:
        try:
            return ZoneInfo("UTC")
        except Exception:
            return datetime.timezone.utc


def current_local_datetime() -> datetime.datetime:
    """Returns current datetime localized to configured timezone."""
    return datetime.datetime.now(get_log_timezone())


class LocalizedFormatter(logging.Formatter):
    """Custom logging formatter that renders timestamps in the user's localized timezone with %Z."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        tz = get_log_timezone()
        dt = datetime.datetime.fromtimestamp(record.created, tz=datetime.timezone.utc).astimezone(tz)
        if datefmt:
            return dt.strftime(datefmt)
        return dt.strftime("%Y-%m-%d %H:%M:%S %Z")


class RunContextFilter(logging.Filter):
    """Injects current run_id, system user, and run source into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = getattr(_RUN_STORAGE, "context", None)
        if ctx is not None:
            record.run_id = getattr(ctx, "run_id", "idle")
            record.user = getattr(ctx, "user", getpass.getuser())
            record.source = getattr(ctx, "source", "cli")
        else:
            record.run_id = "idle"
            try:
                record.user = getpass.getuser()
            except Exception:
                record.user = "user"
            record.source = "sys"
        return True


def tighten_permissions(path: Path, is_dir: bool = False) -> None:
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError:
        pass


@dataclass
class RunContext:
    run_id: str
    user: str
    source: str
    host: str
    action: str
    start_time: str
    start_epoch: float = field(default_factory=time.time)
    end_time: str | None = None
    status: str = "RUNNING"
    items_count: int = 0
    total_amount_inr: float = 0.0
    duration_seconds: float = 0.0
    details: str = ""
    extra: dict = field(default_factory=dict)


def get_active_run_context() -> RunContext | None:
    return getattr(_RUN_STORAGE, "context", None)


def start_lifecycle_run(
    action: str,
    source: str = "cli",
    extra: dict | None = None,
) -> RunContext:
    """Begins a new lifecycle run, binds it to the current thread, and logs lifecycle start banners."""
    now = current_local_datetime()
    start_epoch = time.time()
    run_short_id = uuid.uuid4().hex[:6]
    run_id = f"run_{now.strftime('%Y%m%d_%H%M%S')}_{run_short_id}"

    try:
        user = getpass.getuser()
    except Exception:
        user = "user"

    try:
        host = socket.gethostname()
    except Exception:
        host = "localhost"

    ctx = RunContext(
        run_id=run_id,
        user=user,
        source=source,
        host=host,
        action=action,
        start_time=now.strftime("%Y-%m-%d %H:%M:%S %Z"),
        start_epoch=start_epoch,
        extra=extra or {},
    )
    _RUN_STORAGE.context = ctx

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    MODULE_LOG_DIR.mkdir(parents=True, exist_ok=True)
    tighten_permissions(LOG_DIR, is_dir=True)
    tighten_permissions(MODULE_LOG_DIR, is_dir=True)

    banner = (
        f"\n{'='*75}\n"
        f"[LIFECYCLE START] Run ID: {run_id} | User: {user} | Source: {source} | Host: {host} | Action: {action}\n"
        f"Time: {ctx.start_time}\n"
        f"{'='*75}"
    )

    with _LOCK:
        with AUDIT_LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(banner + "\n")
        tighten_permissions(AUDIT_LOG_FILE, is_dir=False)

    app_logger = get_module_logger("main")
    app_logger.info(banner)

    return ctx


def end_lifecycle_run(
    ctx: RunContext,
    status: str = "SUCCESS",
    items_count: int = 0,
    total_amount_inr: float = 0.0,
    details: str = "",
) -> None:
    """Ends the lifecycle run, computes duration, logs lifecycle end banner, and writes audit record."""
    now = current_local_datetime()
    ctx.end_time = now.strftime("%Y-%m-%d %H:%M:%S %Z")
    ctx.status = status
    ctx.items_count = items_count
    ctx.total_amount_inr = total_amount_inr
    ctx.details = details
    ctx.duration_seconds = round(time.time() - ctx.start_epoch, 2)

    banner = (
        f"\n{'='*75}\n"
        f"[LIFECYCLE END] Run ID: {ctx.run_id} | Status: {status} | Duration: {ctx.duration_seconds}s | Items: {items_count} | Amount: INR {total_amount_inr:,.2f}\n"
        f"End Time: {ctx.end_time}" + (f" | Details: {details}" if details else "") + "\n"
        f"{'='*75}"
    )

    with _LOCK:
        with AUDIT_LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(banner + "\n")
        tighten_permissions(AUDIT_LOG_FILE, is_dir=False)

        export_data = asdict(ctx)
        export_data.pop("start_epoch", None)
        with LIFECYCLE_JSONL_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(export_data) + "\n")
        tighten_permissions(LIFECYCLE_JSONL_FILE, is_dir=False)

    app_logger = get_module_logger("main")
    app_logger.info(banner)

    _RUN_STORAGE.context = None


def get_recent_lifecycle_runs(limit: int = 30) -> list[dict]:
    """Reads the last N execution lifecycle records from lifecycle.jsonl in reverse chronological order."""
    if not LIFECYCLE_JSONL_FILE.exists():
        return []
    records: list[dict] = []
    try:
        with LIFECYCLE_JSONL_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        records.append(json.loads(line))
                    except Exception:
                        pass
        return records[-limit:][::-1]
    except Exception:
        return []


def read_module_log(module_name: str, max_lines: int = 150) -> str:
    """Reads the most recent log lines for a specific module or audit log."""
    if module_name == "audit":
        target = AUDIT_LOG_FILE
    else:
        clean = module_name.removeprefix("claim_agent.").removeprefix("src.").strip()
        target = MODULE_LOG_DIR / f"{clean}.log"

    if not target.exists():
        return f"No log file found for '{module_name}'."

    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:])
    except Exception as exc:
        return f"Error reading log file: {exc}"


def get_module_logger(module_name: str, log_dir: Path = MODULE_LOG_DIR) -> logging.Logger:
    clean_name = module_name.removeprefix("src.").strip() or "app"
    logger_name = f"claim_agent.{clean_name}"
    logger = logging.getLogger(logger_name)

    if logger_name in _CONFIGURED_LOGGERS:
        return logger

    log_dir.mkdir(parents=True, exist_ok=True)
    tighten_permissions(log_dir.parent, is_dir=True)
    tighten_permissions(log_dir, is_dir=True)

    log_file = log_dir / f"{clean_name}.log"
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    tighten_permissions(log_file, is_dir=False)

    formatter = LocalizedFormatter(
        fmt="%(asctime)s | %(levelname)-7s | [%(run_id)s] [%(user)s@%(source)s] | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S %Z",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(RunContextFilter())

    logger.setLevel(logging.INFO)
    logger.addHandler(file_handler)
    logger.propagate = False

    _CONFIGURED_LOGGERS.add(logger_name)
    return logger
