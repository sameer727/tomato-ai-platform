"""B3: Read-only MCP server exposing get_top_spending_teams(date, timezone, limit)."""
from __future__ import annotations

from datetime import datetime, time as dtime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from packages.storage.db import TomatoDB, get_db


def compute_local_day_utc_range(date_str: str, tz_name: str = "Asia/Kolkata") -> tuple[str, str]:
    """Convert a local calendar date (YYYY-MM-DD) in tz_name into a half-open UTC ISO range."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        if tz_name == "Asia/Kolkata":
            tz = timezone(timedelta(hours=5, minutes=30))  # type: ignore[assignment]
        elif tz_name.upper() in ("UTC", "Z"):
            tz = timezone.utc  # type: ignore[assignment]
        else:
            raise
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    start_local = datetime.combine(d, dtime.min, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc).isoformat(), end_local.astimezone(timezone.utc).isoformat()


def get_top_spending_teams(
    date: str,
    tz: str = "Asia/Kolkata",
    limit: int = 10,
    db: TomatoDB | None = None,
) -> dict[str, Any]:
    """Read-only analytical query returning settled INR spend per team for a local day."""
    safe_limit = max(1, min(int(limit), 50))
    start_utc, end_utc = compute_local_day_utc_range(date, tz)
    target_db = db or get_db()
    with target_db.read() as conn:
        rows = conn.execute(
            """
            SELECT l.team_id, COALESCE(t.name, l.team_id) AS team_name,
                   SUM(l.cost_inr) AS spend_inr, SUM(l.total_tokens) AS total_tokens,
                   COUNT(*) AS billable_attempts
            FROM usage_ledger l
            LEFT JOIN teams t ON t.id = l.team_id
            WHERE l.charge_status = 'settled'
              AND l.injected = 0
              AND l.created_at >= ?
              AND l.created_at < ?
            GROUP BY l.team_id
            ORDER BY spend_inr DESC, team_name ASC
            LIMIT ?
            """,
            (start_utc, end_utc, safe_limit),
        ).fetchall()
    return {
        "date": date,
        "timezone": tz,
        "utc_range": {"start": start_utc, "end": end_utc},
        "currency": "INR",
        "teams": [
            {
                "team_id": r["team_id"],
                "team_name": r["team_name"],
                "spend_inr": round(float(r["spend_inr"] or 0.0), 6),
                "total_tokens": int(r["total_tokens"] or 0),
                "billable_attempts": int(r["billable_attempts"] or 0),
            }
            for r in rows
        ],
    }


def get_provider_error_rates(
    date: str,
    tz: str = "Asia/Kolkata",
    db: TomatoDB | None = None,
) -> dict[str, Any]:
    """Read-only parameterized query returning per-provider error rates for a local day."""
    start_utc, end_utc = compute_local_day_utc_range(date, tz)
    target_db = db or get_db()
    with target_db.read() as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(selected_provider, 'unknown') AS provider,
                   COUNT(*) AS total_requests,
                   SUM(CASE WHEN status_code >= 400 OR outcome != 'success' THEN 1 ELSE 0 END) AS error_requests
            FROM traces
            WHERE created_at >= ? AND created_at < ?
            GROUP BY provider
            ORDER BY error_requests DESC, provider ASC
            """,
            (start_utc, end_utc),
        ).fetchall()
    return {
        "date": date,
        "timezone": tz,
        "utc_range": {"start": start_utc, "end": end_utc},
        "providers": [
            {
                "provider": r["provider"],
                "total_requests": int(r["total_requests"] or 0),
                "error_requests": int(r["error_requests"] or 0),
                "error_rate": round(float(r["error_requests"] or 0) / max(1, int(r["total_requests"] or 1)), 4),
            }
            for r in rows
        ],
    }


def get_lowest_remaining_budgets(
    limit: int = 10,
    period: str | None = None,
    db: TomatoDB | None = None,
) -> dict[str, Any]:
    """Read-only query returning teams closest to exhausting their INR budget."""
    from packages.contracts.security import current_period

    safe_limit = max(1, min(int(limit), 50))
    p = period or current_period()
    target_db = db or get_db()
    with target_db.read() as conn:
        rows = conn.execute(
            """
            SELECT b.team_id, COALESCE(t.name, b.team_id) AS team_name,
                   b.budget_inr, b.spent_inr, b.held_inr,
                   (b.budget_inr - b.spent_inr - b.held_inr) AS remaining_inr
            FROM budget_periods b
            LEFT JOIN teams t ON t.id = b.team_id
            WHERE b.period = ?
            ORDER BY remaining_inr ASC, team_name ASC
            LIMIT ?
            """,
            (p, safe_limit),
        ).fetchall()
    return {
        "period": p,
        "currency": "INR",
        "teams": [
            {
                "team_id": r["team_id"],
                "team_name": r["team_name"],
                "budget_inr": round(float(r["budget_inr"] or 0.0), 4),
                "spent_inr": round(float(r["spent_inr"] or 0.0), 6),
                "held_inr": round(float(r["held_inr"] or 0.0), 6),
                "remaining_inr": round(float(r["remaining_inr"] or 0.0), 4),
            }
            for r in rows
        ],
    }


