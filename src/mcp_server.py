"""CommuteKit Phase 1 Local MCP Server (stdio).

Exposes read-only claim queries, spending summaries, and local claim exports
to MCP-compatible tools (Claude Desktop, Cursor, VS Code Copilot, Antigravity, etc.).

Usage (local only):
    pip install mcp
    python -m src.mcp_server

Security notes:
- Designed strictly for local single-user mode (PUBLIC_MODE=false).
- Refuses to start when PUBLIC_MODE=true so per-user cloud workspaces are never exposed.
- Exposes no destructive account/delete tools.
- Writes exported files only inside the local workspace `data/exports/` directory.
"""
from __future__ import annotations

from datetime import date, timedelta
import os
from pathlib import Path
from typing import Any

from src.fetcher import sanitize_filename
from src.service import (
    export_claim_package,
    get_workspace_paths,
    is_public_mode,
    load_env_file,
    query_claims_and_analytics,
)

_ALLOWED_EXPORT_FORMATS = {"zip", "xlsx", "csv"}
_ALLOWED_CATEGORIES = {"all", "commute", "broadband"}
_MAX_LIST_LIMIT = 200


def _parse_iso_date(value: str | None, field_name: str) -> date | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name} '{raw}'. Expected YYYY-MM-DD.") from exc


def _resolve_local_user_email() -> str | None:
    """Returns None in local single-user mode; raises in PUBLIC_MODE."""
    if is_public_mode():
        raise RuntimeError(
            "Local stdio MCP server is disabled when PUBLIC_MODE=true. "
            "Use per-user authenticated Streamable HTTP for multi-user deployments."
        )
    return None


