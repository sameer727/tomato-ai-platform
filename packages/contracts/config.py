from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv(override=False)

ROOT_DIR = Path(__file__).resolve().parents[2]


class ModelPricing(BaseModel):
    input: float = 0.0
    cached_input: float = 0.0
    cache_creation_input: float = 0.0
    cache_read_input: float = 0.0
    output: float = 0.0


class ModelCatalogEntry(BaseModel):
    alias: str
    provider: Literal["openai", "anthropic", "gemini", "groq", "cerebras", "freepi"]
    upstream_id: str
    mode: Literal["live", "simulator"]
    context_limit: int = 128000
    output_cap: int = 4096
    supports_streaming: bool = True
    supports_tools: bool = True
    supports_json_schema: bool = False
    quality_rank: int = 50
    latency_seed_ms: int = 500
    priority: int = 100
    currency: str = "USD"
    pricing_per_million: ModelPricing
    source_url: str = ""
    effective_date: str = ""
    chat_reasoning_effort: str | None = None


class ModelCatalog(BaseModel):
    catalog_version: str
    usd_inr_default: float = 84.0
    models: list[ModelCatalogEntry] = Field(default_factory=list)


class Settings(BaseModel):
    app_env: str = Field(default_factory=lambda: os.getenv("APP_ENV", "local"))
    provider_mode: Literal["simulator", "live"] = Field(
        default_factory=lambda: os.getenv("PROVIDER_MODE", "simulator")  # type: ignore[arg-type]
    )
    tomato_eval_hooks: bool = Field(
        default_factory=lambda: os.getenv("TOMATO_EVAL_HOOKS", "false").lower() in ("1", "true", "yes")
    )
    allow_single_provider_live: bool = Field(
        default_factory=lambda: os.getenv("ALLOW_SINGLE_PROVIDER_LIVE", "false").lower() in ("1", "true", "yes")
    )
    show_demo_password_hint: bool = Field(
        default_factory=lambda: os.getenv("SHOW_DEMO_PASSWORD_HINT", "false").lower() in ("1", "true", "yes")
    )
    public_base_url: str = Field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "http://localhost:8080"))
    internal_gateway_url: str = Field(
        default_factory=lambda: os.getenv("INTERNAL_GATEWAY_URL", "http://localhost:8080/v1")
    )
    storage_backend: Literal["sqlite", "postgres"] = Field(
        default_factory=lambda: os.getenv("STORAGE_BACKEND", "sqlite")  # type: ignore[arg-type]
    )
    sqlite_path: str = Field(default_factory=lambda: os.getenv("SQLITE_PATH", str(ROOT_DIR / "data" / "tomato.db")))
    database_url: str = Field(default_factory=lambda: os.getenv("DATABASE_URL", ""))
    redis_backend: Literal["memory", "redis"] = Field(
        default_factory=lambda: os.getenv("REDIS_BACKEND", "memory")  # type: ignore[arg-type]
    )
    redis_url: str = Field(default_factory=lambda: os.getenv("REDIS_URL", "redis://redis:6379/0"))

    openai_api_key: str = Field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    openai_model: str = Field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-6-luna"))
    openai_base_url: str = Field(default_factory=lambda: os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    anthropic_api_key: str = Field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    anthropic_model: str = Field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"))
    anthropic_version: str = Field(default_factory=lambda: os.getenv("ANTHROPIC_VERSION", "2023-06-01"))
    anthropic_base_url: str = Field(default_factory=lambda: os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
    gemini_api_key: str = Field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_base_url: str = Field(
        default_factory=lambda: os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
    )
    groq_api_key: str = Field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_base_url: str = Field(default_factory=lambda: os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"))
    cerebras_api_key: str = Field(default_factory=lambda: os.getenv("CEREBRAS_API_KEY", ""))
    cerebras_base_url: str = Field(default_factory=lambda: os.getenv("CEREBRAS_BASE_URL", "https://api.cerebras.ai/v1"))
    freepi_api_key: str = Field(default_factory=lambda: os.getenv("FREEPI_API_KEY", ""))
    freepi_base_url: str = Field(default_factory=lambda: os.getenv("FREEPI_BASE_URL", "https://inference.freepi.ai/v1"))
    freepi_model: str = Field(default_factory=lambda: os.getenv("FREEPI_MODEL", "deepseek-v4.1-flash"))
    provider_account_label: str = Field(
        default_factory=lambda: os.getenv("PROVIDER_ACCOUNT_LABEL", ""),
        description="Optional disclosure label when both adapters share one upstream account.",
    )
    simulator_base_url: str = Field(default_factory=lambda: os.getenv("SIMULATOR_BASE_URL", "http://localhost:8005"))

    model_catalog_path: str = Field(
        default_factory=lambda: os.getenv("MODEL_CATALOG_PATH", str(ROOT_DIR / "config" / "models.json"))
    )
    usd_inr: float = Field(default_factory=lambda: float(os.getenv("USD_INR", "84.0")))

    key_hash_pepper: str = Field(
        default_factory=lambda: os.getenv("KEY_HASH_PEPPER", "local-dev-pepper-change-in-production")
    )
    admin_session_secret: str = Field(
        default_factory=lambda: os.getenv("ADMIN_SESSION_SECRET", "local-admin-secret-change-in-production")
    )
    admin_bootstrap_password: str = Field(
        default_factory=lambda: os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "tomato-admin-local")
    )
    agent_gateway_key: str = Field(default_factory=lambda: os.getenv("AGENT_GATEWAY_KEY", ""))
    eval_gateway_key: str = Field(default_factory=lambda: os.getenv("EVAL_GATEWAY_KEY", ""))

    default_rpm: int = Field(default_factory=lambda: int(os.getenv("DEFAULT_RPM", "60")))
    default_token_budget: int = Field(default_factory=lambda: int(os.getenv("DEFAULT_TOKEN_BUDGET", "250000")))
    default_budget_inr: float = Field(default_factory=lambda: float(os.getenv("DEFAULT_BUDGET_INR", "100")))
    eval_global_budget_inr: float = Field(default_factory=lambda: float(os.getenv("EVAL_GLOBAL_BUDGET_INR", "1000")))
    eval_team_ttl_hours: int = Field(default_factory=lambda: int(os.getenv("EVAL_TEAM_TTL_HOURS", "24")))
    eval_rpm: int = Field(default_factory=lambda: int(os.getenv("EVAL_RPM", "0")))
    eval_concurrency: int = Field(default_factory=lambda: int(os.getenv("EVAL_CONCURRENCY", "1")))
    eval_max_retries: int = Field(default_factory=lambda: int(os.getenv("EVAL_MAX_RETRIES", "4")))
    eval_retry_base_seconds: float = Field(default_factory=lambda: float(os.getenv("EVAL_RETRY_BASE_SECONDS", "2.0")))

    embedding_backend: str = Field(default_factory=lambda: os.getenv("EMBEDDING_BACKEND", "auto"))
    embedding_timeout_ms: int = Field(default_factory=lambda: int(os.getenv("EMBEDDING_TIMEOUT_MS", "250")))
    embedding_model: str = Field(
        default_factory=lambda: os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    )
    cache_similarity_threshold: float = Field(
        default_factory=lambda: float(os.getenv("CACHE_SIMILARITY_THRESHOLD", "0.93"))
    )
    cache_ttl_seconds: int = Field(default_factory=lambda: int(os.getenv("CACHE_TTL_SECONDS", "900")))

    request_deadline_ms: int = Field(default_factory=lambda: int(os.getenv("REQUEST_DEADLINE_MS", "45000")))
    first_event_timeout_ms: int = Field(default_factory=lambda: int(os.getenv("FIRST_EVENT_TIMEOUT_MS", "8000")))
    stream_idle_timeout_ms: int = Field(default_factory=lambda: int(os.getenv("STREAM_IDLE_TIMEOUT_MS", "12000")))
    breaker_failure_threshold: int = Field(default_factory=lambda: int(os.getenv("BREAKER_FAILURE_THRESHOLD", "5")))
    breaker_window_seconds: int = Field(default_factory=lambda: int(os.getenv("BREAKER_WINDOW_SECONDS", "30")))
    breaker_open_seconds: int = Field(default_factory=lambda: int(os.getenv("BREAKER_OPEN_SECONDS", "30")))

    trace_buffer_size: int = Field(default_factory=lambda: int(os.getenv("TRACE_BUFFER_SIZE", "10000")))
    trace_batch_size: int = Field(default_factory=lambda: int(os.getenv("TRACE_BATCH_SIZE", "200")))
    trace_flush_interval_ms: int = Field(default_factory=lambda: int(os.getenv("TRACE_FLUSH_INTERVAL_MS", "200")))
    shadow_enabled: bool = Field(
        default_factory=lambda: os.getenv("SHADOW_ENABLED", "false").lower() in ("1", "true", "yes")
    )
    shadow_sample_rate: float = Field(default_factory=lambda: float(os.getenv("SHADOW_SAMPLE_RATE", "0.1")))
    shadow_budget_inr: float = Field(default_factory=lambda: float(os.getenv("SHADOW_BUDGET_INR", "25")))
    max_body_bytes: int = Field(default_factory=lambda: int(os.getenv("MAX_BODY_BYTES", str(2 * 1024 * 1024))))

    def configured_providers(self) -> list[str]:
        if self.provider_mode == "simulator":
            return ["openai", "anthropic"]
        providers: list[str] = []
        if self.openai_api_key:
            providers.append("openai")
        if self.anthropic_api_key:
            providers.append("anthropic")
        if self.gemini_api_key:
            providers.append("gemini")
        if self.groq_api_key:
            providers.append("groq")
        if self.cerebras_api_key:
            providers.append("cerebras")
        if self.freepi_api_key:
            providers.append("freepi")
        return providers

    def provider_endpoints_and_keys(self) -> dict[str, tuple[str, str]]:
        return {
            "openai": (self.openai_base_url, self.openai_api_key),
            "anthropic": (self.anthropic_base_url, self.anthropic_api_key),
            "gemini": (self.gemini_base_url, self.gemini_api_key),
            "groq": (self.groq_base_url, self.groq_api_key),
            "cerebras": (self.cerebras_base_url, self.cerebras_api_key),
            "freepi": (self.freepi_base_url, self.freepi_api_key),
        }

    def provider_disclosure(self) -> dict[str, Any]:
        """Describe honestly whether active adapters share one upstream account.

        A single vendor account exposed through two wire formats (for example an
        optional FreePi proxy) still produces two real HTTP adapters, but it is not
        independent provider redundancy. Any shared base host, shared key, or an
        explicit provider account label marks the deployment as shared.
        """
        def _host(url: str) -> str:
            try:
                return (urlparse(url if "://" in url else "https://" + url).hostname or "").lower()
            except Exception:
                return ""

        mapping = self.provider_endpoints_and_keys()
        active = self.configured_providers()
        active_hosts = {p: _host(mapping[p][0]) for p in active if p in mapping}
        active_keys = [mapping[p][1] for p in active if p in mapping and mapping[p][1]]
        non_empty_hosts = [h for h in active_hosts.values() if h]
        same_host = len(non_empty_hosts) != len(set(non_empty_hosts)) if len(non_empty_hosts) >= 2 else False
        same_key = len(active_keys) != len(set(active_keys)) if len(active_keys) >= 2 else False
        same_account = bool(self.provider_account_label or same_host or same_key)
        return {
            "shared_upstream_account": same_account,
            "label": self.provider_account_label or ("shared-account" if same_account else ""),
            "independent_provider_redundancy": len(active) >= 2 and not same_account,
            "openai_base_host": _host(self.openai_base_url),
            "anthropic_base_host": _host(self.anthropic_base_url),
            "active_provider_hosts": active_hosts,
            "same_upstream_host": same_host,
            "same_api_key": same_key,
        }

    def live_readiness(self) -> dict[str, Any]:
        configured = self.configured_providers() if self.provider_mode == "live" else [
            p for p, (_u, k) in self.provider_endpoints_and_keys().items() if k
        ]
        missing = []
        if len(configured) < 2:
            if not self.openai_api_key and not self.gemini_api_key:
                missing.append("OPENAI_API_KEY (or GEMINI_API_KEY)")
            if not self.anthropic_api_key and not self.groq_api_key and not self.cerebras_api_key and not self.freepi_api_key:
                missing.append("ANTHROPIC_API_KEY (or GROQ_API_KEY / CEREBRAS_API_KEY / FREEPI_API_KEY)")
            if not missing:
                missing.append("at least two independent provider API keys")
        catalog_models = []
        try:
            catalog_models = load_catalog(self.model_catalog_path).models
        except Exception as exc:  # pragma: no cover - surfaced in readiness payload
            missing.append(f"MODEL_CATALOG_PATH ({exc.__class__.__name__})")
        disc = self.provider_disclosure()
        # In single-provider mode, independent redundancy is strictly False.
        if len(configured) < 2:
            disc = {**disc, "independent_provider_redundancy": False}
        live_entries = [m for m in catalog_models if m.mode == "live"]
        available_models = [m for m in live_entries if m.provider in configured]
        live_providers = {m.provider for m in live_entries}
        for provider in configured:
            if provider not in live_providers:
                missing.append(f"live catalog entry for {provider}")
        incomplete = [
            m.alias
            for m in available_models
            if not m.source_url or not m.effective_date
        ]
        if incomplete:
            missing.append(f"complete metadata for {', '.join(incomplete)}")
        has_catalog_error = any(m.startswith("MODEL_CATALOG_PATH") or m.startswith("live catalog entry") or m.startswith("complete metadata") for m in missing)
        configured_count = len(configured)
        available_count = len(available_models)
        indep_redundancy = bool(configured_count >= 2 and disc.get("independent_provider_redundancy"))
        live_operational = bool(
            configured_count >= 1
            and available_count >= 1
            and not has_catalog_error
            and (configured_count >= 2 or self.allow_single_provider_live)
        )
        assignment_met = bool(configured_count >= 2 and available_count >= 2 and indep_redundancy and not has_catalog_error)
        return {
            "provider_mode": self.provider_mode,
            "configured_providers": self.configured_providers(),
            "configured_provider_count": configured_count,
            "available_model_count": available_count,
            "allow_single_provider_live": self.allow_single_provider_live,
            "live_operational": live_operational,
            "independent_provider_redundancy": indep_redundancy,
            "assignment_provider_requirement_met": assignment_met,
            "live_ready": len(missing) == 0,
            "missing_credentials": missing,
            "disclosure": disc,
        }

    def validate_startup(self) -> list[str]:
        """Validate configuration at gateway startup.

        In ``PROVIDER_MODE=live``, missing credentials or catalog entries raise
        ``RuntimeError`` rather than silently downgrading to the simulator.
        Single-provider live operation is permitted ONLY when
        ``ALLOW_SINGLE_PROVIDER_LIVE=true`` is explicitly set.
        Returns a list of non-fatal warning strings (never containing secrets).
        """
        warnings: list[str] = []
        if self.provider_mode == "live":
            readiness = self.live_readiness()
            if readiness["configured_provider_count"] == 0:
                raise RuntimeError(
                    "PROVIDER_MODE=live startup rejected: no provider API key is configured. "
                    "Never silently falling back to simulator mode."
                )
            if readiness["available_model_count"] == 0:
                missing = ", ".join(readiness["missing_credentials"])
                raise RuntimeError(
                    f"PROVIDER_MODE=live startup rejected: no eligible live models in catalog ({missing})."
                )
            if readiness["configured_provider_count"] < 2:
                if not self.allow_single_provider_live:
                    missing = ", ".join(readiness["missing_credentials"])
                    raise RuntimeError(
                        f"PROVIDER_MODE=live startup rejected: fewer than 2 providers configured ({missing}). "
                        "Set ALLOW_SINGLE_PROVIDER_LIVE=true explicitly for single-provider development mode."
                    )
                warnings.append(
                    "ALLOW_SINGLE_PROVIDER_LIVE=true: running with 1 provider; "
                    "independent_provider_redundancy=false, assignment_provider_requirement_met=false."
                )
            disc = readiness["disclosure"]
            if disc.get("shared_upstream_account"):
                warnings.append(
                    "shared_upstream_account=true: adapters share host/key/account label and do NOT provide "
                    "independent provider redundancy."
                )
        if self.app_env == "production":
            if not self.admin_bootstrap_password or self.admin_bootstrap_password == "tomato-admin-local" or len(self.admin_bootstrap_password) < 12:
                raise RuntimeError(
                    "APP_ENV=production rejected: set a strong non-default ADMIN_BOOTSTRAP_PASSWORD (>= 12 chars)."
                )
            if "change-in-production" in self.key_hash_pepper or "change-in-production" in self.admin_session_secret:
                raise RuntimeError(
                    "APP_ENV=production rejected: replace default KEY_HASH_PEPPER and ADMIN_SESSION_SECRET."
                )
            if self.tomato_eval_hooks:
                warnings.append(
                    "TOMATO_EVAL_HOOKS=true in production; disable after controlled grading window completes."
                )
        return warnings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=16)
def _load_catalog_cached(target_str: str) -> ModelCatalog:
    data = json.loads(Path(target_str).read_text(encoding="utf-8"))
    return ModelCatalog.model_validate(data)


def load_catalog(path: str | None = None) -> ModelCatalog:
    target = Path(path or get_settings().model_catalog_path).resolve()
    return _load_catalog_cached(str(target))


def get_active_models(settings: Settings | None = None) -> list[ModelCatalogEntry]:
    s = settings or get_settings()
    catalog = load_catalog(s.model_catalog_path)
    configured = set(s.configured_providers())
    return [m for m in catalog.models if m.mode == s.provider_mode and m.provider in configured]
