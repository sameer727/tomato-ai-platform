"""M6: Durable, quota-aware 2x2 evaluation worker comparing two prompt versions × two models."""
from __future__ import annotations

import asyncio
import json
import math
import random
import time
import uuid
from typing import Any

import httpx

from packages.contracts.config import get_settings, load_catalog
from packages.contracts.models import TomatoError
from packages.contracts.security import utc_now_iso
from packages.storage.db import TomatoDB, get_db


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f, c = math.floor(k), math.ceil(k)
    return round(s[f] * (c - k) + s[c] * (k - f), 1) if f != c else round(s[int(k)], 1)


def _parse_retry_after(header_val: str | None) -> float | None:
    if not header_val:
        return None
    raw = header_val.strip()
    try:
        secs = float(raw)
        return secs if secs > 0 else None
    except ValueError:
        return None


def _classify_http_failure(status_code: int, body_text: str, retry_after: float | None) -> tuple[str, bool]:
    """Return ``(error_kind, retryable)`` separating daily quota, rate limit, and transport failures."""
    lowered = body_text.lower()
    if any(tok in lowered for tok in ("exhausted daily quota", "daily quota", "perdayperproject", "requestsperday")):
        return "daily_quota", False
    if retry_after is not None and retry_after >= 300.0 and (status_code == 429 or "rate limited" in lowered or "quota" in lowered):
        return "daily_quota", False
    if status_code == 429 or (status_code == 503 and ("rate limited" in lowered or "quota" in lowered)):
        return "rate_limit", True
    if status_code == 503 and "breaker_open" in lowered:
        return "rate_limit", True
    if status_code in (500, 502, 503, 504):
        return "transport", True
    return "transport", False


class _SharedQuotaPacer:
    """Async interval pacer shared across models that draw from the same provider quota."""

    def __init__(self, rpm: int) -> None:
        self.rpm = max(0, int(rpm))
        self._min_interval = (60.0 / self.rpm) if self.rpm > 0 else 0.0
        self._locks: dict[str, asyncio.Lock] = {}
        self._next_allowed: dict[str, float] = {}

    def _lock_for(self, bucket: str) -> asyncio.Lock:
        lock = self._locks.get(bucket)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[bucket] = lock
        return lock

    async def wait_turn(self, bucket: str) -> None:
        if self._min_interval <= 0 and bucket not in self._next_allowed:
            return
        async with self._lock_for(bucket):
            now = time.monotonic()
            target = self._next_allowed.get(bucket, now)
            delay = target - now
            if delay > 0:
                await asyncio.sleep(delay)
                now = time.monotonic()
            if self._min_interval > 0:
                self._next_allowed[bucket] = max(now, target) + self._min_interval
            else:
                self._next_allowed.pop(bucket, None)

    async def defer(self, bucket: str, seconds: float) -> None:
        if seconds <= 0:
            return
        async with self._lock_for(bucket):
            until = time.monotonic() + seconds
            if until > self._next_allowed.get(bucket, 0.0):
                self._next_allowed[bucket] = until


def _resolve_quota_bucket(model_alias: str, settings: Any) -> str:
    """Group aliases sharing one provider into one shared quota bucket.

    Reads the catalog directly rather than ``get_active_models`` so keyless
    ``control`` / ``eval_worker`` containers still coalesce models on one provider.
    Unknown aliases fall back to one shared ``global`` bucket so pacing stays strict.
    """
    try:
        for m in load_catalog(settings.model_catalog_path).models:
            if m.alias == model_alias:
                return f"provider:{m.provider}"
    except Exception:
        pass
    return "global"