def get_cache_hit_rate(
    date: str,
    tz: str = "Asia/Kolkata",
    db: TomatoDB | None = None,
) -> dict[str, Any]:
    """Read-only query returning cache hit/miss/bypass counts and hit rate for a local day."""
    start_utc, end_utc = compute_local_day_utc_range(date, tz)
    target_db = db or get_db()
    with target_db.read() as conn:
        rows = conn.execute(
            """
            SELECT cache_status, COUNT(*) AS cnt
            FROM traces
            WHERE created_at >= ? AND created_at < ?
            GROUP BY cache_status
            """,
            (start_utc, end_utc),
        ).fetchall()
    counts = {str(r["cache_status"]): int(r["cnt"] or 0) for r in rows}
    hits = counts.get("hit", 0)
    misses = counts.get("miss", 0)
    eligible = hits + misses
    return {
        "date": date,
        "timezone": tz,
        "utc_range": {"start": start_utc, "end": end_utc},
        "hits": hits,
        "misses": misses,
        "bypass": counts.get("bypass", 0),
        "hit_rate_eligible": round(hits / eligible, 4) if eligible > 0 else 0.0,
        "hit_rate_total": round(hits / max(1, sum(counts.values())), 4) if counts else 0.0,
    }


def get_model_latency_stats(
    date: str,
    tz: str = "Asia/Kolkata",
    db: TomatoDB | None = None,
) -> dict[str, Any]:
    """Read-only query returning average latency and request count per model for a local day."""
    start_utc, end_utc = compute_local_day_utc_range(date, tz)
    target_db = db or get_db()
    with target_db.read() as conn:
        rows = conn.execute(
            """
            SELECT selected_model, selected_provider,
                   COUNT(*) AS requests,
                   AVG(total_latency_ms) AS avg_latency_ms,
                   AVG(overhead_ms) AS avg_overhead_ms
            FROM traces
            WHERE created_at >= ? AND created_at < ?
              AND selected_model IS NOT NULL
              AND outcome = 'success'
            GROUP BY selected_model, selected_provider
            ORDER BY avg_latency_ms ASC
            """,
            (start_utc, end_utc),
        ).fetchall()
    return {
        "date": date,
        "timezone": tz,
        "utc_range": {"start": start_utc, "end": end_utc},
        "models": [
            {
                "model": r["selected_model"],
                "provider": r["selected_provider"],
                "requests": int(r["requests"] or 0),
                "avg_latency_ms": round(float(r["avg_latency_ms"] or 0.0), 2),
                "avg_overhead_ms": round(float(r["avg_overhead_ms"] or 0.0), 2) if r["avg_overhead_ms"] is not None else None,
            }
            for r in rows
        ],
    }


def build_mcp_server():
    """MCP server wrapper compatible with both mcp>=2 (MCPServer) and mcp 1.x (FastMCP)."""
    try:
        from mcp.server.mcpserver import MCPServer as _ServerCls
    except ImportError:
        from mcp.server.fastmcp import FastMCP as _ServerCls  # type: ignore[no-redef]

    server = _ServerCls("tomato-ai-readonly")

    @server.tool(name="get_top_spending_teams")
    def _top_spend(date: str, timezone: str = "Asia/Kolkata", limit: int = 10) -> dict[str, Any]:
        return get_top_spending_teams(date=date, tz=timezone, limit=limit)

    @server.tool(name="get_provider_error_rates")
    def _err_rates(date: str, timezone: str = "Asia/Kolkata") -> dict[str, Any]:
        return get_provider_error_rates(date=date, tz=timezone)

    @server.tool(name="get_lowest_remaining_budgets")
    def _low_budgets(limit: int = 10, period: str | None = None) -> dict[str, Any]:
        return get_lowest_remaining_budgets(limit=limit, period=period)

    @server.tool(name="get_cache_hit_rate")
    def _cache_rate(date: str, timezone: str = "Asia/Kolkata") -> dict[str, Any]:
        return get_cache_hit_rate(date=date, tz=timezone)

    @server.tool(name="get_model_latency_stats")
    def _model_lat(date: str, timezone: str = "Asia/Kolkata") -> dict[str, Any]:
        return get_model_latency_stats(date=date, tz=timezone)

    return server


if __name__ == "__main__":
    build_mcp_server().run()
