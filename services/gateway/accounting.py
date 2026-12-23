"""M3: Concurrent INR & token reservations with atomic idempotent settlement."""
from __future__ import annotations

import uuid
from typing import Any

from packages.contracts.config import ModelCatalogEntry, get_settings
from packages.contracts.models import NormalizedUsage, TomatoError, compute_cost_inr
from packages.contracts.security import current_period, utc_now_iso
from packages.storage.db import TomatoDB


def estimate_prompt_tokens(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> int:
    """Conservative character-based estimator (+25% margin) without external tokenizer deps."""
    total_chars = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            for p in content:
                if isinstance(p, dict):
                    total_chars += len(str(p.get("text", "")))
        if m.get("tool_calls"):
            total_chars += len(str(m["tool_calls"]))
        total_chars += 16
    if tools:
        total_chars += len(str(tools))
    return max(8, int((total_chars / 3.5) * 1.25))


def reserve_attempt(
    db: TomatoDB,
    *,
    request_id: str,
    team_id: str,
    model: ModelCatalogEntry,
    estimated_input_tokens: int,
    max_output_tokens: int,
    usd_inr: float,
    period: str | None = None,
    fixed_hold_inr: float | None = None,
) -> dict[str, Any]:
    """Atomically reserve tokens and INR before upstream dispatch.

    Releases the DB lock immediately after commit (never held across provider I/O).
    Raises 429 budget_exceeded or token_budget_exceeded if the hold does not fit.
    """
    p = period or current_period()
    attempt_id = f"att_{uuid.uuid4().hex[:14]}"
    hold_tokens = int(estimated_input_tokens + max_output_tokens)
    if fixed_hold_inr is not None:
        hold_inr = float(fixed_hold_inr)
    else:
        est_usage = NormalizedUsage(
            prompt_tokens=estimated_input_tokens,
            completion_tokens=max_output_tokens,
            total_tokens=hold_tokens,
            estimated=True,
        )
        hold_inr = compute_cost_inr(
            est_usage,
            model.pricing_per_million.model_dump(),
            usd_inr,
            model.currency,
        )
    now = utc_now_iso()

    with db.tx() as conn:
        updated = conn.execute(
            """
            UPDATE budget_periods
            SET held_inr = held_inr + ?, held_tokens = held_tokens + ?
            WHERE team_id = ? AND period = ?
              AND budget_inr > 0
              AND spent_inr + held_inr + ? <= budget_inr + 1e-12
              AND token_budget > 0
              AND spent_tokens + held_tokens + ? <= token_budget
            """,
            (hold_inr, hold_tokens, team_id, p, hold_inr, hold_tokens),
        )
        if updated.rowcount == 0:
            db.ensure_budget_period(conn, team_id, p)
            updated = conn.execute(
                """
                UPDATE budget_periods
                SET held_inr = held_inr + ?, held_tokens = held_tokens + ?
                WHERE team_id = ? AND period = ?
                  AND budget_inr > 0
                  AND spent_inr + held_inr + ? <= budget_inr + 1e-12
                  AND token_budget > 0
                  AND spent_tokens + held_tokens + ? <= token_budget
                """,
                (hold_inr, hold_tokens, team_id, p, hold_inr, hold_tokens),
            )
        if updated.rowcount == 0:
            bp = conn.execute(
                "SELECT * FROM budget_periods WHERE team_id = ? AND period = ?",
                (team_id, p),
            ).fetchone()
            if bp is None:
                raise TomatoError(429, "budget_exceeded", "Team budget is not configured for this billing period.", error_type="rate_limit_error")
            if float(bp["budget_inr"]) <= 0.0 or float(bp["spent_inr"]) + float(bp["held_inr"]) + hold_inr > float(bp["budget_inr"]) + 1e-12:
                raise TomatoError(
                    429,
                    "budget_exceeded",
                    "This team has reached its INR spending limit for the current billing period.",
                    error_type="rate_limit_error",
                )
            raise TomatoError(
                429,
                "token_budget_exceeded",
                "This team has reached its token budget for the current billing period.",
                error_type="rate_limit_error",
            )
        conn.execute(
            """
            INSERT INTO reservations
                (attempt_id, request_id, team_id, period, held_inr, held_tokens,
                 status, provider, model_alias, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'held', ?, ?, ?)
            """,
            (attempt_id, request_id, team_id, p, hold_inr, hold_tokens, model.provider, model.alias, now),
        )

    return {
        "attempt_id": attempt_id,
        "period": p,
        "held_inr": hold_inr,
        "held_tokens": hold_tokens,
    }


def settle_attempt(
    db: TomatoDB,
    *,
    attempt_id: str,
    request_id: str,
    team_id: str,
    key_id: str | None,
    model: ModelCatalogEntry,
    usage: NormalizedUsage,
    usd_inr: float,
    catalog_version: str,
    charge_status: str = "settled",
    injected: bool = False,
    is_shadow: bool = False,
    override_cost_inr: float | None = None,
    provisional_if_unknown: bool = False,
) -> float:
    """Idempotently settle a reservation into the immutable usage_ledger.

    Duplicate calls for the same attempt_id are a no-op.
    """
    cost_inr = (
        float(override_cost_inr)
        if override_cost_inr is not None
        else compute_cost_inr(usage, model.pricing_per_million.model_dump(), usd_inr, model.currency)
    )
    now = utc_now_iso()

    with db.tx() as conn:
        res = conn.execute("SELECT * FROM reservations WHERE attempt_id = ?", (attempt_id,)).fetchone()
        if res is None or res["status"] != "held":
            return 0.0

        held_inr = float(res["held_inr"])
        held_tokens = int(res["held_tokens"])
        period = str(res["period"])

        if provisional_if_unknown:
            # Unknown stream usage: retain the bounded provisional hold for reconciliation.
            conn.execute(
                "UPDATE reservations SET status = 'provisional' WHERE attempt_id = ?",
                (attempt_id,),
            )
        else:
            conn.execute(
                """
                UPDATE reservations SET status = ?, settled_at = ? WHERE attempt_id = ?
                """,
                (charge_status, now, attempt_id),
            )
            conn.execute(
                """
                UPDATE budget_periods
                SET held_inr = CASE WHEN held_inr - ? < 0 THEN 0.0 ELSE held_inr - ? END,
                    held_tokens = CASE WHEN held_tokens - ? < 0 THEN 0 ELSE held_tokens - ? END,
                    spent_inr = spent_inr + ?,
                    spent_tokens = spent_tokens + ?
                WHERE team_id = ? AND period = ?
                """,
                (held_inr, held_inr, held_tokens, held_tokens, cost_inr, int(usage.total_tokens), team_id, period),
            )
        conn.execute(
            """
            INSERT OR IGNORE INTO usage_ledger
                (attempt_id, request_id, team_id, key_id, period, provider, model_alias,
                 upstream_model, prompt_tokens, completion_tokens, total_tokens,
                 cached_prompt_tokens, cache_creation_tokens, cache_read_tokens,
                 cost_inr, usd_inr, catalog_version, charge_status, injected, is_shadow, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attempt_id,
                request_id,
                team_id,
                key_id,
                period,
                model.provider,
                model.alias,
                model.upstream_id,
                int(usage.prompt_tokens),
                int(usage.completion_tokens),
                int(usage.total_tokens),
                int(usage.cached_prompt_tokens),
                int(usage.cache_creation_tokens),
                int(usage.cache_read_tokens),
                cost_inr,
                float(usd_inr),
                catalog_version,
                charge_status,
                1 if injected else 0,
                1 if is_shadow else 0,
                now,
            ),
        )
        if key_id:
            conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (now, key_id))

    return cost_inr


def release_attempt(db: TomatoDB, *, attempt_id: str) -> None:
    """Release an unbilled hold idempotently (e.g. pre-dispatch failure or injected skip)."""
    now = utc_now_iso()
    with db.tx() as conn:
        res = conn.execute("SELECT * FROM reservations WHERE attempt_id = ?", (attempt_id,)).fetchone()
        if res is None or res["status"] != "held":
            return
        conn.execute(
            "UPDATE reservations SET status = 'released', settled_at = ? WHERE attempt_id = ?",
            (now, attempt_id),
        )
        conn.execute(
            """
            UPDATE budget_periods
            SET held_inr = CASE WHEN held_inr - ? < 0 THEN 0.0 ELSE held_inr - ? END,
                held_tokens = CASE WHEN held_tokens - ? < 0 THEN 0 ELSE held_tokens - ? END
            WHERE team_id = ? AND period = ?
            """,
            (
                float(res["held_inr"]),
                float(res["held_inr"]),
                int(res["held_tokens"]),
                int(res["held_tokens"]),
                str(res["team_id"]),
                str(res["period"]),
            ),
        )