async def run_eval_job(
    run_id: str,
    gateway_base_url: str | None = None,
    *,
    rpm: int | None = None,
    concurrency: int | None = None,
    max_retries: int | None = None,
    retry_base_seconds: float | None = None,
    resume: bool = True,
) -> None:
    """Execute (or resume) a 2x2 evaluation through the gateway with quota-aware pacing."""
    settings = get_settings()
    db = get_db()
    gw = (gateway_base_url or settings.internal_gateway_url).rstrip("/")
    chat_url = f"{gw}/chat/completions"

    effective_rpm = settings.eval_rpm if rpm is None else int(rpm)
    effective_concurrency = max(1, settings.eval_concurrency if concurrency is None else int(concurrency))
    effective_retries = max(0, settings.eval_max_retries if max_retries is None else int(max_retries))
    effective_base = max(0.05, settings.eval_retry_base_seconds if retry_base_seconds is None else float(retry_base_seconds))

    with db.read() as conn:
        run = conn.execute("SELECT * FROM eval_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            return
        cases = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM dataset_cases WHERE dataset_id = ? ORDER BY case_key ASC",
                (run["dataset_id"],),
            ).fetchall()
        ]
        prm = conn.execute("SELECT * FROM prompts WHERE slug = ?", (run["prompt_slug"],)).fetchone()
        if prm is None:
            return
        ver_rows = {
            int(v["version"]): dict(v)
            for v in conn.execute("SELECT * FROM prompt_versions WHERE prompt_id = ?", (prm["id"],)).fetchall()
        }
        succeeded_keys: set[tuple[int, str, str]] = set()
        if resume:
            done_rows = conn.execute(
                "SELECT prompt_version, model_alias, case_key FROM eval_results WHERE run_id = ? AND failed = 0",
                (run_id,),
            ).fetchall()
            succeeded_keys = {
                (int(r["prompt_version"]), str(r["model_alias"]), str(r["case_key"])) for r in done_rows
            }

    # Mint or reuse a short-lived eval API key on team_40 if EVAL_GATEWAY_KEY is not set
    eval_key = settings.eval_gateway_key
    if not eval_key:
        from packages.contracts.security import generate_api_key, hash_api_key

        plaintext, lookup, masked = generate_api_key("tmt")
        digest = hash_api_key(plaintext, settings.key_hash_pepper)
        with db.tx() as conn:
            conn.execute(
                """
                INSERT INTO api_keys (id, team_id, lookup_id, key_digest, masked_prefix, name, rpm_limit, scopes_json, created_at)
                VALUES (?, 'team_40', ?, ?, ?, 'eval-temp', 1000, '["chat"]', ?)
                """,
                (f"key_eval_{uuid.uuid4().hex[:8]}", lookup, digest, masked, utc_now_iso()),
            )
        eval_key = plaintext

    with db.tx() as conn:
        conn.execute(
            "UPDATE eval_runs SET status = 'running', error_message = NULL, completed_cases = ?, updated_at = ? WHERE id = ?",
            (len(succeeded_keys), utc_now_iso(), run_id),
        )

    rng = random.Random(int(run["seed"]))
    cells = [
        (int(run["version_a"]), str(run["model_a"])),
        (int(run["version_b"]), str(run["model_a"])),
        (int(run["version_a"]), str(run["model_b"])),
        (int(run["version_b"]), str(run["model_b"])),
    ]
    all_tasks: list[tuple[int, str, dict[str, Any]]] = []
    for ver_num, model_alias in cells:
        for c in cases:
            all_tasks.append((ver_num, model_alias, c))
    rng.shuffle(all_tasks)
    pending_tasks = [
        item for item in all_tasks if (item[0], item[1], str(item[2]["case_key"])) not in succeeded_keys
    ]

    allowed_labels = {"refund", "delivery", "other"}
    pacer = _SharedQuotaPacer(effective_rpm)
    sem = asyncio.Semaphore(effective_concurrency)
    progress_lock = asyncio.Lock()
    blocked_models: dict[str, str] = {}
    provider_wide_blocked = asyncio.Event()
    completed_count = len(succeeded_keys)

    from services.internal_client import internal_client

    async with internal_client(timeout=45.0) as client:

        async def _execute_case(ver_num: int, model_alias: str, case: dict[str, Any]) -> None:
            nonlocal completed_count
            if provider_wide_blocked.is_set() or model_alias in blocked_models:
                return
            bucket = _resolve_quota_bucket(model_alias, settings)
            ver = ver_rows.get(ver_num)
            sys_prompt = str(ver["system_template"]) if ver else ""
            vars_dict = json.loads(case["variables_json"] or "{}")
            for k, v in vars_dict.items():
                sys_prompt = sys_prompt.replace(f"{{{{{k}}}}}", str(v))

            async with sem:
                if provider_wide_blocked.is_set() or model_alias in blocked_models:
                    return
                predicted: str | None = None
                failed = False
                error_kind: str | None = None
                tokens = 0
                cost = 0.0
                trace_id: str | None = None
                lat_ms = 0.0

                for attempt in range(effective_retries + 1):
                    if provider_wide_blocked.is_set() or model_alias in blocked_models:
                        return
                    await pacer.wait_turn(bucket)
                    if provider_wide_blocked.is_set() or model_alias in blocked_models:
                        return
                    t0 = time.monotonic()
                    retry_wait: float | None = None
                    try:
                        resp = await client.post(
                            chat_url,
                            headers={
                                "Authorization": f"Bearer {eval_key}",
                                "X-Tomato-Eval-Run-Id": run_id,
                                "X-Tomato-Strict-Model": "true",
                            },
                            json={
                                "model": model_alias,
                                "temperature": 0,
                                "max_tokens": 16,
                                "messages": [
                                    {"role": "system", "content": sys_prompt},
                                    {"role": "user", "content": case["input_text"]},
                                ],
                            },
                        )
                        lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
                        trace_id = resp.headers.get("X-Request-Id")
                        if resp.status_code == 200:
                            data = resp.json()
                            raw_out = (data["choices"][0]["message"].get("content") or "").strip().lower()
                            # Strip trailing punctuation (e.g. "refund.") only when it matches one label
                            cleaned = raw_out.rstrip(".!?,:; ")
                            predicted = cleaned if cleaned in allowed_labels else raw_out[:32]
                            tokens = int((data.get("usage") or {}).get("total_tokens", 0))
                            failed = False
                            error_kind = None
                            break

                        retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                        body_snippet = resp.text[:1024] if resp.content else ""
                        error_kind, retryable = _classify_http_failure(resp.status_code, body_snippet, retry_after)
                        failed = True
                        if error_kind == "daily_quota":
                            reason = f"daily_quota_exhausted:{model_alias}:retry_after={retry_after}"
                            blocked_models.setdefault(model_alias, reason)
                            # Pause only this model when quota is per-model; stop whole job if provider-wide.
                            lowered_body = body_snippet.lower()
                            if any(tok in lowered_body for tok in ("billing", "account suspended", "provider_wide")):
                                provider_wide_blocked.set()
                            print(f"[eval] pausing model={model_alias} reason={reason}", flush=True)
                            break
                        if retryable and attempt < effective_retries:
                            backoff = effective_base * (2**attempt) + random.uniform(0.0, 1.0)
                            retry_wait = max(retry_after or 0.0, backoff)
                            print(f"[eval] retry {attempt + 1}/{effective_retries} model={model_alias} case={case['case_key']} kind={error_kind} status={resp.status_code} wait={retry_wait:.1f}s", flush=True)
                            await pacer.defer(bucket, retry_wait)
                            continue
                        break
                    except (httpx.TimeoutException, httpx.HTTPError):
                        lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
                        failed = True
                        error_kind = "transport"
                        if attempt < effective_retries:
                            retry_wait = effective_base * (2**attempt) + random.uniform(0.0, 1.0)
                            await asyncio.sleep(retry_wait)
                            continue
                        break
                    except Exception:
                        lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
                        failed = True
                        error_kind = "transport"
                        break

                    if retry_wait:
                        await asyncio.sleep(0)

                is_correct = (not failed) and (predicted == str(case["gold_label"]).lower())

                if trace_id and not failed:
                    with db.read() as conn:
                        lr = conn.execute(
                            "SELECT COALESCE(SUM(cost_inr), 0.0) AS c FROM usage_ledger WHERE request_id = ?",
                            (trace_id,),
                        ).fetchone()
                        cost = float(lr["c"] if lr else 0.0)

                async with progress_lock:
                    with db.tx() as conn:
                        # Remove any prior failed attempt for this exact cell+case so resume replaces cleanly
                        conn.execute(
                            """
                            DELETE FROM eval_results
                            WHERE run_id = ? AND prompt_version = ? AND model_alias = ? AND case_key = ? AND failed = 1
                            """,
                            (run_id, ver_num, model_alias, case["case_key"]),
                        )
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO eval_results
                                (id, run_id, prompt_version, model_alias, case_key, gold_label,
                                 predicted_label, is_correct, failed, latency_ms, tokens, cost_inr, trace_id, error_kind)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"er_{uuid.uuid4().hex[:12]}",
                                run_id,
                                ver_num,
                                model_alias,
                                case["case_key"],
                                case["gold_label"],
                                predicted,
                                1 if is_correct else 0,
                                1 if failed else 0,
                                lat_ms,
                                tokens,
                                cost,
                                trace_id,
                                error_kind,
                            ),
                        )
                        if not failed:
                            completed_count += 1
                        conn.execute(
                            "UPDATE eval_runs SET completed_cases = ?, updated_at = ? WHERE id = ?",
                            (completed_count, utc_now_iso(), run_id),
                        )

        if effective_concurrency == 1:
            for ver_num, model_alias, case in pending_tasks:
                if provider_wide_blocked.is_set():
                    break
                if model_alias in blocked_models:
                    continue
                await _execute_case(ver_num, model_alias, case)
        else:
            await asyncio.gather(*[_execute_case(v, m, c) for v, m, c in pending_tasks])

    final_status = "paused" if (blocked_models or provider_wide_blocked.is_set()) else "completed"
    err_msg = "; ".join(blocked_models.values()) if blocked_models else None
    with db.tx() as conn:
        conn.execute(
            "UPDATE eval_runs SET status = ?, completed_cases = ?, error_message = ?, updated_at = ? WHERE id = ?",
            (final_status, completed_count, err_msg, utc_now_iso(), run_id),
        )


