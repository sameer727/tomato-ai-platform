"""Unit tests for quota-aware eval worker: pacing, retries, daily-quota pause, resume, summary math."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from db.seed.seed import seed_all
from packages.contracts.config import get_settings
from packages.contracts.security import utc_now_iso
from packages.storage.db import TomatoDB, reset_db_singleton
from services.eval_worker.worker import compute_eval_summary, run_eval_job
from services.gateway.providers import _build_upstream_http_error


def _setup_temp_db(tmp_path) -> TomatoDB:
    db = TomatoDB(str(tmp_path / "eval_test.db"))
    reset_db_singleton(db)
    seed_all(db)
    return db


def _insert_run(db: TomatoDB, run_id: str, total_cases: int = 80) -> None:
    now = utc_now_iso()
    with db.tx() as conn:
        conn.execute(
            """
            INSERT INTO eval_runs
                (id, team_id, dataset_id, prompt_slug, version_a, version_b,
                 model_a, model_b, status, seed, total_cases, completed_cases,
                 estimated_cost_inr, created_at, updated_at)
            VALUES (?, 'team_40', 'ds_support_triage_v1', 'support-triage', 1, 2,
                    'model-a', 'model-b', 'queued', 42, ?, 0, 0.0, ?, ?)
            """,
            (run_id, total_cases, now, now),
        )


def test_eval_worker_retries_rate_limit_with_retry_after_and_separates_metrics(tmp_path, monkeypatch):
    db = _setup_temp_db(tmp_path)
    _insert_run(db, "eval_retry_1")
    # Pre-seed 79 succeeded rows so only 1 case remains to execute
    with db.tx() as conn:
        cases = [dict(r) for r in conn.execute("SELECT * FROM dataset_cases ORDER BY case_key ASC").fetchall()]
        idx = 0
        for ver in (1, 2):
            for model in ("model-a", "model-b"):
                for c in cases:
                    idx += 1
                    if idx == 80:
                        continue
                    pred = c["gold_label"] if idx % 10 != 0 else "other"
                    correct = 1 if pred == c["gold_label"] else 0
                    conn.execute(
                        """
                        INSERT INTO eval_results
                            (id, run_id, prompt_version, model_alias, case_key, gold_label,
                             predicted_label, is_correct, failed, latency_ms, tokens, cost_inr, trace_id, error_kind)
                        VALUES (?, 'eval_retry_1', ?, ?, ?, ?, ?, ?, 0, 500.0, 20, 0.0, NULL, NULL)
                        """,
                        (f"er_pre_{idx}", ver, model, c["case_key"], c["gold_label"], pred, correct),
                    )
        # Seed one previous failed row for the 80th case that resume must replace cleanly
        last = cases[-1]
        conn.execute(
            """
            INSERT INTO eval_results
                (id, run_id, prompt_version, model_alias, case_key, gold_label,
                 predicted_label, is_correct, failed, latency_ms, tokens, cost_inr, trace_id, error_kind)
            VALUES ('er_old_fail', 'eval_retry_1', 2, 'model-b', ?, ?, NULL, 0, 1, 10.0, 0, 0.0, NULL, 'rate_limit')
            """,
            (last["case_key"], last["gold_label"]),
        )

    calls: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append({"url": url, "model": json["model"]})
            if len(calls) == 1:
                return httpx.Response(
                    503,
                    headers={"Retry-After": "0.05"},
                    json={"error": {"message": "All eligible providers were rate limited."}},
                )
            return httpx.Response(
                200,
                headers={"X-Request-Id": "req_eval_ok"},
                json={
                    "choices": [{"message": {"content": last["gold_label"]}}],
                    "usage": {"total_tokens": 18},
                },
            )

    monkeypatch.setattr("services.internal_client.internal_client", FakeClient)
    asyncio.run(run_eval_job("eval_retry_1", "http://fake-gw/v1", rpm=0, concurrency=1, max_retries=2, retry_base_seconds=0.05, resume=True))

    # Only the 1 missing/failed case ran (1 retryable 503 + 1 success = 2 HTTP calls total!)
    assert len(calls) == 2
    summary = compute_eval_summary(db, "eval_retry_1")
    assert summary["run"]["status"] == "completed"
    assert summary["run"]["completed_cases"] == 80
    totals = summary["totals"]
    assert totals["attempted"] == 80
    assert totals["completed"] == 80
    assert totals["rate_limit_failures"] == 0
    assert totals["transport_failures"] == 0
    assert totals["completion_rate"] == 1.0
    assert totals["accuracy_on_completed"] == totals["end_to_end_success_rate"]
    assert totals["incorrect"] > 0  # seeded wrong answers counted separately from failures
    assert totals["p50_ms"] == 500.0
    reset_db_singleton(None)


def test_eval_worker_pauses_only_quota_blocked_model_and_lets_other_finish(tmp_path, monkeypatch):
    db = _setup_temp_db(tmp_path)
    _insert_run(db, "eval_pause_1")
    calls_by_model: dict[str, int] = {"model-a": 0, "model-b": 0}

    class FakePartialQuotaClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            model = json["model"]
            calls_by_model[model] += 1
            if model == "model-b":
                return httpx.Response(
                    503,
                    headers={"Retry-After": "3600"},
                    json={"error": {"message": "All eligible providers exhausted daily quota."}},
                )
            return httpx.Response(200, json={"choices": [{"message": {"content": "refund"}}], "usage": {"total_tokens": 12}})

    monkeypatch.setattr("services.internal_client.internal_client", FakePartialQuotaClient)
    asyncio.run(run_eval_job("eval_pause_1", "http://fake-gw/v1", rpm=0, concurrency=1, max_retries=3, retry_base_seconds=0.05))

    # model-b stops after its FIRST daily quota signal while model-a completes all 40 cases!
    assert calls_by_model["model-b"] == 1
    assert calls_by_model["model-a"] == 40
    summary = compute_eval_summary(db, "eval_pause_1")
    assert summary["run"]["status"] == "paused"
    assert "daily_quota_exhausted:model-b" in (summary["run"]["error_message"] or "")
    assert summary["totals"]["attempted"] == 41
    assert summary["totals"]["completed"] == 40
    assert summary["totals"]["quota_blocked"] == 1
    assert summary["totals"]["unattempted"] == 39
    assert summary["totals"]["remaining_resumable"] == 40
    assert summary["totals"]["accounting_balanced"] is True
    assert summary["totals"]["completion_rate"] == 0.5
    assert summary["totals"]["rate_limit_failures"] == 1
    assert summary["totals"]["transport_failures"] == 0
    assert len(summary["quota_blocked_cases"]) == 1
    assert summary["quota_blocked_cases"][0]["model_alias"] == "model-b"
    assert summary["totals"]["p50_ms"] is not None  # computed across the 40 completed model-a responses
    reset_db_singleton(None)


def test_eval_worker_rpm_pacing_and_provider_error_parser(tmp_path, monkeypatch):
    # Verify Gemini retryDelay + PerDay detection without leaking body text
    r_daily = httpx.Response(
        429,
        text=json.dumps([{"error": {"message": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "details": [{"retryDelay": "12.4s"}]}}]),
    )
    err_daily = _build_upstream_http_error(r_daily, "gemini")
    assert err_daily.code == "upstream_daily_quota"
    assert err_daily.retryable is False
    assert err_daily.retry_after == 13

    r_rpm = httpx.Response(429, headers={"Retry-After": "2.2"}, text='{"error":{"message":"Rate limit exceeded"}}')
    err_rpm = _build_upstream_http_error(r_rpm, "gemini")
    assert err_rpm.code == "upstream_429"
    assert err_rpm.retryable is True
    assert err_rpm.retry_after == 3

    # Verify RPM pacing sleeps between consecutive calls (1200 RPM -> 50ms spacing)
    db = _setup_temp_db(tmp_path)
    _insert_run(db, "eval_pace_1")
    with db.tx() as conn:
        cases = [dict(r) for r in conn.execute("SELECT * FROM dataset_cases ORDER BY case_key ASC").fetchall()]
        for idx, c in enumerate(cases):
            for ver in (1, 2):
                for model in ("model-a", "model-b"):
                    if idx >= 1 and not (idx == 1 and ver == 1 and model == "model-a"):
                        conn.execute(
                            """
                            INSERT INTO eval_results
                                (id, run_id, prompt_version, model_alias, case_key, gold_label,
                                 predicted_label, is_correct, failed, latency_ms, tokens, cost_inr, trace_id, error_kind)
                            VALUES (?, 'eval_pace_1', ?, ?, ?, ?, ?, 1, 0, 100.0, 10, 0.0, NULL, NULL)
                            """,
                            (f"ep_{idx}_{ver}_{model}", ver, model, c["case_key"], c["gold_label"], c["gold_label"]),
                        )

    timestamps: list[float] = []

    class FakeFastClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            timestamps.append(time.monotonic())
            return httpx.Response(200, json={"choices": [{"message": {"content": "refund"}}], "usage": {"total_tokens": 10}})

    monkeypatch.setattr("services.internal_client.internal_client", FakeFastClient)
    asyncio.run(run_eval_job("eval_pace_1", "http://fake-gw/v1", rpm=600, concurrency=1, max_retries=0))
    # 5 remaining calls spaced at >= 0.1s intervals -> span >= ~0.35s
    assert len(timestamps) == 5
    assert (timestamps[-1] - timestamps[0]) >= 0.35
    get_settings.cache_clear()
    reset_db_singleton(None)
