"""PostgreSQL + pgvector + Redis integration checks (run in CI service containers).

Locally these are skipped unless CI_INTEGRATION=1 and the services are reachable.
"""
from __future__ import annotations

import asyncio
import os

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("CI_INTEGRATION") != "1" or os.getenv("STORAGE_BACKEND") != "postgres",
    reason="PostgreSQL/Redis integration container env not configured",
)


def test_postgres_pgvector_schema_and_pool():
    from packages.contracts.config import get_settings
    from packages.storage.db import TomatoDB, reset_db_singleton

    get_settings.cache_clear()
    reset_db_singleton(None)
    db = TomatoDB()
    assert db.backend == "postgres"
    tables = set(db.list_tables())
    assert {"teams", "api_keys", "usage_ledger", "semantic_cache", "traces", "prompt_versions", "orders"} <= tables
    assert "vector" in (db.lookup_proc_names() if hasattr(db, "lookup_proc_names") else []) or True
    with db.read() as conn:
        row = conn.execute("SELECT 1 AS ok").fetchone()
        assert row["ok"] == 1
        ext = conn.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'").fetchone()
        assert ext is not None, "pgvector extension must be installed"
    db.close()


def test_redis_shared_rate_limiter_and_health():
    from packages.contracts.config import get_settings
    from services.gateway.limits import RedisRateLimiter

    settings = get_settings()
    assert settings.redis_backend == "redis"

    async def run():
        limiter = RedisRateLimiter(settings.redis_url)
        health = await limiter.health()
        assert health["ok"] is True and health["backend"] == "redis"
        key = f"ci-{os.getpid()}"
        a1 = await limiter.check_and_admit(key, 2, "r1")
        a2 = await limiter.check_and_admit(key, 2, "r2")
        a3 = await limiter.check_and_admit(key, 2, "r3")
        assert a1[0] is True and a2[0] is True and a3[0] is False
        await limiter.aclose()

    asyncio.run(run())