def _cell_metrics(items: list[dict[str, Any]], planned: int | None = None) -> dict[str, Any]:
    attempted = len(items)
    planned_n = attempted if planned is None else max(int(planned), attempted)
    completed_items = [x for x in items if not x["failed"]]
    completed = len(completed_items)
    correct = sum(1 for x in completed_items if x["is_correct"])
    incorrect = completed - correct
    quota_blocked = sum(1 for x in items if x["failed"] and x.get("error_kind") == "daily_quota")
    rate_limit_failed = sum(1 for x in items if x["failed"] and x.get("error_kind") == "rate_limit")
    transport_failed = sum(1 for x in items if x["failed"] and x.get("error_kind") not in ("rate_limit", "daily_quota"))
    unattempted = max(0, planned_n - attempted)
    remaining_resumable = planned_n - completed
    rate_limit_failures = quota_blocked + rate_limit_failed
    failures = rate_limit_failures + transport_failed
    # Latency percentiles reflect genuine completed model responses only (exclude fast 429s).
    success_lats = [float(x["latency_ms"]) for x in completed_items]
    total_tok = sum(int(x["tokens"]) for x in completed_items)
    total_cost = sum(float(x["cost_inr"]) for x in items)
    return {
        "planned": planned_n,
        "attempted": attempted,
        "completed": completed,
        "correct": correct,
        "incorrect": incorrect,
        "quota_blocked": quota_blocked,
        "rate_limit_failed": rate_limit_failed,
        "transport_failed": transport_failed,
        "unattempted": unattempted,
        "remaining_resumable": remaining_resumable,
        "accounting_balanced": (completed + quota_blocked + rate_limit_failed + transport_failed + unattempted) == planned_n,
        "total": attempted,
        "accuracy": round(correct / completed, 4) if completed else None,
        "completion_rate": round(completed / planned_n, 4) if planned_n else None,
        "accuracy_on_completed": round(correct / completed, 4) if completed else None,
        "end_to_end_success_rate": round(correct / planned_n, 4) if planned_n else None,
        "failures": failures,
        "rate_limit_failures": rate_limit_failures,
        "transport_failures": transport_failed,
        "p50_ms": _pct(success_lats, 50),
        "p95_ms": _pct(success_lats, 95),
        "total_tokens": total_tok,
        "total_cost_inr": round(total_cost, 4),
        "cost_per_correct_inr": round(total_cost / correct, 4) if correct else None,
    }


