"""Run a complete 40-call (v1 x 20 + v2 x 20) live prompt evaluation on gemini-3.1-flash-lite.

Uses ONLY GEMINI_API_KEY and the real HTTP gateway in single-provider mode. Clearly
labeled single-model (NOT a 2x2 matrix) because gemini-3-flash-preview is capped at
20 RPD on Google AI Studio's free tier (see artifacts/evals/live_gemini_eval.json).
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(override=False)

from db.seed.seed import SUPPORT_TRIAGE_CASES


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f, c = math.floor(k), math.ceil(k)
    return round(s[f] * (c - k) + s[c] * (k - f), 1) if f != c else round(s[int(k)], 1)


def _wait_ready(base: str, timeout_s: float = 30.0) -> None:
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        try:
            if httpx.get(f"{base}/health/ready", timeout=3.0).status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("Gateway failed readiness check")


def main() -> int:
    if not os.getenv("GEMINI_API_KEY"):
        print("GEMINI_API_KEY missing", file=sys.stderr)
        return 1

    port = 8092
    base = f"http://127.0.0.1:{port}"
    db_path = str((ROOT / "data" / "live_eval_lite_40.db").resolve())
    for suf in ("", "-wal", "-shm"):
        p = Path(db_path + suf)
        if p.exists():
            p.unlink()

    env = os.environ.copy()
    env.update({
        "APP_ENV": "local",
        "PROVIDER_MODE": "live",
        "ALLOW_SINGLE_PROVIDER_LIVE": "true",
        "MODEL_CATALOG_PATH": str((ROOT / "config" / "models.gemini_only.json").resolve()),
        "STORAGE_BACKEND": "sqlite",
        "SQLITE_PATH": db_path,
        "REDIS_BACKEND": "memory",
        "TOMATO_EVAL_HOOKS": "true",
        "EMBEDDING_BACKEND": "hash-384-fallback",
        "INTERNAL_GATEWAY_URL": f"{base}/v1",
    })

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "services.edge.app:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    prompts = {
        1: "Classify the customer message for market India. Return one label from refund, delivery or other.",
        2: "Classify the customer message for market India. A request to return money or reverse a charge is refund. A question about arrival or tracking is delivery. When both occur, an explicit request for money back takes priority. Otherwise use other. Return only the lowercase label.",
    }
    allowed = {"refund", "delivery", "other"}
    min_interval = 6.0  # 10 RPM (safely below gemini-3.1-flash-lite 15 RPM free-tier cap)
    rows: list[dict[str, Any]] = []
    t_start = time.monotonic()
    try:
        _wait_ready(base)
        with httpx.Client(base_url=base, timeout=45.0) as client:
            key = client.post("/api/eval/team", json={"rpm": 120, "budget_inr": 50}).json()["api_key"]
            hdr = {"Authorization": f"Bearer {key}"}
            last_call = 0.0
            for ver in (1, 2):
                for case in SUPPORT_TRIAGE_CASES:
                    wait = min_interval - (time.monotonic() - last_call)
                    if last_call > 0 and wait > 0:
                        time.sleep(wait)
                    last_call = time.monotonic()
                    t0 = time.monotonic()
                    pred = None
                    failed = False
                    error_kind = None
                    tokens = 0
                    req_id = None
                    for retry in range(4):
                        try:
                            resp = client.post(
                                "/v1/chat/completions",
                                headers=hdr,
                                json={
                                    "model": "gemini-lite",
                                    "temperature": 0,
                                    "max_tokens": 16,
                                    "messages": [
                                        {"role": "system", "content": prompts[ver]},
                                        {"role": "user", "content": case["text"]},
                                    ],
                                },
                            )
                            req_id = resp.headers.get("X-Request-Id")
                            if resp.status_code == 200:
                                data = resp.json()
                                raw = (data["choices"][0]["message"].get("content") or "").strip().lower().rstrip(".!?,:; ")
                                pred = raw if raw in allowed else raw[:32]
                                tokens = int((data.get("usage") or {}).get("total_tokens", 0))
                                failed = False
                                error_kind = None
                                break
                            ra_raw = resp.headers.get("Retry-After", "")
                            ra = float(ra_raw) if ra_raw.replace(".", "", 1).isdigit() else 0.0
                            body_l = resp.text.lower()
                            if "daily quota" in body_l or ra >= 300:
                                failed = True
                                error_kind = "daily_quota"
                                break
                            failed = True
                            error_kind = "rate_limit" if (resp.status_code == 429 or "rate limited" in body_l) else "transport"
                            if retry < 3:
                                time.sleep(max(ra, 4.0 * (2**retry)))
                                continue
                        except httpx.HTTPError:
                            failed = True
                            error_kind = "transport"
                            if retry < 3:
                                time.sleep(4.0 * (2**retry))
                                continue
                    lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
                    rows.append({
                        "prompt_version": ver,
                        "model_alias": "gemini-lite",
                        "case_key": case["key"],
                        "gold_label": case["gold"],
                        "predicted_label": pred,
                        "is_correct": (not failed) and pred == case["gold"],
                        "failed": failed,
                        "error_kind": error_kind,
                        "latency_ms": lat_ms,
                        "tokens": tokens,
                        "request_id": req_id,
                    })
                    if error_kind == "daily_quota":
                        break
                if rows and rows[-1]["error_kind"] == "daily_quota":
                    break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
        att = len(items)
        comp = [x for x in items if not x["failed"]]
        n_comp = len(comp)
        corr = sum(1 for x in comp if x["is_correct"])
        inc = n_comp - corr
        rl = sum(1 for x in items if x["failed"] and x["error_kind"] in ("rate_limit", "daily_quota"))
        tr = sum(1 for x in items if x["failed"] and x["error_kind"] not in ("rate_limit", "daily_quota"))
        lats = [x["latency_ms"] for x in comp]
        return {
            "attempted": att,
            "completed": n_comp,
            "correct": corr,
            "incorrect": inc,
            "rate_limit_failures": rl,
            "transport_failures": tr,
            "completion_rate": round(n_comp / att, 4) if att else None,
            "accuracy_on_completed": round(corr / n_comp, 4) if n_comp else None,
            "end_to_end_success_rate": round(corr / att, 4) if att else None,
            "p50_ms": _pct(lats, 50),
            "p95_ms": _pct(lats, 95),
            "total_tokens": sum(x["tokens"] for x in comp),
            "actual_billed_cost_inr": 0.0,
        }

    cells = [
        {"prompt_version": v, "model_alias": "gemini-lite", **_summarize([r for r in rows if r["prompt_version"] == v])}
        for v in (1, 2)
    ]
    m1 = {r["case_key"]: r for r in rows if r["prompt_version"] == 1}
    m2 = {r["case_key"]: r for r in rows if r["prompt_version"] == 2}
    diffs = [
        {"case_key": k, "gold": m1[k]["gold_label"], "v1_pred": m1[k]["predicted_label"], "v2_pred": m2[k]["predicted_label"], "direction": "improved" if m2[k]["is_correct"] else "regressed"}
        for k in sorted(set(m1) & set(m2))
        if m1[k]["is_correct"] != m2[k]["is_correct"]
    ]
    out = {
        "metadata": {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "scope": "single_model_1x2_prompt_comparison",
            "note": "Honest single-model prompt comparison on gemini-3.1-flash-lite (500 RPD free tier). Does NOT substitute for gemini-3-flash-preview (20 RPD free-tier cap; paused 2x2 run preserved in artifacts/evals/live_gemini_eval.json).",
            "provider": "gemini",
            "model_alias": "gemini-lite",
            "upstream_model": "gemini-3.1-flash-lite",
            "rpm_pacing": 10,
            "actual_billed_cost_inr": 0.0,
            "elapsed_seconds": round(time.monotonic() - t_start, 2),
        },
        "totals": _summarize(rows),
        "cells": cells,
        "diffs": diffs,
    }
    out_path = ROOT / "artifacts" / "evals" / "live_gemini_lite_prompt_eval.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({"totals": out["totals"], "cells": cells, "diffs": diffs}, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
