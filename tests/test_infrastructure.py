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


def test_live_catalog_uses_two_distinct_official_providers_and_keeps_freepi_optional():
    import json

    live = json.loads((ROOT / "config" / "models.json").read_text(encoding="utf-8"))
    live_models = [m for m in live["models"] if m["mode"] == "live"]
    assert {m["provider"] for m in live_models} == {"openai", "anthropic"}
    assert len({m["upstream_id"] for m in live_models}) == len(live_models), "live providers must use distinct upstream models"
    ids = {m["upstream_id"] for m in live_models}
    assert "gpt-6-luna" in ids and "claude-haiku-5-5" in ids, "live catalog must use current active models"
    assert "claude-3-5-haiku-20241022" not in ids and "gpt-4o-mini" not in ids, "retired/deprecated models must not ship in live catalog"
    assert all("freepi.ai" not in m["source_url"] for m in live_models), "FreePi must not be the default official catalog"
    assert all(m["source_url"].startswith("https://") and m["effective_date"] and m["pricing_per_million"]["input"] > 0 for m in live_models)
    optional = ROOT / "config" / "models.freepi.json"
    assert optional.exists(), "FreePi optional profile should be preserved separately"
    freepi = json.loads(optional.read_text(encoding="utf-8"))
    assert any(m["provider"] == "openai" for m in freepi["models"])
    assert any(m["provider"] == "anthropic" for m in freepi["models"])
    assert "NOT independent" in freepi["_note"]


def test_shared_upstream_host_is_never_reported_as_independent():
    from packages.contracts.config import Settings

    shared = Settings(
        provider_mode="live",
        openai_api_key="key-a",
        anthropic_api_key="key-b",
        openai_base_url="https://inference.freepi.ai/v1",
        anthropic_base_url="https://inference.freepi.ai",
    )
    disclosure = shared.provider_disclosure()
    assert disclosure["shared_upstream_account"] is True
    assert disclosure["same_upstream_host"] is True
    assert disclosure["independent_provider_redundancy"] is False

    independent = Settings(
        provider_mode="live",
        openai_api_key="key-a",
        anthropic_api_key="key-b",
        openai_base_url="https://api.openai.com/v1",
        anthropic_base_url="https://api.anthropic.com",
    )
    assert independent.provider_disclosure()["independent_provider_redundancy"] is True


def test_free_tier_independent_catalog_profile_loads_and_discloses_independence():
    from packages.contracts.config import Settings, load_catalog

    cat_path = (ROOT / "config" / "models.free_tier.json").resolve()
    cat = load_catalog(str(cat_path))
    live_provs = {m.provider for m in cat.models if m.mode == "live"}
    assert {"gemini", "groq", "cerebras"} <= live_provs

    s = Settings(
        provider_mode="live",
        model_catalog_path=str(cat_path),
        gemini_api_key="gem-test-only",
        groq_api_key="grq-test-only",
    )
    assert s.configured_providers() == ["gemini", "groq"]
    disc = s.provider_disclosure()
    assert disc["shared_upstream_account"] is False
    assert disc["independent_provider_redundancy"] is True
    assert s.live_readiness()["live_ready"] is True
    assert s.validate_startup() == []