def tool_list_claims(
    start_date: str | None = None,
    end_date: str | None = None,
    category: str = "all",
    provider: str = "all",
    pickup_query: str = "",
    drop_query: str = "",
    search: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Lists filtered, deduplicated commute & broadband claims from the local workspace."""
    user_email = _resolve_local_user_email()
    cat = (category or "all").strip().lower()
    if cat not in _ALLOWED_CATEGORIES:
        raise ValueError(f"Invalid category '{category}'. Expected one of: all, commute, broadband.")

    s_dt = _parse_iso_date(start_date, "start_date")
    e_dt = _parse_iso_date(end_date, "end_date")
    if s_dt and e_dt and s_dt > e_dt:
        raise ValueError("start_date cannot be after end_date.")

    safe_limit = max(1, min(int(limit), _MAX_LIST_LIMIT))
    result = query_claims_and_analytics(
        user_email=user_email,
        start_date=s_dt,
        end_date=e_dt,
        category=cat,
        provider=(provider or "all").strip() or "all",
        pickup_query=(pickup_query or "").strip(),
        drop_query=(drop_query or "").strip(),
        search=(search or "").strip(),
    )
    claims = result.get("claims", [])
    return {
        "total_matched": len(claims),
        "returned": min(len(claims), safe_limit),
        "filters": result.get("filters", {}),
        "summary": result.get("summary", {}),
        "claims": claims[:safe_limit],
    }


def tool_get_spend_summary(
    start_date: str | None = None,
    end_date: str | None = None,
    category: str = "all",
    provider: str = "all",
) -> dict[str, Any]:
    """Returns KPI spend totals, GST split, provider share, and top route corridors."""
    user_email = _resolve_local_user_email()
    cat = (category or "all").strip().lower()
    if cat not in _ALLOWED_CATEGORIES:
        raise ValueError(f"Invalid category '{category}'. Expected one of: all, commute, broadband.")

    s_dt = _parse_iso_date(start_date, "start_date")
    e_dt = _parse_iso_date(end_date, "end_date")
    if s_dt and e_dt and s_dt > e_dt:
        raise ValueError("start_date cannot be after end_date.")

    result = query_claims_and_analytics(
        user_email=user_email,
        start_date=s_dt,
        end_date=e_dt,
        category=cat,
        provider=(provider or "all").strip() or "all",
    )
    charts = result.get("charts", {})
    return {
        "filters": result.get("filters", {}),
        "summary": result.get("summary", {}),
        "by_provider": charts.get("by_provider", []),
        "by_category": charts.get("by_category", []),
        "top_routes": charts.get("by_route", []),
        "monthly": charts.get("monthly", []),
    }


def tool_export_claim_package(
    format: str = "zip",
    start_date: str | None = None,
    end_date: str | None = None,
    category: str = "all",
    provider: str = "all",
    pickup_query: str = "",
    drop_query: str = "",
    search: str = "",
    claim_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Builds a claim package (.zip, .xlsx, or .csv) and saves it under local data/exports/."""
    user_email = _resolve_local_user_email()
    fmt = (format or "zip").strip().lower()
    if fmt not in _ALLOWED_EXPORT_FORMATS:
        raise ValueError(f"Invalid format '{format}'. Expected one of: zip, xlsx, csv.")

    cat = (category or "all").strip().lower()
    if cat not in _ALLOWED_CATEGORIES:
        raise ValueError(f"Invalid category '{category}'. Expected one of: all, commute, broadband.")

    today = date.today()
    s_dt = _parse_iso_date(start_date, "start_date") or (today - timedelta(days=365))
    e_dt = _parse_iso_date(end_date, "end_date") or today
    if s_dt > e_dt:
        raise ValueError("start_date cannot be after end_date.")

    zip_bytes, xlsx_bytes, csv_bytes, count = export_claim_package(
        user_email=user_email,
        claim_ids=claim_ids or None,
        start_date=s_dt,
        end_date=e_dt,
        category=cat,
        provider=(provider or "all").strip() or "all",
        pickup_query=(pickup_query or "").strip(),
        drop_query=(drop_query or "").strip(),
        search=(search or "").strip(),
    )

    payload_map = {
        "zip": zip_bytes,
        "xlsx": xlsx_bytes,
        "csv": csv_bytes,
    }
    data = payload_map[fmt]

    workspace = get_workspace_paths(user_email)
    exports_dir = workspace["data_dir"] / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    raw_name = f"commutekit_{s_dt.isoformat()}_to_{e_dt.isoformat()}.{fmt}"
    out_path = exports_dir / sanitize_filename(raw_name)
    out_path.write_bytes(data)
    try:
        os.chmod(out_path, 0o600)
    except OSError:
        pass

    return {
        "format": fmt,
        "claim_count": count,
        "bytes": len(data),
        "file_path": str(out_path.resolve()),
    }


def build_mcp_server() -> Any:
    """Builds and returns a FastMCP server instance with CommuteKit local tools."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "The optional 'mcp' package is not installed. "
            "Install it locally with: pip install mcp"
        ) from exc

    mcp = FastMCP("CommuteKit")

    @mcp.tool()
    def list_claims(
        start_date: str | None = None,
        end_date: str | None = None,
        category: str = "all",
        provider: str = "all",
        pickup_query: str = "",
        drop_query: str = "",
        search: str = "",
        limit: int = 50,
    ) -> dict[str, Any]:
        """List filtered commute and broadband claims (dates in YYYY-MM-DD)."""
        return tool_list_claims(
            start_date=start_date,
            end_date=end_date,
            category=category,
            provider=provider,
            pickup_query=pickup_query,
            drop_query=drop_query,
            search=search,
            limit=limit,
        )

    @mcp.tool()
    def get_spend_summary(
        start_date: str | None = None,
        end_date: str | None = None,
        category: str = "all",
        provider: str = "all",
    ) -> dict[str, Any]:
        """Get spending totals, GST split, provider share, and top route corridors."""
        return tool_get_spend_summary(
            start_date=start_date,
            end_date=end_date,
            category=category,
            provider=provider,
        )

    @mcp.tool()
    def export_claim_report(
        format: str = "zip",
        start_date: str | None = None,
        end_date: str | None = None,
        category: str = "all",
        provider: str = "all",
        pickup_query: str = "",
        drop_query: str = "",
        search: str = "",
        claim_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Export filtered claims to a local .zip, .xlsx, or .csv file inside data/exports/."""
        return tool_export_claim_package(
            format=format,
            start_date=start_date,
            end_date=end_date,
            category=category,
            provider=provider,
            pickup_query=pickup_query,
            drop_query=drop_query,
            search=search,
            claim_ids=claim_ids,
        )

    return mcp


def main() -> None:
    load_env_file()
    _resolve_local_user_email()
    server = build_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
