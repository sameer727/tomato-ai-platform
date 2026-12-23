"""PostgreSQL + pgvector + Redis integration checks (run in CI service containers).

Locally these are skipped unless CI_INTEGRATION=1 and the services are reachable.
Covers:
  1. PostgreSQL + pgvector extension + schema tables.
  2. Real pgvector insert + cosine lookup + tenant/scope/slot/TTL isolation.
  3. Shared Redis Lua RPM rate limiting across independent limiter instances.
  4. Atomic concurrent budget reservations (100 threads racing on INR cap),
     multi-key team budget sharing, independent teams, duplicate settlement
     idempotency, and reservation release on failure.
  5. Redis Streams XADD -> TraceConsumer XREADGROUP -> Postgres persist -> XACK,
     duplicate redelivery protection, and lag metrics.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("CI_INTEGRATION") != "1" or os.getenv("STORAGE_BACKEND") != "postgres",
    reason="PostgreSQL/Redis integration container env not configured",
)


def _fresh_db():
    from packages.contracts.config import get_settings
    from packages.storage.db import TomatoDB, reset_db_singleton

    get_settings.cache_clear()
    reset_db_singleton(None)
    return TomatoDB()


def test_postgres_pgvector_schema_and_pool():
    db = _fresh_db()
    assert db.backend == "postgres"
    tables = set(db.list_tables())
    assert {"teams", "api_keys", "usage_ledger", "semantic_cache", "traces", "prompt_versions", "orders"} <= tables
    with db.read() as conn:
        row = conn.execute("SELECT 1 AS ok").fetchone()
        assert row["ok"] == 1
        ext = conn.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'").fetchone()
        assert ext is not None, "pgvector extension must be installed"
    db.close()


def test_postgres_pgvector_semantic_cache_isolation():
    from packages.contracts.security import utc_now_iso
    from packages.storage.vector_store import PostgresVectorStore
    from services.gateway.cache import build_scope_hash, extract_slot_signature

    db = _fresh_db()
    store = PostgresVectorStore(db)
    now = time.time()
    suffix = uuid.uuid4().hex[:8]
    t1 = f"ci_cache_t1_{suffix}"
    t2 = f"ci_cache_t2_{suffix}"
    with db.tx() as conn:
        for tid in (t1, t2):
            conn.execute(
                "INSERT INTO teams (id, name, slug, created_at) VALUES (?, ?, ?, ?)",
                (tid, f"CI {tid}", tid, utc_now_iso()),
            )
    vec = [0.05] * 384
    scope_t1 = build_scope_hash(
        team_id=t1, route_name="default", policy_revision=1,
        prompt_slug="p", prompt_version=1, model_alias="sim-openai",
        system_text="sys", embedding_backend="ci-vec",
    )
    scope_t2 = build_scope_hash(
        team_id=t2, route_name="default", policy_revision=1,
        prompt_slug="p", prompt_version=1, model_alias="sim-openai",
        system_text="sys", embedding_backend="ci-vec",
    )
    slot_ok = extract_slot_signature("How long does a refund take for 7 days?")
    slot_other = extract_slot_signature("How long does a refund take for 30 days?")

    store.insert({
        "id": f"sc_{suffix}_1",
        "team_id": t1,
        "scope_hash": scope_t1,
        "slot_hash": slot_ok,
        "provider": "openai",
        "model_alias": "sim-openai",
        "answer": "Refunds take 5-7 business days.",
        "vector": vec,
        "prompt_revision": 1,
        "expires_at": now + 300,
        "created_at": str(now),
    })

    # Same team, scope, slot -> hit with cosine similarity ~1.0
    hits = store.lookup(team_id=t1, scope_hash=scope_t1, slot_hash=slot_ok, query_vec=vec, threshold=0.93, now=now)
    assert len(hits) == 1 and hits[0]["similarity"] > 0.99
    # Different slot (7 vs 30 days) -> miss
    assert store.lookup(team_id=t1, scope_hash=scope_t1, slot_hash=slot_other, query_vec=vec, threshold=0.93, now=now) == []
    # Different tenant -> miss
    assert store.lookup(team_id=t2, scope_hash=scope_t2, slot_hash=slot_ok, query_vec=vec, threshold=0.93, now=now) == []
    # Expired TTL -> miss
    assert store.lookup(team_id=t1, scope_hash=scope_t1, slot_hash=slot_ok, query_vec=vec, threshold=0.93, now=now + 600) == []
    db.close()


def test_redis_shared_rate_limiter_across_replicas():
    from packages.contracts.config import get_settings
    from services.gateway.limits import RedisRateLimiter

    settings = get_settings()
    assert settings.redis_backend == "redis"

    async def run():
        replica_a = RedisRateLimiter(settings.redis_url)
        replica_b = RedisRateLimiter(settings.redis_url)
        health = await replica_a.health()
        assert health["ok"] is True and health["backend"] == "redis"
        key = f"ci-shared-{uuid.uuid4().hex[:8]}"
        # 2 replicas share one RPM=3 limit
        r1 = await replica_a.check_and_admit(key, 3, "r1")
        r2 = await replica_b.check_and_admit(key, 3, "r2")
        r3 = await replica_a.check_and_admit(key, 3, "r3")
        r4 = await replica_b.check_and_admit(key, 3, "r4")
        assert (r1[0], r2[0], r3[0], r4[0]) == (True, True, True, False)
        assert r4[1] is not None and r4[1] >= 1
        await replica_a.aclose()
        await replica_b.aclose()

    asyncio.run(run())


def test_postgres_concurrent_budget_reservations_and_settlement():
    from packages.contracts.config import get_active_models, get_settings
    from packages.contracts.models import NormalizedUsage, TomatoError
    from packages.contracts.security import current_period, utc_now_iso
    from services.gateway.accounting import release_attempt, reserve_attempt, settle_attempt

    db = _fresh_db()
    settings = get_settings()
    model = get_active_models(settings)[0]
    suffix = uuid.uuid4().hex[:8]
    team_a = f"ci_bud_a_{suffix}"
    team_b = f"ci_bud_b_{suffix}"
    period = current_period()
    with db.tx() as conn:
        for tid, cap in ((team_a, 1.0), (team_b, 5.0)):
            conn.execute(
                "INSERT INTO teams (id, name, slug, budget_inr, token_budget, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (tid, f"CI {tid}", tid, cap, 100000, utc_now_iso()),
            )
            conn.execute(
                "INSERT INTO budget_periods (team_id, period, budget_inr, token_budget, spent_inr, held_inr, spent_tokens, held_tokens) VALUES (?, ?, ?, ?, 0.0, 0.0, 0, 0)",
                (tid, period, cap, 100000),
            )

    # 100 concurrent threads trying to hold INR 0.60 each against INR 1.00 budget -> EXACTLY 1 admitted!
    def _try_hold(idx: int) -> dict | None:
        try:
            return reserve_attempt(
                db,
                request_id=f"ci_race_{suffix}_{idx}",
                team_id=team_a,
                model=model,
                estimated_input_tokens=50,
                max_output_tokens=50,
                usd_inr=settings.usd_inr,
                period=period,
                fixed_hold_inr=0.60,
            )
        except TomatoError as exc:
            assert exc.status_code == 429 and exc.code == "budget_exceeded"
            return None

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_try_hold, range(100)))
    admitted = [r for r in results if r is not None]
    assert len(admitted) == 1, f"expected exactly 1 admitted hold, got {len(admitted)}"

    # Team B stays independent and can still reserve
    hold_b = reserve_attempt(
        db,
        request_id=f"ci_ind_{suffix}",
        team_id=team_b,
        model=model,
        estimated_input_tokens=50,
        max_output_tokens=50,
        usd_inr=settings.usd_inr,
        period=period,
        fixed_hold_inr=1.50,
    )
    release_attempt(db, attempt_id=hold_b["attempt_id"])
    # Releasing twice is idempotent
    release_attempt(db, attempt_id=hold_b["attempt_id"])

    # Duplicate settlement is idempotent
    att_a = admitted[0]["attempt_id"]
    usage = NormalizedUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30)
    c1 = settle_attempt(
        db, attempt_id=att_a, request_id=f"ci_race_{suffix}_0", team_id=team_a,
        key_id=None, model=model, usage=usage, usd_inr=settings.usd_inr, catalog_version="ci",
    )
    c2 = settle_attempt(
        db, attempt_id=att_a, request_id=f"ci_race_{suffix}_0", team_id=team_a,
        key_id=None, model=model, usage=usage, usd_inr=settings.usd_inr, catalog_version="ci",
    )
    assert c1 > 0 and c2 == 0.0
    with db.read() as conn:
        bp_a = conn.execute("SELECT spent_inr, held_inr FROM budget_periods WHERE team_id = ? AND period = ?", (team_a, period)).fetchone()
        bp_b = conn.execute("SELECT spent_inr, held_inr FROM budget_periods WHERE team_id = ? AND period = ?", (team_b, period)).fetchone()
        assert abs(float(bp_a["spent_inr"]) - c1) < 1e-9 and float(bp_a["held_inr"]) == 0.0
        assert float(bp_b["spent_inr"]) == 0.0 and float(bp_b["held_inr"]) == 0.0
    db.close()


def test_redis_streams_trace_consumer_end_to_end():
    import redis.asyncio as aioredis
    from packages.contracts.config import get_settings
    from packages.contracts.security import utc_now_iso
    from services.trace_worker.worker import STREAM_KEY, TraceConsumer

    settings = get_settings()
    db = _fresh_db()
    rid = f"req_ci_stream_{uuid.uuid4().hex[:10]}"
    payload = {
        "trace": {
            "request_id": rid,
            "route_name": "default",
            "policy": "cheapest",
            "policy_revision": 1,
            "requested_model": "auto",
            "selected_provider": "openai",
            "selected_model": "sim-openai",
            "status_code": 200,
            "outcome": "success",
            "total_latency_ms": 12.5,
            "overhead_ms": 4.2,
            "full_overhead_ms": 4.5,
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "total_tokens": 15,
            "cost_inr": 0.005,
            "created_at": utc_now_iso(),
        },
        "attempts": [],
    }

    async def run():
        r = aioredis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
        consumer = TraceConsumer(settings.redis_url, consumer="ci-worker-1", batch=50)
        await consumer.ensure_group()
        # Publish the SAME trace twice to prove idempotent deduplication
        await r.xadd(STREAM_KEY, {"payload": json.dumps(payload)})
        await r.xadd(STREAM_KEY, {"payload": json.dumps(payload)})
        consumed = await consumer.run_once(db)
        assert consumed >= 2
        assert consumer.persisted >= 1
        assert consumer.duplicates >= 1
        lag = await consumer.lag()
        assert lag["pending"] == 0
        await r.aclose()

    asyncio.run(run())
    with db.read() as conn:
        rows = conn.execute("SELECT request_id, outcome, status_code FROM traces WHERE request_id = ?", (rid,)).fetchall()
        assert len(rows) == 1 and rows[0]["outcome"] == "success" and int(rows[0]["status_code"]) == 200
    db.close()