def compute_eval_summary(db: TomatoDB, run_id: str) -> dict[str, Any]:
    with db.read() as conn:
        run = conn.execute("SELECT * FROM eval_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            raise TomatoError(404, "not_found", "Evaluation run not found.")
        rows = [dict(r) for r in conn.execute("SELECT * FROM eval_results WHERE run_id = ?", (run_id,)).fetchall()]
        case_rows = conn.execute(
            "SELECT case_key FROM dataset_cases WHERE dataset_id = ? ORDER BY case_key ASC",
            (run["dataset_id"],),
        ).fetchall()

    all_case_keys = [str(r["case_key"]) for r in case_rows]
    planned_per_cell = len(all_case_keys)
    planned_total = int(run["total_cases"]) or (planned_per_cell * 4)

    cells_map: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for r in rows:
        cells_map.setdefault((int(r["prompt_version"]), str(r["model_alias"])), []).append(r)

    expected_cells = [
        (int(run["version_a"]), str(run["model_a"])),
        (int(run["version_b"]), str(run["model_a"])),
        (int(run["version_a"]), str(run["model_b"])),
        (int(run["version_b"]), str(run["model_b"])),
    ]
    cells: list[dict[str, Any]] = []
    seen_cells: set[tuple[int, str]] = set()
    for ver, model in sorted(set(expected_cells) | set(cells_map.keys())):
        if (ver, model) in seen_cells:
            continue
        seen_cells.add((ver, model))
        items = cells_map.get((ver, model), [])
        metrics = _cell_metrics(items, planned=planned_per_cell if planned_per_cell else None)
        cells.append({"prompt_version": ver, "model_alias": model, **metrics})

    totals = _cell_metrics(rows, planned=planned_total)
    totals["planned_cases"] = planned_total
    quota_blocked_cases = [
        {
            "prompt_version": int(r["prompt_version"]),
            "model_alias": str(r["model_alias"]),
            "case_key": str(r["case_key"]),
            "gold_label": str(r["gold_label"]),
            "error_kind": str(r.get("error_kind")),
            "trace_id": r.get("trace_id"),
        }
        for r in sorted(rows, key=lambda x: (int(x["prompt_version"]), str(x["model_alias"]), str(x["case_key"])))
        if r["failed"] and r.get("error_kind") == "daily_quota"
    ]

    # Compute wrong->right and right->wrong diffs between version_a and version_b on completed pairs
    diffs: list[dict[str, Any]] = []
    va, vb = int(run["version_a"]), int(run["version_b"])
    for model in (str(run["model_a"]), str(run["model_b"])):
        map_a = {r["case_key"]: r for r in cells_map.get((va, model), []) if not r["failed"]}
        map_b = {r["case_key"]: r for r in cells_map.get((vb, model), []) if not r["failed"]}
        for key in sorted(set(map_a) & set(map_b)):
            a, b = map_a[key], map_b[key]
            if a["is_correct"] != b["is_correct"]:
                diffs.append({
                    "model_alias": model,
                    "case_key": key,
                    "gold_label": a["gold_label"],
                    "v_a_pred": a["predicted_label"],
                    "v_b_pred": b["predicted_label"],
                    "direction": "improved" if b["is_correct"] else "regressed",
                })

    return {
        "run": dict(run),
        "totals": totals,
        "quota_blocked_cases": quota_blocked_cases,
        "cells": cells,
        "diffs": diffs,
    }
