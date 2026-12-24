"""Infrastructure + deployment config checks that run without Docker or live providers."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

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
        openai_api_key="", anthropic_api_key="", cerebras_api_key="", freepi_api_key="",
        gemini_api_key="gem-test-only",
        groq_api_key="grq-test-only",
    )
    assert s.configured_providers() == ["gemini", "groq"]
    disc = s.provider_disclosure()
    assert disc["shared_upstream_account"] is False
    assert disc["independent_provider_redundancy"] is True
    assert s.live_readiness()["live_ready"] is True
    assert s.validate_startup() == []


def test_all_four_catalog_profiles_filter_uncredentialed_providers():
    from packages.contracts.config import Settings, get_active_models

    empty = dict(
        openai_api_key="", anthropic_api_key="",
        gemini_api_key="", groq_api_key="", cerebras_api_key="", freepi_api_key="",
    )

    # 1. Simulator profile
    s_sim = Settings(provider_mode="simulator", model_catalog_path=str((ROOT / "config" / "models.json").resolve()), **empty)
    assert {m.provider for m in get_active_models(s_sim)} == {"openai", "anthropic"}

    # 2. Native OpenAI + Anthropic profile
    s_nat = Settings(
        provider_mode="live",
        model_catalog_path=str((ROOT / "config" / "models.json").resolve()),
        **{**empty, "openai_api_key": "oa-test", "anthropic_api_key": "an-test"},
    )
    assert s_nat.configured_providers() == ["openai", "anthropic"]
    assert {m.provider for m in get_active_models(s_nat)} == {"openai", "anthropic"}

    # 3. Gemini + Groq profile — Cerebras MUST NOT be eligible without its key!
    free_cat = str((ROOT / "config" / "models.free_tier.json").resolve())
    s_gg = Settings(provider_mode="live", model_catalog_path=free_cat, **{**empty, "gemini_api_key": "gm-test", "groq_api_key": "gq-test"})
    assert s_gg.configured_providers() == ["gemini", "groq"]
    active_gg = {m.provider for m in get_active_models(s_gg)}
    assert active_gg == {"gemini", "groq"} and "cerebras" not in active_gg

    # 4. Gemini + Cerebras profile — Groq MUST NOT be eligible without its key!
    s_gc = Settings(provider_mode="live", model_catalog_path=free_cat, **{**empty, "gemini_api_key": "gm-test", "cerebras_api_key": "cb-test"})
    assert s_gc.configured_providers() == ["gemini", "cerebras"]
    active_gc = {m.provider for m in get_active_models(s_gc)}
    assert active_gc == {"gemini", "cerebras"} and "groq" not in active_gc


def test_compose_does_not_hardcode_model_catalog_path():
    text = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "MODEL_CATALOG_PATH: /app/config/models.json" not in text
    assert text.count("MODEL_CATALOG_PATH: ${MODEL_CATALOG_PATH:-/app/config/models.json}") == 4


def test_openai_compat_payload_normalization_per_provider():
    from packages.contracts.config import ModelCatalogEntry, ModelPricing
    from services.gateway.providers import _build_openai_compat_payload

    def _entry(prov: str, uid: str, eff: str | None = None) -> ModelCatalogEntry:
        return ModelCatalogEntry(
            alias=f"a-{prov}", provider=prov, upstream_id=uid, mode="live",
            pricing_per_million=ModelPricing(input=0.0, output=0.0),
            chat_reasoning_effort=eff,
        )

    msgs = [{"role": "user", "content": "hi"}]
    rf = {"type": "json_object"}
    tools = [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]

    p_groq = _build_openai_compat_payload(_entry("groq", "openai/gpt-oss-120b"), messages=msgs, max_tokens=128, stream=False, tools=tools, tool_choice="auto", response_format=rf)
    assert p_groq["max_completion_tokens"] == 128 and "max_tokens" not in p_groq and p_groq["response_format"] == rf and p_groq["tool_choice"] == "auto"

    p_cb = _build_openai_compat_payload(_entry("cerebras", "gpt-oss-120b"), messages=msgs, max_tokens=64, stream=True)
    assert p_cb["max_completion_tokens"] == 64 and "max_tokens" not in p_cb and p_cb["stream_options"] == {"include_usage": True} and "response_format" not in p_cb

    p_gem = _build_openai_compat_payload(_entry("gemini", "gemini-2.5-flash"), messages=msgs, max_tokens=256, stream=True)
    assert p_gem["max_tokens"] == 256 and "max_completion_tokens" not in p_gem and "reasoning_effort" not in p_gem

    p_oa = _build_openai_compat_payload(_entry("openai", "gpt-6-luna", "none"), messages=msgs, max_tokens=64, stream=False)
    assert p_oa["max_tokens"] == 64 and p_oa["reasoning_effort"] == "none"


def test_production_startup_rejects_default_secrets():
    from packages.contracts.config import Settings

    s_default_pw = Settings(
        app_env="production", provider_mode="simulator",
        admin_bootstrap_password="tomato-admin-local",
        key_hash_pepper="a" * 32, admin_session_secret="b" * 32,
    )
    with pytest.raises(RuntimeError, match="ADMIN_BOOTSTRAP_PASSWORD"):
        s_default_pw.validate_startup()

    s_default_pepper = Settings(
        app_env="production", provider_mode="simulator",
        admin_bootstrap_password="strong-unique-password-123",
        key_hash_pepper="local-dev-pepper-change-in-production",
        admin_session_secret="local-admin-secret-change-in-production",
    )
    with pytest.raises(RuntimeError, match="KEY_HASH_PEPPER"):
        s_default_pepper.validate_startup()


def test_control_resolve_active_providers_queries_gateway_when_keyless(monkeypatch):
    from unittest.mock import MagicMock

    from packages.contracts.config import Settings
    from services.control.app import _resolve_active_providers

    s = Settings(
        provider_mode="live",
        openai_api_key="", anthropic_api_key="", gemini_api_key="", groq_api_key="", cerebras_api_key="",
        internal_gateway_url="http://gateway:8000/v1",
    )
    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = {"providers": ["gemini", "groq"]}
    monkeypatch.setattr("httpx.get", lambda url, timeout=1.5: fake_resp)
    assert _resolve_active_providers(s) == ["gemini", "groq"]


def test_gemini_freepi_catalog_profile_and_truthful_identity():
    from packages.contracts.config import Settings, get_active_models, load_catalog
    from services.gateway.providers import _build_openai_compat_payload

    cat_path = (ROOT / "config" / "models.gemini_freepi.json").resolve()
    cat = load_catalog(str(cat_path))
    live = [m for m in cat.models if m.mode == "live"]
    assert {m.provider for m in live} == {"gemini", "freepi"}
    assert "openai" not in {m.provider for m in live} and "anthropic" not in {m.provider for m in live}

    ids = {m.provider: m.upstream_id for m in live}
    assert ids["gemini"] == "gemini-3.1-flash-lite"
    assert ids["freepi"] == "deepseek-v4.1-flash"
    gem_model = next(m for m in live if m.provider == "gemini")
    assert gem_model.chat_reasoning_effort == "none"

    s = Settings(
        provider_mode="live",
        model_catalog_path=str(cat_path),
        openai_api_key="", anthropic_api_key="", groq_api_key="", cerebras_api_key="",
        gemini_api_key="gem-test",
        freepi_api_key="fp-test",
    )
    assert s.configured_providers() == ["gemini", "freepi"]
    assert {m.provider for m in get_active_models(s)} == {"gemini", "freepi"}
    disc = s.provider_disclosure()
    assert disc["independent_provider_redundancy"] is True
    assert disc["same_upstream_host"] is False
    assert disc["same_api_key"] is False
    assert s.live_readiness()["live_ready"] is True

    # Single-provider fallback guard: only Gemini set -> only Gemini eligible
    s_only_gem = Settings(provider_mode="live", model_catalog_path=str(cat_path), gemini_api_key="gem-test", freepi_api_key="")
    assert s_only_gem.configured_providers() == ["gemini"]
    assert s_only_gem.live_readiness()["live_ready"] is False

    # FreePi payload uses standard max_tokens
    fp_model = next(m for m in live if m.provider == "freepi")
    payload = _build_openai_compat_payload(fp_model, messages=[{"role": "user", "content": "hi"}], max_tokens=64, stream=True)
    assert payload["max_tokens"] == 64 and payload["model"] == "deepseek-v4.1-flash" and payload["stream_options"] == {"include_usage": True}


def test_gemini_only_single_provider_mode_readiness_indicators():
    from packages.contracts.config import Settings, get_active_models, load_catalog

    cat_path = str((ROOT / "config" / "models.gemini_only.json").resolve())
    cat = load_catalog(cat_path)
    assert len(cat.models) == 2
    assert {m.provider for m in cat.models} == {"gemini"}
    assert {m.upstream_id for m in cat.models} == {"gemini-3.1-flash-lite", "gemini-3-flash-preview"}

    common = dict(
        provider_mode="live", model_catalog_path=cat_path,
        openai_api_key="", anthropic_api_key="", groq_api_key="", cerebras_api_key="", freepi_api_key="",
        gemini_api_key="gem-test",
    )

    # Without ALLOW_SINGLE_PROVIDER_LIVE=true, startup must be rejected
    s_strict = Settings(**common, allow_single_provider_live=False)
    assert s_strict.live_readiness()["live_operational"] is False
    with pytest.raises(RuntimeError, match="ALLOW_SINGLE_PROVIDER_LIVE"):
        s_strict.validate_startup()

    # With ALLOW_SINGLE_PROVIDER_LIVE=true, operational=True while redundancy & requirement_met stay strictly False
    s_single = Settings(**common, allow_single_provider_live=True)
    assert len(get_active_models(s_single)) == 2
    lr = s_single.live_readiness()
    assert lr["live_operational"] is True
    assert lr["configured_provider_count"] == 1
    assert lr["available_model_count"] == 2
    assert lr["independent_provider_redundancy"] is False
    assert s_single.provider_disclosure()["independent_provider_redundancy"] is False
    assert lr["assignment_provider_requirement_met"] is False
    warns = s_single.validate_startup()
    assert any("ALLOW_SINGLE_PROVIDER_LIVE=true" in w for w in warns)


def test_deployment_scripts_use_isolated_venv_and_preserve_cli_env():
    ver_reqs = (ROOT / "requirements-verification.txt").read_text(encoding="utf-8")
    for pkg in ("httpx", "python-dotenv", "pydantic"):
        assert pkg in ver_reqs, f"missing {pkg} in requirements-verification.txt"

    cloud_init = (ROOT / "infra" / "oracle-cloud-init.sh").read_text(encoding="utf-8")
    assert "python3-venv" in cloud_init
    assert ".venv-verify" in cloud_init
    assert "requirements-verification.txt" in cloud_init
    assert "DEPLOY_USER" in cloud_init
    assert "systemctl enable --now docker" in cloud_init
    assert "usermod -aG docker" in cloud_init
    assert "chown -R" in cloud_init
    assert "chmod 600" in cloud_init
    assert "ufw allow OpenSSH" in cloud_init

    deploy_sh = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert ".venv-verify/bin/python" in deploy_sh
    assert "requirements-verification.txt" in deploy_sh
    assert "--allow-single-provider" in deploy_sh

    prod_compose = (ROOT / "compose.prod.yaml").read_text(encoding="utf-8")
    assert "ports: !override" in prod_compose

    for script_name in ("verify_gemini_refund_live.py", "verify_gemini_gateway_live.py"):
        src = (ROOT / "scripts" / script_name).read_text(encoding="utf-8")
        assert "load_dotenv(override=False)" in src, f"{script_name} must not override CLI LIVE_BASE_URL"
        assert "load_dotenv(override=True)" not in src
