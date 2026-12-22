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


def build_mcp_server():
    """Optional FastMCP server wrapper for MCP clients."""
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("tomato-ai-readonly")

    @server.tool(name="get_top_spending_teams")
    def _tool(date: str, timezone: str = "Asia/Kolkata", limit: int = 10) -> dict[str, Any]:
        return get_top_spending_teams(date=date, tz=timezone, limit=limit)

    return server


if __name__ == "__main__":
    build_mcp_server().run()
