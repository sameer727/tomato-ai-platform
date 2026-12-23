"""M6: Durable 2x2 evaluation worker comparing two prompt versions × two provider models."""
from __future__ import annotations

import json
import math
import random
import time
import uuid
from typing import Any

from packages.contracts.config import get_settings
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


async def run_eval_job(run_id: str, gateway_base_url: str | None = None) -> None:
    """Execute a 2x2 evaluation through the gateway using scoped eval credentials."""
    settings = get_settings()
    db = get_db()
    gw = (gateway_base_url or settings.internal_gateway_url).rstrip("/")
    chat_url = f"{gw}/chat/completions"

    with db.read() as conn:
        run = conn.execute("SELECT * FROM eval_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            return
        cases = [dict(r) for r in conn.execute("SELECT * FROM dataset_cases WHERE dataset_id = ? ORDER BY case_key ASC", (run["dataset_id"],)).fetchall()]
        prm = conn.execute("SELECT * FROM prompts WHERE slug = ?", (run["prompt_slug"],)).fetchone()
        if prm is None:
            return
        ver_rows = {
            int(v["version"]): dict(v)
            for v in conn.execute("SELECT * FROM prompt_versions WHERE prompt_id = ?", (prm["id"],)).fetchall()
        }
        # Pick eval key for team_40
        eval_key_row = conn.execute("SELECT id, team_id FROM api_keys WHERE team_id = 'team_40' AND revoked_at IS NULL LIMIT 1").fetchone()

    # Mint or reuse a short-lived eval API key if needed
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
        conn.execute("UPDATE eval_runs SET status = 'running', updated_at = ? WHERE id = ?", (utc_now_iso(), run_id))

    rng = random.Random(int(run["seed"]))
    cells = [
        (int(run["version_a"]), str(run["model_a"])),
        (int(run["version_b"]), str(run["model_a"])),
        (int(run["version_a"]), str(run["model_b"])),
        (int(run["version_b"]), str(run["model_b"])),
    ]
    tasks: list[tuple[int, str, dict[str, Any]]] = []
    for ver_num, model_alias in cells:
        for c in cases:
            tasks.append((ver_num, model_alias, c))
    rng.shuffle(tasks)

    completed = 0
    allowed_labels = {"refund", "delivery", "other"}

    from services.internal_client import internal_client

    async with internal_client(timeout=30.0) as client:
        for ver_num, model_alias, case in tasks:
            ver = ver_rows.get(ver_num)
            sys_prompt = str(ver["system_template"]) if ver else ""
            vars_dict = json.loads(case["variables_json"] or "{}")
            for k, v in vars_dict.items():
                sys_prompt = sys_prompt.replace(f"{{{{{k}}}}}", str(v))

            t0 = time.monotonic()
            predicted: str | None = None
            failed = False
            tokens = 0
            cost = 0.0
            trace_id: str | None = None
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
                trace_id = resp.headers.get("X-Request-Id")
                if resp.status_code != 200:
                    failed = True
                else:
                    data = resp.json()
                    raw_out = (data["choices"][0]["message"].get("content") or "").strip().lower()
                    predicted = raw_out if raw_out in allowed_labels else raw_out[:32]
                    tokens = int((data.get("usage") or {}).get("total_tokens", 0))
            except Exception:
                failed = True
            lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
            is_correct = (not failed) and (predicted == str(case["gold_label"]).lower())

            if trace_id:
                with db.read() as conn:
                    lr = conn.execute("SELECT COALESCE(SUM(cost_inr), 0.0) AS c FROM usage_ledger WHERE request_id = ?", (trace_id,)).fetchone()
                    cost = float(lr["c"] if lr else 0.0)

            with db.tx() as conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO eval_results
                        (id, run_id, prompt_version, model_alias, case_key, gold_label,
                         predicted_label, is_correct, failed, latency_ms, tokens, cost_inr, trace_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    ),
                )
                completed += 1
                conn.execute(
                    "UPDATE eval_runs SET completed_cases = ?, updated_at = ? WHERE id = ?",
                    (completed, utc_now_iso(), run_id),
                )

    with db.tx() as conn:
        conn.execute("UPDATE eval_runs SET status = 'completed', updated_at = ? WHERE id = ?", (utc_now_iso(), run_id))


def compute_eval_summary(db: TomatoDB, run_id: str) -> dict[str, Any]:
    with db.read() as conn:
        run = conn.execute("SELECT * FROM eval_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            raise TomatoError(404, "not_found", "Evaluation run not found.")
        rows = [dict(r) for r in conn.execute("SELECT * FROM eval_results WHERE run_id = ?", (run_id,)).fetchall()]

    cells_map: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for r in rows:
        cells_map.setdefault((int(r["prompt_version"]), str(r["model_alias"])), []).append(r)

    cells: list[dict[str, Any]] = []
    for (ver, model), items in sorted(cells_map.items()):
        n = len(items)
        correct = sum(1 for x in items if x["is_correct"])
        failures = sum(1 for x in items if x["failed"])
        lats = [float(x["latency_ms"]) for x in items]
        total_tok = sum(int(x["tokens"]) for x in items)
        total_cost = sum(float(x["cost_inr"]) for x in items)
        cells.append({
            "prompt_version": ver,
            "model_alias": model,
            "correct": correct,
            "total": n,
            "accuracy": round(correct / n, 4) if n else None,
            "failures": failures,
            "p50_ms": _pct(lats, 50),
            "p95_ms": _pct(lats, 95),
            "total_tokens": total_tok,
            "total_cost_inr": round(total_cost, 4),
            "cost_per_correct_inr": round(total_cost / correct, 4) if correct else None,
        })

    # Compute wrong->right and right->wrong diffs between version_a and version_b
    diffs: list[dict[str, Any]] = []
    va, vb = int(run["version_a"]), int(run["version_b"])
    for model in (str(run["model_a"]), str(run["model_b"])):
        map_a = {r["case_key"]: r for r in cells_map.get((va, model), [])}
        map_b = {r["case_key"]: r for r in cells_map.get((vb, model), [])}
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
        "cells": cells,
        "diffs": diffs,
    }
