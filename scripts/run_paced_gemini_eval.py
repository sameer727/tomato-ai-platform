"""Run a paced, quota-aware live Gemini 2x2 evaluation through the real HTTP gateway.

Uses ONLY GEMINI_API_KEY from the local environment (.env), ALLOW_SINGLE_PROVIDER_LIVE=true,
and config/models.gemini_only.json (two distinct live models: gemini-3.1-flash-lite and
gemini-3-flash-preview). Never fabricates responses, never falls back to simulator,
and never prints or writes API keys.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(override=False)


def _wait_ready(base_url: str, timeout_s: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last_err = ""
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/health/ready", timeout=3.0)
            if r.status_code == 200:
                return r.json()
            last_err = f"HTTP {r.status_code}"
        except Exception as exc:
            last_err = exc.__class__.__name__
        time.sleep(0.5)
    raise RuntimeError(f"Gateway did not become ready in {timeout_s}s: {last_err}")


async def _run_eval(db_path: str, gw_url: str, rpm: int, concurrency: int, max_retries: int, retry_base: float, resume_id: str | None) -> dict:
    from db.seed.seed import seed_all
    from packages.contracts.config import get_settings
    from packages.contracts.security import utc_now_iso
    from packages.storage.db import TomatoDB, reset_db_singleton
    from services.eval_worker.worker import compute_eval_summary, run_eval_job

    os.environ["PROVIDER_MODE"] = "live"
    os.environ["ALLOW_SINGLE_PROVIDER_LIVE"] = "true"
    os.environ["MODEL_CATALOG_PATH"] = str((ROOT / "config" / "models.gemini_only.json").resolve())
    os.environ["SQLITE_PATH"] = db_path
    os.environ["STORAGE_BACKEND"] = "sqlite"
    os.environ["REDIS_BACKEND"] = "memory"
    os.environ["INTERNAL_GATEWAY_URL"] = gw_url
    os.environ["EVAL_RPM"] = str(rpm)
    os.environ["EVAL_CONCURRENCY"] = str(concurrency)
    os.environ["EVAL_MAX_RETRIES"] = str(max_retries)
    os.environ["EVAL_RETRY_BASE_SECONDS"] = str(retry_base)
    get_settings.cache_clear()

    db = TomatoDB(db_path)
    reset_db_singleton(db)
    seed_all(db)

    if resume_id:
        run_id = resume_id
        with db.read() as conn:
            if conn.execute("SELECT id FROM eval_runs WHERE id = ?", (run_id,)).fetchone() is None:
                raise RuntimeError(f"Run {run_id} not found in {db_path}")
    else:
        run_id = f"eval_gem_{uuid.uuid4().hex[:8]}"
        now = utc_now_iso()
        with db.tx() as conn:
            conn.execute(
                """
                INSERT INTO eval_runs
                    (id, team_id, dataset_id, prompt_slug, version_a, version_b,
                     model_a, model_b, status, seed, total_cases, completed_cases,
                     estimated_cost_inr, created_at, updated_at)
                VALUES (?, 'team_40', 'ds_support_triage_v1', 'support-triage', 1, 2,
                        'gemini-lite', 'gemini-flash', 'queued', 42, 80, 0, 0.0, ?, ?)
                """,
                (run_id, now, now),
            )

    print(f"Starting paced Gemini 2x2 eval run_id={run_id} rpm={rpm} concurrency={concurrency} max_retries={max_retries}", flush=True)
    t0 = time.monotonic()
    await run_eval_job(
        run_id,
        gateway_base_url=gw_url,
        rpm=rpm,
        concurrency=concurrency,
        max_retries=max_retries,
        retry_base_seconds=retry_base,
        resume=True,
    )
    elapsed = round(time.monotonic() - t0, 2)
    summary = compute_eval_summary(db, run_id)
    summary["elapsed_seconds"] = elapsed
    summary["pacing"] = {
        "rpm": rpm,
        "concurrency": concurrency,
        "max_retries": max_retries,
        "retry_base_seconds": retry_base,
        "shared_bucket": "provider:gemini",
    }
    summary["metadata"] = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "provider_mode": "live",
        "provider_identity": "gemini",
        "models": {"gemini-lite": "gemini-3.1-flash-lite", "gemini-flash": "gemini-3-flash-preview"},
        "actual_billed_cost_inr": 0.0,
        "billing_note": "Google AI Studio unpaid free tier ($0.00 / ₹0.00).",
        "independent_provider_redundancy": False,
        "assignment_provider_requirement_met": False,
        "prior_unthrottled_run_artifact": "artifacts/evals/live_gemini_eval_v1_unthrottled.json",
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--db", default="data/live_eval_paced.db")
    parser.add_argument("--rpm", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--max-retries", type=int, default=4)
    parser.add_argument("--retry-base", type=float, default=4.0)
    parser.add_argument("--resume", default=None)
    parser.add_argument("--out", default="artifacts/evals/live_gemini_eval.json")
    args = parser.parse_args()

    if not os.getenv("GEMINI_API_KEY"):
        print("GEMINI_API_KEY is not set in environment or .env", file=sys.stderr)
        return 1

    db_path = str((ROOT / args.db).resolve())
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    if not args.resume:
        for suf in ("", "-wal", "-shm"):
            p = Path(db_path + suf)
            if p.exists():
                p.unlink()

    base_url = f"http://127.0.0.1:{args.port}"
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
        "INTERNAL_GATEWAY_URL": f"{base_url}/v1",
        "REQUEST_DEADLINE_MS": "45000",
        "BREAKER_FAILURE_THRESHOLD": "5",
        "BREAKER_WINDOW_SECONDS": "30",
        "BREAKER_OPEN_SECONDS": "30",
    })

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "services.edge.app:app", "--host", "127.0.0.1", "--port", str(args.port), "--log-level", "warning"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        ready = _wait_ready(base_url)
        lr = ready.get("live_readiness", {})
        print(
            json.dumps({
                "ready": ready.get("status"),
                "provider_mode": ready.get("provider_mode"),
                "providers": ready.get("providers"),
                "live_operational": lr.get("live_operational"),
                "available_model_count": lr.get("available_model_count"),
                "independent_provider_redundancy": lr.get("independent_provider_redundancy"),
                "assignment_provider_requirement_met": lr.get("assignment_provider_requirement_met"),
            }),
            flush=True,
        )
        summary = asyncio.run(
            _run_eval(db_path, f"{base_url}/v1", args.rpm, args.concurrency, args.max_retries, args.retry_base, args.resume)
        )
    finally:
        proc.terminate()
        try:
            _out, err = proc.communicate(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            _out, err = proc.communicate()
        if err:
            for ln in err.decode("utf-8", errors="replace").splitlines():
                if "upstream" in ln.lower() or "quota" in ln.lower() or "429" in ln:
                    print(f"[gw-log] {ln[:200]}", flush=True)

    out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({"status": summary["run"]["status"], "error_message": summary["run"]["error_message"], "elapsed_seconds": summary["elapsed_seconds"], "totals": summary["totals"]}, indent=2), flush=True)
    for cell in summary["cells"]:
        print(json.dumps(cell), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
