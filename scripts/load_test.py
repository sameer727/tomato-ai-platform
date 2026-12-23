"""G2: Async SSE load test driver (50 concurrent streams, real overlap, server-instrumented overhead).

The gateway records four monotonic checkpoints per simple stream:
t0 accepted, t1 upstream dispatch, t2 first usable upstream content, t3 first downstream send.
`overhead_ms = (t1 - t0) + (t3 - t2)` strips out observed upstream wait. `full_overhead_ms`
is admission-to-last-send minus awaited upstream I/O. This driver reads those values from
the sanitized admin trace API for the exact request IDs it created, and reports the
client-observed latencies separately. Nothing is estimated from another percentile.

Outputs:
  artifacts/load/latest_simulator.json           summary
  artifacts/load/latest_simulator_samples.json   raw per-request sanitized samples
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


def pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f, c = math.floor(k), math.ceil(k)
    return round(s[f] * (c - k) + s[c] * (k - f), 2) if f != c else round(s[int(k)], 2)


def _commit_sha() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None


async def one_stream(
    client: httpx.AsyncClient,
    url: str,
    api_key: str,
    sem: asyncio.Semaphore,
    active_counter: dict[str, int],
    sim_delay_ms: int,
) -> dict[str, Any]:
    async with sem:
        active_counter["cur"] += 1
        active_counter["peak"] = max(active_counter["peak"], active_counter["cur"])
        t0 = time.monotonic()
        ttft_ms: float | None = None
        req_id: str | None = None
        ok = False
        err: str | None = None
        try:
            async with client.stream(
                "POST",
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "X-Sim-Delay-Ms": str(sim_delay_ms),
                    "X-Sim-Chunk-Delay-Ms": "2",
                },
                json={
                    "model": "auto",
                    "stream": True,
                    "stream_options": {"include_usage": True},
                    "messages": [{"role": "user", "content": "Give one short tip for a support agent."}],
                },
                timeout=30.0,
            ) as resp:
                req_id = resp.headers.get("X-Request-Id")
                if resp.status_code != 200:
                    err = f"http_{resp.status_code}"
                else:
                    saw_done = False
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            saw_done = True
                            continue
                        if ttft_ms is None:
                            obj = json.loads(payload)
                            choices = obj.get("choices") or []
                            if choices and (choices[0].get("delta") or {}).get("content"):
                                ttft_ms = (time.monotonic() - t0) * 1000.0
                    ok = saw_done and ttft_ms is not None
                    if not ok:
                        err = "incomplete_stream"
        except Exception as exc:
            err = type(exc).__name__
        finally:
            total_ms = (time.monotonic() - t0) * 1000.0
            active_counter["cur"] -= 1
        return {
            "request_id": req_id,
            "ok": ok,
            "error": err,
            "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
            "total_ms": round(total_ms, 2),
        }


async def _fetch_server_overheads(
    client: httpx.AsyncClient, base: str, request_ids: set[str], password: str, timeout_s: float = 8.0
) -> tuple[dict[str, dict[str, Any]], str | None]:
    """Authenticate as admin and map request_id -> server trace timing fields."""
    try:
        login = await client.post(f"{base}/api/admin/auth/login", json={"password": password})
        login.raise_for_status()
        token = login.json()["token"]
    except Exception as exc:
        return {}, f"admin_login_failed:{type(exc).__name__}"
    headers = {"Authorization": f"Bearer {token}"}
    deadline = time.monotonic() + timeout_s
    found: dict[str, dict[str, Any]] = {}
    while time.monotonic() < deadline:
        try:
            r = await client.get(f"{base}/api/admin/traces?limit=2000", headers=headers, timeout=10.0)
            r.raise_for_status()
            for t in r.json().get("traces", []):
                rid = t.get("request_id")
                if rid in request_ids:
                    found[rid] = {
                        "overhead_ms": t.get("overhead_ms"),
                        "full_overhead_ms": t.get("full_overhead_ms"),
                        "total_latency_ms": t.get("total_latency_ms"),
                        "first_content_ms": t.get("first_content_ms"),
                    }
        except Exception as exc:
            return {}, f"trace_fetch_failed:{type(exc).__name__}"
        if len(found) >= len(request_ids):
            break
        await asyncio.sleep(0.25)
    return found, None if len(found) >= len(request_ids) else f"traces_missing:{len(request_ids) - len(found)}"


async def run_benchmark(
    base_url: str, total_requests: int, concurrency: int, sim_delay_ms: int, admin_password: str | None = None, no_keepalive: bool = False
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    base = base_url.rstrip("/")
    headers = {"Connection": "close"} if no_keepalive else None
    async with httpx.AsyncClient(
        headers=headers,
        limits=httpx.Limits(
            max_connections=concurrency * 2,
            max_keepalive_connections=0 if no_keepalive else concurrency * 2,
        ),
    ) as client:
        tr = await client.post(
            f"{base}/api/eval/team",
            headers={"Connection": "close"},
            json={"rpm": max(1000, total_requests * 2), "budget_inr": 5000},
        )
        tr.raise_for_status()
        api_key = tr.json()["api_key"]

        # Warm-up wave across workers on a disposable client (not counted). Its
        # keep-alive sockets are closed before measurement so the measured pool opens
        # fresh connections balanced across all workers instead of reusing warmup sockets.
        async with httpx.AsyncClient(
            limits=httpx.Limits(max_connections=concurrency * 2, max_keepalive_connections=concurrency * 2)
        ) as warm_client:
            warm_sem = asyncio.Semaphore(concurrency)
            await asyncio.gather(
                *[
                    one_stream(
                        warm_client, f"{base}/v1/chat/completions", api_key, warm_sem, {"cur": 0, "peak": 0}, 5
                    )
                    for _ in range(min(20, concurrency))
                ]
            )

        sem = asyncio.Semaphore(concurrency)
        active = {"cur": 0, "peak": 0}
        t_start = time.monotonic()
        results = await asyncio.gather(
            *[
                one_stream(client, f"{base}/v1/chat/completions", api_key, sem, active, sim_delay_ms)
                for _ in range(total_requests)
            ]
        )
        elapsed_s = time.monotonic() - t_start

        ok_results = [r for r in results if r["ok"]]
        errors = [r for r in results if not r["ok"]]
        ttfts = [r["ttft_ms"] for r in ok_results if r["ttft_ms"] is not None]
        totals = [r["total_ms"] for r in ok_results]

        request_ids = {r["request_id"] for r in results if r.get("request_id")}
        password = admin_password or os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "tomato-admin-local")
        server_map, server_err = await _fetch_server_overheads(client, base, request_ids, password)

        first_overheads: list[float] = []
        full_overheads: list[float] = []
        samples: list[dict[str, Any]] = []
        for r in results:
            srv = server_map.get(r.get("request_id") or "", {})
            oh = srv.get("overhead_ms")
            foh = srv.get("full_overhead_ms")
            if oh is not None:
                first_overheads.append(float(oh))
            if foh is not None:
                full_overheads.append(float(foh))
            samples.append(
                {
                    "request_id": r.get("request_id"),
                    "ok": r["ok"],
                    "error": r["error"],
                    "client_ttft_ms": r["ttft_ms"],
                    "client_total_ms": r["total_ms"],
                    "server_overhead_ms": oh,
                    "server_full_overhead_ms": foh,
                }
            )

        p95_first = pct(first_overheads, 95)
        p95_full = pct(full_overheads, 95)
        if server_err:
            verdict = "INCOMPLETE"
        elif (p95_first or 9999) < 50.0 and (p95_full or 9999) < 50.0 and not errors:
            verdict = "PASS"
        else:
            verdict = "MISS"

        report = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "commit_sha": _commit_sha(),
            "base_url": base,
            "environment": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "python_version": platform.python_version(),
            "upstream_mode": "simulator",
            "sim_delay_ms": sim_delay_ms,
            "concurrency_target": concurrency,
            "peak_concurrent": active["peak"],
            "attempted": total_requests,
            "completed": len(ok_results),
            "errors": len(errors),
            "elapsed_seconds": round(elapsed_s, 3),
            "throughput_rps": round(len(ok_results) / elapsed_s, 2) if elapsed_s > 0 else 0.0,
            "client_ttft_p50_ms": pct(ttfts, 50),
            "client_ttft_p95_ms": pct(ttfts, 95),
            "client_ttft_p99_ms": pct(ttfts, 99),
            "client_total_p50_ms": pct(totals, 50),
            "client_total_p95_ms": pct(totals, 95),
            "server_trace_samples": len(first_overheads),
            "server_trace_error": server_err,
            "first_content_overhead_p50_ms": pct(first_overheads, 50),
            "first_content_overhead_p95_ms": p95_first,
            "first_content_overhead_p99_ms": pct(first_overheads, 99),
            "full_stream_overhead_p50_ms": pct(full_overheads, 50),
            "full_stream_overhead_p95_ms": p95_full,
            "full_stream_overhead_p99_ms": pct(full_overheads, 99),
            "percentile_method": "linear interpolation between closest ranks (numpy default)",
            "threshold_ms": 50.0,
            "verdict": verdict,
        }
        return report, samples


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("base_url", nargs="?", default="http://127.0.0.1:8080")
    p.add_argument("--requests", type=int, default=500)
    p.add_argument("--concurrency", type=int, default=50)
    p.add_argument("--sim-delay-ms", type=int, default=80)
    p.add_argument("--admin-password", default=None)
    p.add_argument("--no-keepalive", action="store_true")
    p.add_argument("--out", default="artifacts/load/latest_simulator.json")
    p.add_argument("--samples-out", default="artifacts/load/latest_simulator_samples.json")
    args = p.parse_args()

    report, samples = asyncio.run(
        run_benchmark(args.base_url, args.requests, args.concurrency, args.sim_delay_ms, args.admin_password, args.no_keepalive)
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    samples_path = Path(args.samples_out)
    samples_path.parent.mkdir(parents=True, exist_ok=True)
    samples_path.write_text(json.dumps(samples, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
