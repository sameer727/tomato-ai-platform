"""Infrastructure + deployment config checks that run without Docker or live providers."""
from __future__ import annotations

import re
from pathlib import Path

from packages.storage.db import _SCHEMA_SQL, translate_postgres_sql

ROOT = Path(__file__).resolve().parents[1]


def test_postgres_sql_translation_placeholders_and_ignore():
    assert translate_postgres_sql("SELECT * FROM teams WHERE id = ?") == "SELECT * FROM teams WHERE id = %s"
    translated = translate_postgres_sql("INSERT OR IGNORE INTO api_keys (id) VALUES (?)")
    assert translated.startswith("INSERT INTO api_keys")
    assert translated.endswith("ON CONFLICT DO NOTHING")
    assert "%s" in translated


def test_postgres_migration_matches_sqlite_schema_tables():
    sqlite_tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", _SCHEMA_SQL))
    migration = (ROOT / "db" / "migrations" / "001_postgres_pgvector.sql").read_text(encoding="utf-8")
    pg_tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", migration))
    assert sqlite_tables <= pg_tables, f"missing in PG migration: {sqlite_tables - pg_tables}"
    assert "CREATE EXTENSION IF NOT EXISTS vector" in migration
    assert "embedding vector(384)" in migration
    assert "full_overhead_ms" in migration
    assert "CREATE TABLE IF NOT EXISTS support_tickets" in migration


def test_compose_defines_full_stack_and_services_health():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    for service in (
        "postgres", "redis", "simulator", "gateway", "control",
        "refund_agent", "trace_worker", "eval_worker", "admin", "edge", "ops",
    ):
        assert re.search(rf"^  {service}:", compose, re.MULTILINE), f"missing service {service}"
    assert "STORAGE_BACKEND: postgres" in compose
    assert "REDIS_BACKEND: redis" in compose
    assert "pgvector/pgvector" in compose
    assert "services.trace_worker.worker" in compose
    assert "services.eval_worker.main" in compose
    assert "scripts.ops" in compose


def test_dockerfile_builds_admin_and_installs_prod_extras():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "AS admin-build" in dockerfile
    assert "npm run build" in dockerfile
    assert "requirements-prod.txt" in dockerfile
    assert "apps/admin/dist" in dockerfile


def test_caddy_routes_all_public_surfaces_with_sse_flush():
    caddy = (ROOT / "infra" / "Caddyfile").read_text(encoding="utf-8")
    for route in ("/v1/*", "/api/eval/*", "/api/admin/*", "/api/agent/*", "/health/*"):
        assert route in caddy, f"missing route {route}"
    assert "flush_interval -1" in caddy


async def test_stream_trace_has_first_content_and_full_overhead(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.chat(
            key,
            model="auto",
            stream=True,
            stream_options={"include_usage": True},
            messages=[{"role": "user", "content": "Reply with OK."}],
        )
        assert r.status_code == 200
        request_id = r.headers["X-Request-Id"]
        await p.drain_traces()
        admin = await p.admin()
        resp = await p.client.get(f"/api/admin/traces/{request_id}", headers=admin)
        trace = resp.json()
        assert resp.status_code == 200
        assert trace["overhead_ms"] is not None and trace["overhead_ms"] >= 0
        assert trace["full_overhead_ms"] is not None and trace["full_overhead_ms"] >= 0
        assert trace["prompt_tokens"] > 0 and trace["cost_inr"] >= 0
