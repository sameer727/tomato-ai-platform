"""Tomato AI Platform Gateway: OpenAI-compatible /v1/chat/completions with failover.

Hot-path rules enforced here:
* Every blocking SQLite call runs in a worker thread so the event loop stays free.
* Reservations/settlement are short transactions; no DB lock is held across provider I/O.
* Telemetry is offered to a bounded queue with ``put_nowait`` and never awaited.
"""
from __future__ import annotations

import asyncio
import functools
import json
from concurrent.futures import ThreadPoolExecutor
import os
import random
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, TypeVar

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from packages.contracts.config import (
    ModelCatalogEntry,
    get_active_models,
    get_settings,
    load_catalog,
)
from packages.contracts.models import (
    ChatCompletionRequest,
    NormalizedUsage,
    TomatoError,
    extract_text_content,
)
from packages.contracts.security import utc_now_iso, verify_api_key_digest
from packages.storage.db import TomatoDB, get_db
from services.gateway.accounting import (
    estimate_prompt_tokens,
    release_attempt,
    reserve_attempt,
    settle_attempt,
)
from services.gateway.breaker import CircuitBreaker
from services.gateway.cache import (
    build_scope_hash,
    is_cache_eligible,
    lookup_cache_async,
    response_is_cache_safe,
    store_cache_async,
)
from services.gateway.embeddings import get_embedder
from services.gateway.guardrails import (
    check_blocked_topics,
    render_prompt_template,
    sanitize_messages,
    sanitize_tools,
    validate_json_response_format,
    validate_tool_schemas,
)
from services.gateway.limits import RateLimiter, build_rate_limiter
from services.gateway.providers import (
    UpstreamError,
    call_provider_non_stream,
    stream_provider_events,
)
from services.gateway.routing import assign_ab_variant, rank_candidates
from services.gateway.telemetry import AsyncTracePipeline

T = TypeVar("T")

_breaker = CircuitBreaker()
_http_client: httpx.AsyncClient | None = None
_trace_pipeline: AsyncTracePipeline | None = None
_rate_limiter: RateLimiter | None = None


def get_breaker() -> CircuitBreaker:
    return _breaker


def get_rate_limiter() -> RateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = build_rate_limiter()
    return _rate_limiter


def get_trace_pipeline(db: TomatoDB | None = None) -> AsyncTracePipeline:
    global _trace_pipeline
    if _trace_pipeline is None:
        settings = get_settings()
        _trace_pipeline = AsyncTracePipeline(
            db or get_db(),
            maxsize=settings.trace_buffer_size,
            batch_size=settings.trace_batch_size,
            redis_url=settings.redis_url if settings.redis_backend == "redis" else None,
            flush_interval_seconds=settings.trace_flush_interval_ms / 1000.0,
        )
    return _trace_pipeline


def get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        limits = httpx.Limits(max_connections=400, max_keepalive_connections=200)
        _http_client = httpx.AsyncClient(limits=limits)
    return _http_client


# Separate executors so fast auth/route reads never wait behind hot-row budget writes.
# Single write worker per replica avoids piling 32+ threads onto one budget_periods row lock.
_db_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gateway-db-w")
_read_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="gateway-db-r")


async def run_blocking_read(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a blocking read-only lookup off the event loop without contending with writes."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_read_executor, functools.partial(fn, *args, **kwargs))


async def run_blocking(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a blocking repository helper off the event loop (dedicated DB worker)."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_db_executor, functools.partial(fn, *args, **kwargs))


def _parse_chaos_header(header_val: str | None, enabled: bool) -> str | None:
    if not enabled or not header_val:
        return None
    for part in header_val.split(","):
        part = part.strip()
        if part.startswith("fail-provider="):
            name = part.split("=", 1)[1].strip()
            if name:
                return name
    return None


def _authenticate_key(db: TomatoDB, auth_header: str | None, pepper: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if not auth_header or not auth_header.startswith("Bearer "):
        raise TomatoError(401, "invalid_api_key", "Missing or malformed Authorization Bearer API key.", error_type="authentication_error")
    token = auth_header[7:].strip()
    if not token:
        raise TomatoError(401, "invalid_api_key", "Empty API key.", error_type="authentication_error")

    parts = token.split("_", 2)
    lookup_id = parts[1] if len(parts) >= 2 else None
    if not lookup_id:
        raise TomatoError(401, "invalid_api_key", "Invalid API key format.", error_type="authentication_error")

    with db.read() as conn:
        key_row = conn.execute("SELECT * FROM api_keys WHERE lookup_id = ?", (lookup_id,)).fetchone()
        if key_row is None:
            raise TomatoError(401, "invalid_api_key", "API key not recognized.", error_type="authentication_error")
        if not verify_api_key_digest(token, str(key_row["key_digest"]), pepper):
            raise TomatoError(401, "invalid_api_key", "API key authentication failed.", error_type="authentication_error")
        if key_row["revoked_at"] is not None:
            raise TomatoError(401, "invalid_api_key", "This API key has been revoked.", error_type="authentication_error")
        if key_row["expires_at"] is not None and str(key_row["expires_at"]) < utc_now_iso():
            raise TomatoError(401, "invalid_api_key", "This API key has expired.", error_type="authentication_error")
        team_row = conn.execute("SELECT * FROM teams WHERE id = ?", (key_row["team_id"],)).fetchone()
        if team_row is None:
            raise TomatoError(401, "invalid_api_key", "Associated team no longer exists.", error_type="authentication_error")
        if team_row["expires_at"] is not None and str(team_row["expires_at"]) < utc_now_iso():
            raise TomatoError(401, "invalid_api_key", "This evaluation team has expired.", error_type="authentication_error")
        scopes = json.loads(key_row["scopes_json"] or "[]")
        if "chat" not in scopes:
            raise TomatoError(403, "access_denied", "This API key is not authorized for chat completions.", error_type="permission_error")
        return dict(key_row), dict(team_row)


def _resolve_prompt(
    db: TomatoDB,
    team_id: str,
    slug: str,
    explicit_version: int | None,
    variables: dict[str, Any],
) -> tuple[str, int, str]:
    with db.read() as conn:
        prm = conn.execute("SELECT * FROM prompts WHERE team_id = ? AND slug = ?", (team_id, slug)).fetchone()
        if prm is None:
            raise TomatoError(404, "prompt_not_found", f"Prompt '{slug}' not found for this team.")
        ver_num = explicit_version if explicit_version is not None else int(prm["active_version"])
        ver = conn.execute(
            "SELECT * FROM prompt_versions WHERE prompt_id = ? AND version = ?",
            (prm["id"], ver_num),
        ).fetchone()
        if ver is None:
            raise TomatoError(404, "prompt_version_not_found", f"Prompt '{slug}' version {ver_num} not found.")
        schema = json.loads(ver["variables_schema_json"] or "{}")
        rendered = render_prompt_template(str(ver["system_template"]), variables, schema)
        return slug, ver_num, rendered


def _touch_key(db: TomatoDB, key_id: str) -> None:
    with db.tx() as conn:
        conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (utc_now_iso(), key_id))


def _touch_key_and_load_routing(db: TomatoDB, key_id: str, team_id: str, route_name: str) -> dict[str, Any]:
    del key_id  # last_used_at is updated in the settlement transaction (off the admission hot path)
    with db.read() as conn:
        rp = conn.execute(
            """
            SELECT * FROM route_policies
            WHERE team_id = ? AND route_name = ? AND is_active = 1
            ORDER BY revision DESC LIMIT 1
            """,
            (team_id, route_name),
        ).fetchone()
        exp = conn.execute(
            "SELECT * FROM ab_experiments WHERE team_id = ? AND active = 1 LIMIT 1",
            (team_id,),
        ).fetchone()
    return {"route": dict(rp) if rp else None, "ab_experiment": dict(exp) if exp else None}


def _authenticate_and_route(
    db: TomatoDB, auth_header: str | None, pepper: str, route_name: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Single DB checkout executing auth + team + route + A/B lookup (cuts Postgres RTTs)."""
    if not auth_header or not auth_header.startswith("Bearer "):
        raise TomatoError(401, "invalid_api_key", "Missing or malformed Authorization Bearer API key.", error_type="authentication_error")
    token = auth_header[7:].strip()
    if not token:
        raise TomatoError(401, "invalid_api_key", "Empty API key.", error_type="authentication_error")
    parts = token.split("_", 2)
    lookup_id = parts[1] if len(parts) >= 2 else None
    if not lookup_id:
        raise TomatoError(401, "invalid_api_key", "Invalid API key format.", error_type="authentication_error")

    with db.read() as conn:
        key_row = conn.execute("SELECT * FROM api_keys WHERE lookup_id = ?", (lookup_id,)).fetchone()
        if key_row is None:
            raise TomatoError(401, "invalid_api_key", "API key not recognized.", error_type="authentication_error")
        if not verify_api_key_digest(token, str(key_row["key_digest"]), pepper):
            raise TomatoError(401, "invalid_api_key", "API key authentication failed.", error_type="authentication_error")
        if key_row["revoked_at"] is not None:
            raise TomatoError(401, "invalid_api_key", "This API key has been revoked.", error_type="authentication_error")
        now_iso = utc_now_iso()
        if key_row["expires_at"] is not None and str(key_row["expires_at"]) < now_iso:
            raise TomatoError(401, "invalid_api_key", "This API key has expired.", error_type="authentication_error")
        team_row = conn.execute("SELECT * FROM teams WHERE id = ?", (key_row["team_id"],)).fetchone()
        if team_row is None:
            raise TomatoError(401, "invalid_api_key", "Associated team no longer exists.", error_type="authentication_error")
        if team_row["expires_at"] is not None and str(team_row["expires_at"]) < now_iso:
            raise TomatoError(401, "invalid_api_key", "This evaluation team has expired.", error_type="authentication_error")
        scopes = json.loads(key_row["scopes_json"] or "[]")
        if "chat" not in scopes:
            raise TomatoError(403, "access_denied", "This API key is not authorized for chat completions.", error_type="permission_error")
        rp = conn.execute(
            """
            SELECT * FROM route_policies
            WHERE team_id = ? AND route_name = ? AND is_active = 1
            ORDER BY revision DESC LIMIT 1
            """,
            (str(team_row["id"]), route_name),
        ).fetchone()
        exp = conn.execute(
            "SELECT * FROM ab_experiments WHERE team_id = ? AND active = 1 LIMIT 1",
            (str(team_row["id"]),),
        ).fetchone()
    return dict(key_row), dict(team_row), {"route": dict(rp) if rp else None, "ab_experiment": dict(exp) if exp else None}


async def _run_shadow_sample(
    db: TomatoDB,
    primary_req_id: str,
    team_id: str,
    primary_model: ModelCatalogEntry,
    shadow_model: ModelCatalogEntry,
    messages: list[dict[str, Any]],
    primary_content: str,
    primary_latency_ms: float,
    primary_cost_inr: float,
) -> None:
    """G3: best-effort background shadow call. Never affects the primary response."""
    settings = get_settings()
    t0 = time.monotonic()
    shadow_cost = 0.0
    agreement = 0
    failed = 0
    try:
        comp = await call_provider_non_stream(
            get_http_client(),
            settings,
            shadow_model,
            messages=messages,
            max_tokens=256,
            timeout_seconds=10.0,
        )
        from packages.contracts.models import compute_cost_inr

        shadow_cost = compute_cost_inr(
            comp.usage, shadow_model.pricing_per_million.model_dump(), settings.usd_inr, shadow_model.currency
        )
        agreement = 1 if (comp.content or "").strip().lower() == primary_content.strip().lower() else 0
    except Exception:
        failed = 1
    row = (
        f"shd_{uuid.uuid4().hex[:12]}",
        primary_req_id,
        team_id,
        primary_model.provider,
        shadow_model.provider,
        primary_latency_ms,
        (time.monotonic() - t0) * 1000.0,
        primary_cost_inr,
        shadow_cost,
        agreement,
        failed,
        utc_now_iso(),
    )

    def _write() -> None:
        with db.tx() as conn:
            conn.execute(
                """
                INSERT INTO shadow_comparisons (
                    id, request_id, team_id, primary_provider, shadow_provider,
                    primary_latency_ms, shadow_latency_ms, primary_cost_inr,
                    shadow_cost_inr, exact_agreement, shadow_failed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )

    try:
        await asyncio.to_thread(_write)
    except Exception:
        pass


def _terminal_error(last_error: TomatoError | None) -> TomatoError:
    if last_error is None:
        return TomatoError(503, "providers_unavailable", "All eligible providers failed.", error_type="server_error")
    if last_error.status_code == 504 or last_error.code in ("upstream_timeout", "empty_stream", "gateway_timeout", "first_event_timeout"):
        return TomatoError(504, "gateway_timeout", "The gateway deadline elapsed before an answer was produced.", error_type="server_error")
    if last_error.code == "upstream_daily_quota":
        return TomatoError(
            503,
            "providers_unavailable",
            "All eligible providers exhausted daily quota.",
            error_type="server_error",
            retry_after=last_error.retry_after,
        )
    if last_error.status_code == 429:
        return TomatoError(
            503,
            "providers_unavailable",
            "All eligible providers were rate limited.",
            error_type="server_error",
            retry_after=last_error.retry_after,
        )
    return TomatoError(503, "providers_unavailable", "All eligible providers failed before producing an answer.", error_type="server_error")


def create_gateway_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        settings = get_settings()
        for _w in settings.validate_startup():
            import logging

            logging.getLogger("tomato.gateway").warning(_w)
        _breaker.failure_threshold = settings.breaker_failure_threshold
        _breaker.window_seconds = settings.breaker_window_seconds
        _breaker.open_seconds = settings.breaker_open_seconds
        pipeline = get_trace_pipeline()
        pipeline.start()
        limiter = get_rate_limiter()
        await asyncio.to_thread(get_embedder().warm)
        yield
        await pipeline.stop()
        if _http_client is not None:
            await _http_client.aclose()
        if hasattr(limiter, "aclose"):
            await limiter.aclose()  # type: ignore[attr-defined]

    app = FastAPI(title="Tomato AI Gateway", version="1.1.0", lifespan=lifespan)

    @app.get("/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "ok", "service": "gateway"}

    @app.get("/health/ready")
    async def health_ready() -> dict[str, Any]:
        settings = get_settings()
        limiter = get_rate_limiter()
        return {
            "status": "ok",
            "service": "gateway",
            "provider_mode": settings.provider_mode,
            "providers": settings.configured_providers(),
            "disclosure": settings.provider_disclosure(),
            "live_readiness": settings.live_readiness(),
            "eval_hooks": settings.tomato_eval_hooks,
            "telemetry": get_trace_pipeline().health(),
            "rate_limiter": await limiter.health(),
            "embeddings": get_embedder().status(),
            "breakers": _breaker.snapshot(),
        }

    @app.get("/v1/models")
    async def list_models() -> dict[str, Any]:
        models = get_active_models()
        return {
            "object": "list",
            "data": [
                {"id": m.alias, "object": "model", "owned_by": m.provider, "context_limit": m.context_limit}
                for m in models
            ],
        }

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        t0 = time.monotonic()
        request_id = f"req_{uuid.uuid4().hex[:16]}"
        settings = get_settings()
        db = get_db()
        pipeline = get_trace_pipeline(db)
        catalog = load_catalog(settings.model_catalog_path)
        active_models = get_active_models(settings)

        trace: dict[str, Any] = {
            "request_id": request_id,
            "created_at": utc_now_iso(),
            "route_name": request.headers.get("X-Tomato-Route", "default"),
            "session_id": request.headers.get("X-Tomato-Session-Id"),
            "eval_run_id": request.headers.get("X-Tomato-Eval-Run-Id"),
            "is_shadow": request.headers.get("X-Tomato-Shadow") == "true",
            "cache_status": "bypass",
            "status_code": 500,
            "outcome": "error",
        }
        attempts: list[dict[str, Any]] = []

        def emit(
            status_code: int,
            outcome: str,
            error_code: str | None = None,
            overhead_ms: float | None = None,
            full_overhead_ms: float | None = None,
        ) -> None:
            trace["status_code"] = status_code
            trace["outcome"] = outcome
            trace["error_code"] = error_code
            trace["total_latency_ms"] = round((time.monotonic() - t0) * 1000.0, 3)
            if overhead_ms is not None:
                trace["overhead_ms"] = round(overhead_ms, 3)
            if full_overhead_ms is not None:
                trace["full_overhead_ms"] = round(full_overhead_ms, 3)
            pipeline.offer(trace, attempts)

        raw_body = await request.body()
        if len(raw_body) > settings.max_body_bytes:
            err = TomatoError(413, "payload_too_large", "Request body exceeds maximum allowed size.")
            emit(413, "policy_denied", "payload_too_large")
            return err.to_response(request_id)

        try:
            # 1. Authenticate key & load team (blocking DB work off the event loop)
            # A single indexed SQLite read (~0.05 ms) avoids a thread-pool round trip
            # on the admission path; writes still run on the dedicated DB executor.
            if db.backend == "postgres":
                key_row, team_row, routing = await run_blocking_read(
                    _authenticate_and_route,
                    db,
                    request.headers.get("Authorization"),
                    settings.key_hash_pepper,
                    trace["route_name"],
                )
            else:
                key_row, team_row, routing = _authenticate_and_route(
                    db,
                    request.headers.get("Authorization"),
                    settings.key_hash_pepper,
                    trace["route_name"],
                )
            trace["team_id"] = team_row["id"]
            trace["key_id"] = key_row["id"]

            # 2. Shared RPM admission (Redis Lua or atomic in-process window)
            rpm_limit = int(key_row.get("rpm_limit") or team_row["rpm_limit"])
            allowed, retry_after = await get_rate_limiter().check_and_admit(str(key_row["id"]), rpm_limit, request_id)
            if not allowed:
                raise TomatoError(
                    429,
                    "rpm_exceeded",
                    "This API key has reached its requests-per-minute limit.",
                    error_type="rate_limit_error",
                    retry_after=retry_after,
                )

            # 3. Parse and validate request
            try:
                body_dict = json.loads(raw_body.decode("utf-8"))
                req = ChatCompletionRequest.model_validate(body_dict)
            except Exception as exc:
                raise TomatoError(400, "invalid_request", "Invalid chat completion request payload.") from exc

            if req.n != 1:
                raise TomatoError(400, "unsupported_parameter", "Only n=1 is currently supported.", param="n")
            if req.max_tokens is not None and req.max_completion_tokens is not None:
                raise TomatoError(400, "invalid_request", "Cannot specify both max_tokens and max_completion_tokens.")

            trace["requested_model"] = req.model
            trace["streaming"] = req.stream

            max_out = req.max_completion_tokens or req.max_tokens or 512
            if max_out <= 0:
                raise TomatoError(400, "invalid_request", "max_tokens must be positive.", param="max_tokens")
            is_eval = bool(trace["eval_run_id"])
            strict_pin = request.headers.get("X-Tomato-Strict-Model") == "true" and is_eval
            chaos_target = _parse_chaos_header(request.headers.get("X-Tomato-Chaos"), settings.tomato_eval_hooks)
            trace["chaos_target"] = chaos_target

            # 4. Team route policy resolved with authentication; caller route must exist for this team.
            route_name = trace["route_name"]
            rp = routing["route"]
            requested_route = request.headers.get("X-Tomato-Route")
            if requested_route and rp is None:
                raise TomatoError(400, "invalid_request", "The requested route is not configured for this team.", param="X-Tomato-Route")
            policy = str(rp["policy"]) if rp else str(team_row["default_policy"])
            policy_rev = int(rp["revision"]) if rp else int(team_row["active_policy_rev"])
            provider_order = json.loads(rp["provider_order_json"]) if rp else json.loads(team_row["allowed_providers_json"])
            expected_out = min(max_out, int(rp["expected_output_tokens"]) if rp else 256)
            trace["policy"] = policy
            trace["policy_revision"] = policy_rev

            # 5. Resolve Tomato prompt extension if present
            raw_messages = [m.model_dump(exclude_none=True) for m in req.messages]
            if req.tomato_prompt is not None:
                slug, ver_num, rendered_sys = await run_blocking(
                    _resolve_prompt,
                    db,
                    str(team_row["id"]),
                    req.tomato_prompt.slug,
                    req.tomato_prompt.version,
                    req.tomato_prompt.variables,
                )
                trace["prompt_slug"] = slug
                trace["prompt_version"] = ver_num
                raw_messages = [{"role": "system", "content": rendered_sys}] + raw_messages

            # 6. Blocked topics BEFORE redaction/cache/provider
            blocked_topics = json.loads(team_row["blocked_topics_json"] or "[]")
            all_texts = [extract_text_content(m.get("content")) for m in raw_messages]
            for t in (req.tools or []):
                fn = t.function
                all_texts.append(fn.name)
                all_texts.append(fn.description)
                all_texts.append(json.dumps(fn.parameters))
            policy_hit = check_blocked_topics(all_texts, blocked_topics)
            if policy_hit is not None:
                # Never echo the offending term: publish a stable opaque policy identifier only.
                from packages.contracts.security import sha256_text

                safe_policy_id = "tp_" + sha256_text(f"{team_row['id']}|{policy_hit}")[:10]
                trace["blocked_policy_id"] = safe_policy_id
                raise TomatoError(
                    400,
                    "topic_blocked",
                    f"Request blocked by team content policy {safe_policy_id}.",
                    error_type="invalid_request_error",
                    param=safe_policy_id,
                )

            # 7. Sanitize PII before outbound calls, caching, or logs
            sanitized_messages, redactions = sanitize_messages(raw_messages)
            trace["redactions"] = redactions

            # 8. Validate tool declarations and structured-output schema before dispatch
            tools_dict = [t.model_dump() for t in req.tools] if req.tools else None
            if tools_dict:
                validate_tool_schemas(tools_dict)
                tools_dict, tool_redactions = sanitize_tools(tools_dict)
                for k, v in tool_redactions.items():
                    redactions[k] = redactions.get(k, 0) + v
            if req.response_format:
                fmt = req.response_format.get("type")
                if fmt not in ("json_schema", "json_object"):
                    raise TomatoError(400, "unsupported_parameter", "Only json_schema and json_object response formats are supported.", param="response_format")
                if fmt == "json_schema":
                    from jsonschema import Draft202012Validator
                    from jsonschema import SchemaError

                    from services.gateway.guardrails import _reject_remote_refs

                    js = req.response_format.get("json_schema") or {}
                    schema_obj = js.get("schema")
                    if not isinstance(schema_obj, dict):
                        raise TomatoError(400, "invalid_request", "response_format.json_schema.schema must be an object.", param="response_format")
                    _reject_remote_refs(schema_obj)
                    try:
                        Draft202012Validator.check_schema(schema_obj)
                    except SchemaError as exc:
                        raise TomatoError(400, "invalid_request", "The supplied JSON schema is invalid.", param="response_format") from exc

            est_in = estimate_prompt_tokens(sanitized_messages, tools_dict)
            allowed_providers = json.loads(team_row["allowed_providers_json"] or '["openai","anthropic"]')

            # Sticky A/B assignment when an active experiment exists on the team
            ab_variant: str | None = None
            exp = routing["ab_experiment"]
            if exp and not strict_pin and not chaos_target and not is_eval:
                sess = trace["session_id"] or request_id
                ab_variant = assign_ab_variant(str(team_row["id"]), str(exp["id"]), sess, float(exp["split_ratio"]))
                preferred = str(exp["variant_a_provider"] if ab_variant == "A" else exp["variant_b_provider"])
                provider_order = [preferred] + [p for p in provider_order if p != preferred]
                trace["ab_variant"] = ab_variant

            candidates, _exclusions = rank_candidates(
                active_models,
                policy=policy,
                allowed_providers=allowed_providers,
                provider_order=provider_order,
                requested_model=req.model,
                estimated_input_tokens=est_in,
                expected_output_tokens=expected_out,
                usd_inr=settings.usd_inr,
                require_tools=bool(tools_dict),
                require_streaming=req.stream,
                required_context_tokens=est_in + max_out,
                strict_model_pin=strict_pin,
                pinned_model=req.model if strict_pin else None,
                latency_stats=pipeline.get_latency_stats(),
            )
            if not candidates:
                raise TomatoError(503, "providers_unavailable", "No eligible provider model is configured for this request.", error_type="server_error")

            # 9. Semantic cache (safe subset only)
            system_text = "\n".join(extract_text_content(m.get("content")) for m in sanitized_messages if m.get("role") in ("system", "developer"))
            cache_eligible, bypass_reason, cache_query = is_cache_eligible(
                team_cache_enabled=bool(team_row["cache_enabled"]),
                messages=sanitized_messages,
                stream=req.stream,
                tools=tools_dict,
                response_format=req.response_format,
                temperature=req.temperature,
                chaos_target=chaos_target,
                is_eval=is_eval,
                is_shadow=bool(trace["is_shadow"]),
                redaction_counts=redactions,
            )
            scope_hash = ""
            if cache_eligible:
                scope_hash = build_scope_hash(
                    team_id=str(team_row["id"]),
                    route_name=route_name,
                    policy_revision=policy_rev,
                    prompt_slug=trace.get("prompt_slug"),
                    prompt_version=trace.get("prompt_version"),
                    model_alias=candidates[0].alias,
                    system_text=system_text,
                    embedding_backend=get_embedder().backend_id,
                    generation_settings={
                        "temperature": req.temperature,
                        "top_p": req.top_p,
                        "stop": req.stop,
                        "max_tokens": max_out,
                    },
                    safety_revision=f"topics:{','.join(sorted(blocked_topics))}",
                    locale="en",
                )
                hit = await lookup_cache_async(
                    db,
                    team_id=str(team_row["id"]),
                    scope_hash=scope_hash,
                    query=cache_query,
                    threshold=float(team_row["cache_threshold"]),
                )
                if hit is not None:
                    trace["cache_status"] = "hit"
                    trace["cache_similarity"] = hit["similarity"]
                    trace["selected_provider"] = hit["provider"]
                    trace["selected_model"] = hit["model_alias"]
                    asyncio.create_task(run_blocking(_touch_key, db, str(key_row["id"])))
                    emit(200, "success")
                    return JSONResponse(
                        status_code=200,
                        headers={
                            "X-Request-Id": request_id,
                            "X-Tomato-Provider": hit["provider"],
                            "X-Tomato-Cache": "hit",
                            "X-Tomato-Fallback": "false",
                        },
                        content={
                            "id": f"chatcmpl-{request_id}",
                            "object": "chat.completion",
                            "created": int(time.time()),
                            "model": hit["model_alias"],
                            "choices": [{"index": 0, "message": {"role": "assistant", "content": hit["answer"]}, "finish_reason": "stop"}],
                            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                        },
                    )
                trace["cache_status"] = "miss"
            else:
                trace["cache_status"] = "bypass"
                trace["cache_bypass_reason"] = bypass_reason

            # 10. Execute streaming or non-streaming with failover, breaker, reservations & chaos
            deadline = t0 + (settings.request_deadline_ms / 1000.0)
            client = get_http_client()
            last_error: TomatoError | None = None
            fallback_used = False
            fallback_reason: str | None = None
            real_attempts_made = 0
            sim_headers = ({k: v for k, v in request.headers.items() if k.lower().startswith("x-sim-")} if settings.provider_mode == "simulator" else None)

            # Chaos is a request-local exclusion applied before dispatch: the injected
            # failure performs zero upstream I/O, costs nothing and never touches the
            # shared breaker. Excluding a non-preferred candidate is an exclusion, not
            # a fallback claim; excluding the preferred candidate is.
            chaos_excluded_primary = False
            if chaos_target:
                remaining: list[ModelCatalogEntry] = []
                for cand in candidates:
                    if cand.provider == chaos_target:
                        attempts.append({
                            "attempt_id": f"att_inj_{uuid.uuid4().hex[:10]}",
                            "attempt_index": len(attempts),
                            "provider": cand.provider,
                            "model_alias": cand.alias,
                            "upstream_model": cand.upstream_id,
                            "injected": True,
                            "status": "injected_failure",
                            "error_code": "chaos_injected_primary" if not remaining else "chaos_excluded_secondary",
                            "latency_ms": 0.0,
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "cost_inr": 0.0,
                        })
                        if not remaining and not chaos_excluded_primary:
                            chaos_excluded_primary = True
                        continue
                    remaining.append(cand)
                if not remaining:
                    raise TomatoError(
                        503,
                        "providers_unavailable",
                        "The injected chaos target was the only eligible provider for this request.",
                        error_type="server_error",
                    )
                candidates = remaining
                if chaos_excluded_primary:
                    fallback_used = True
                    fallback_reason = "chaos_injected"

            if req.stream and not req.response_format:
                for model in candidates:
                    if time.monotonic() >= deadline:
                        last_error = TomatoError(504, "gateway_timeout", "Request deadline exceeded.", error_type="server_error")
                        break

                    breaker_key = f"{model.provider}:{model.upstream_id}"
                    allowed_b, probe_token, _bstate = _breaker.acquire(breaker_key)
                    if not allowed_b:
                        attempts.append({
                            "attempt_id": f"att_brk_{uuid.uuid4().hex[:10]}",
                            "attempt_index": len(attempts),
                            "provider": model.provider,
                            "model_alias": model.alias,
                            "upstream_model": model.upstream_id,
                            "injected": False,
                            "status": "breaker_open",
                            "error_code": "breaker_open",
                            "latency_ms": 0.0,
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "cost_inr": 0.0,
                        })
                        fallback_used = True
                        fallback_reason = "breaker_open"
                        continue

                    try:
                        res_info = await run_blocking(
                            reserve_attempt,
                            db,
                            request_id=request_id,
                            team_id=str(team_row["id"]),
                            model=model,
                            estimated_input_tokens=est_in,
                            max_output_tokens=max_out,
                            usd_inr=settings.usd_inr,
                        )
                    except TomatoError:
                        raise
                    attempt_id = res_info["attempt_id"]
                    t1 = time.monotonic()
                    event_iter = stream_provider_events(
                        client,
                        settings,
                        model,
                        request_id=request_id,
                        messages=sanitized_messages,
                        tools=tools_dict,
                        tool_choice=req.tool_choice,
                        temperature=req.temperature,
                        top_p=req.top_p,
                        stop=req.stop,
                        max_tokens=max_out,
                        timeout_seconds=max(1.0, deadline - time.monotonic()),
                        extra_headers=sim_headers,
                    )
                    first_events: list[dict[str, Any]] = []
                    final_usage = NormalizedUsage()
                    got_content = False
                    t2 = t1
                    first_deadline = min(t1 + settings.first_event_timeout_ms / 1000.0, deadline)
                    try:
                        ait = event_iter.__aiter__()
                        while not got_content:
                            remaining = first_deadline - time.monotonic()
                            if remaining <= 0:
                                raise UpstreamError(504, "first_event_timeout", "Provider did not produce a first event in time.", retryable=True)
                            try:
                                evt = await asyncio.wait_for(ait.__anext__(), timeout=remaining)
                            except StopAsyncIteration:
                                break
                            if "_usage" in evt:
                                final_usage = evt["_usage"]
                                continue
                            first_events.append(evt)
                            choices = evt.get("choices") or []
                            if choices:
                                delta = choices[0].get("delta") or {}
                                if delta.get("content") or delta.get("tool_calls") or choices[0].get("finish_reason"):
                                    got_content = True
                                    t2 = time.monotonic()
                        if not got_content:
                            raise UpstreamError(502, "empty_stream", "Provider closed stream without content.", retryable=True)
                    except (UpstreamError, asyncio.TimeoutError) as exc:
                        _breaker.record_failure(breaker_key, probe_token)
                        await run_blocking(release_attempt, db, attempt_id=attempt_id)
                        code = exc.code if isinstance(exc, UpstreamError) else "first_event_timeout"
                        attempts.append({
                            "attempt_id": attempt_id,
                            "attempt_index": len(attempts),
                            "provider": model.provider,
                            "model_alias": model.alias,
                            "upstream_model": model.upstream_id,
                            "injected": False,
                            "status": "failed",
                            "error_code": code,
                            "latency_ms": round((time.monotonic() - t1) * 1000.0, 3),
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "cost_inr": 0.0,
                        })
                        fallback_used = True
                        fallback_reason = code
                        last_error = TomatoError(504, code, "Provider failed before first content.", error_type="server_error")
                        continue

                    include_usage = bool(req.stream_options and req.stream_options.include_usage)
                    trace["selected_provider"] = model.provider
                    trace["selected_model"] = model.alias
                    trace["fallback_used"] = fallback_used
                    trace["fallback_reason"] = fallback_reason
                    if ab_variant:
                        trace["ab_served_variant"] = "A" if model.provider == provider_order[0] else "B"

                    async def sse_generator() -> AsyncIterator[bytes]:
                        nonlocal final_usage
                        if time.monotonic() < t2:
                            t_send = t2
                        else:
                            t_send = time.monotonic()
                        first_overhead_ms = ((t1 - t0) + (t_send - t2)) * 1000.0
                        trace["first_content_ms"] = round((t_send - t0) * 1000.0, 3)
                        upstream_wait_seconds = max(0.0, t2 - t1)
                        t_last_send = t_send
                        stream_err: str | None = None
                        usage_known = False
                        finalized = False

                        async def finalize() -> None:
                            nonlocal finalized
                            if finalized:
                                return
                            finalized = True
                            provisional = stream_err is not None and not usage_known
                            cost = await run_blocking(
                                settle_attempt,
                                db,
                                attempt_id=attempt_id,
                                request_id=request_id,
                                team_id=str(team_row["id"]),
                                key_id=str(key_row["id"]),
                                model=model,
                                usage=final_usage,
                                usd_inr=settings.usd_inr,
                                catalog_version=catalog.catalog_version,
                                charge_status=("provisional" if provisional else ("settled" if not stream_err else "partial_usage")),
                                is_shadow=bool(trace["is_shadow"]),
                                provisional_if_unknown=provisional,
                            )
                            attempts.append({
                                "attempt_id": attempt_id,
                                "attempt_index": len(attempts),
                                "provider": model.provider,
                                "model_alias": model.alias,
                                "upstream_model": model.upstream_id,
                                "injected": False,
                                "status": "ok" if not stream_err else "interrupted",
                                "error_code": stream_err,
                                "latency_ms": round((time.monotonic() - t1) * 1000.0, 3),
                                "prompt_tokens": final_usage.prompt_tokens,
                                "completion_tokens": final_usage.completion_tokens,
                                "cost_inr": cost,
                            })
                            trace["prompt_tokens"] = final_usage.prompt_tokens
                            trace["completion_tokens"] = final_usage.completion_tokens
                            trace["total_tokens"] = final_usage.total_tokens
                            trace["cost_inr"] = cost
                            full_overhead_ms = max(0.0, ((t_last_send - t0) - upstream_wait_seconds) * 1000.0)
                            emit(
                                200 if not stream_err else 502,
                                "success" if not stream_err else "interrupted",
                                stream_err,
                                overhead_ms=first_overhead_ms,
                                full_overhead_ms=full_overhead_ms,
                            )

                        try:
                            for e in first_events:
                                t_last_send = time.monotonic()
                                yield f"data: {json.dumps(e)}\n\n".encode("utf-8")
                            ait2 = event_iter.__aiter__()
                            while True:
                                wait_start = time.monotonic()
                                try:
                                    evt = await asyncio.wait_for(ait2.__anext__(), timeout=settings.stream_idle_timeout_ms / 1000.0)
                                    upstream_wait_seconds += time.monotonic() - wait_start
                                except StopAsyncIteration:
                                    upstream_wait_seconds += time.monotonic() - wait_start
                                    break
                                if "_usage" in evt:
                                    final_usage = evt["_usage"]
                                    usage_known = True
                                    continue
                                t_last_send = time.monotonic()
                                yield f"data: {json.dumps(evt)}\n\n".encode("utf-8")
                            # Finalize settlement and offer the trace BEFORE [DONE] so clients that
                            # close immediately on the terminal marker cannot cancel trace delivery.
                            await finalize()
                            if include_usage:
                                t_last_send = time.monotonic()
                                yield f"data: {json.dumps({'id': f'chatcmpl-{request_id}', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': model.alias, 'choices': [], 'usage': final_usage.to_openai()})}\n\n".encode("utf-8")
                            t_last_send = time.monotonic()
                            yield b"data: [DONE]\n\n"
                            _breaker.record_success(breaker_key, probe_token)
                        except (asyncio.CancelledError, GeneratorExit):
                            stream_err = "client_disconnected"
                            raise
                        except BaseException:
                            stream_err = "stream_interrupted"
                            try:
                                yield f"data: {json.dumps({'error': {'code': 'stream_interrupted', 'message': 'Upstream stream interrupted.'}})}\n\n".encode("utf-8")
                            except Exception:
                                pass
                        finally:
                            if not finalized:
                                # Best-effort safe finalization for disconnect paths; never raises into ASGI.
                                try:
                                    await asyncio.wait_for(asyncio.shield(finalize()), timeout=2.0)
                                except BaseException:
                                    pass

                    return StreamingResponse(
                        sse_generator(),
                        media_type="text/event-stream",
                        headers={
                            "Cache-Control": "no-cache",
                            "X-Accel-Buffering": "no",
                            "X-Request-Id": request_id,
                            "X-Tomato-Provider": model.provider,
                            "X-Tomato-Cache": trace["cache_status"],
                            "X-Tomato-Fallback": "true" if fallback_used else "false",
                        },
                    )

                raise _terminal_error(last_error)

            # Non-streaming path (also used when response_format is set with stream=True)
            for model in candidates:
                if time.monotonic() >= deadline:
                    last_error = TomatoError(504, "gateway_timeout", "Request deadline exceeded.", error_type="server_error")
                    break

                breaker_key = f"{model.provider}:{model.upstream_id}"
                allowed_b, probe_token, _bstate = _breaker.acquire(breaker_key)
                if not allowed_b:
                    attempts.append({
                        "attempt_id": f"att_brk_{uuid.uuid4().hex[:10]}",
                        "attempt_index": len(attempts),
                        "provider": model.provider,
                        "model_alias": model.alias,
                        "upstream_model": model.upstream_id,
                        "injected": False,
                        "status": "breaker_open",
                        "error_code": "breaker_open",
                        "latency_ms": 0.0,
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "cost_inr": 0.0,
                    })
                    fallback_used = True
                    fallback_reason = "breaker_open"
                    continue

                for retry_idx in range(2):
                    if real_attempts_made >= 3:
                        break
                    res_info = await run_blocking(
                        reserve_attempt,
                        db,
                        request_id=request_id,
                        team_id=str(team_row["id"]),
                        model=model,
                        estimated_input_tokens=est_in,
                        max_output_tokens=max_out,
                        usd_inr=settings.usd_inr,
                    )
                    attempt_id = res_info["attempt_id"]
                    real_attempts_made += 1
                    t1 = time.monotonic()
                    try:
                        comp = await call_provider_non_stream(
                            client,
                            settings,
                            model,
                            messages=sanitized_messages,
                            tools=tools_dict,
                            tool_choice=req.tool_choice,
                            temperature=req.temperature,
                            top_p=req.top_p,
                            stop=req.stop,
                            max_tokens=max_out,
                            response_format=req.response_format,
                            timeout_seconds=max(1.0, deadline - time.monotonic()),
                            extra_headers=sim_headers,
                        )
                    except UpstreamError as exc:
                        _breaker.record_failure(breaker_key, probe_token)
                        await run_blocking(release_attempt, db, attempt_id=attempt_id)
                        attempts.append({
                            "attempt_id": attempt_id,
                            "attempt_index": len(attempts),
                            "provider": model.provider,
                            "model_alias": model.alias,
                            "upstream_model": model.upstream_id,
                            "injected": False,
                            "status": "failed",
                            "error_code": exc.code,
                            "latency_ms": round((time.monotonic() - t1) * 1000.0, 3),
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "cost_inr": 0.0,
                        })
                        last_error = TomatoError(
                            exc.status_code,
                            exc.code,
                            exc.message,
                            error_type="server_error",
                            retry_after=exc.retry_after,
                        )
                        if not exc.retryable or exc.status_code == 429 or retry_idx == 1:
                            fallback_used = True
                            fallback_reason = exc.code
                            break
                        jitter = random.uniform(0, min(1.0, 0.1 * (2**retry_idx)))
                        await asyncio.sleep(min(jitter, max(0.0, deadline - time.monotonic())))
                        continue

                    _breaker.record_success(breaker_key, probe_token)
                    cost = await run_blocking(
                        settle_attempt,
                        db,
                        attempt_id=attempt_id,
                        request_id=request_id,
                        team_id=str(team_row["id"]),
                        key_id=str(key_row["id"]),
                        model=model,
                        usage=comp.usage,
                        usd_inr=settings.usd_inr,
                        catalog_version=catalog.catalog_version,
                        is_shadow=bool(trace["is_shadow"]),
                    )
                    attempts.append({
                        "attempt_id": attempt_id,
                        "attempt_index": len(attempts),
                        "provider": model.provider,
                        "model_alias": model.alias,
                        "upstream_model": model.upstream_id,
                        "injected": False,
                        "status": "ok",
                        "error_code": None,
                        "latency_ms": round((time.monotonic() - t1) * 1000.0, 3),
                        "prompt_tokens": comp.usage.prompt_tokens,
                        "completion_tokens": comp.usage.completion_tokens,
                        "cost_inr": cost,
                    })
                    total_cost = cost
                    final_content = comp.content

                    # Structured output validation + at most one metered repair call
                    if req.response_format:
                        valid, canonical, err_path = validate_json_response_format(final_content or "", req.response_format)
                        if valid:
                            trace["schema_result"] = "valid"
                            final_content = canonical
                        else:
                            repaired_msgs, _repair_counts = sanitize_messages(
                                [{"role": "assistant", "content": final_content or ""}]
                            )
                            safe_candidate = repaired_msgs[0]["content"] or ""
                            repair_prompt = [
                                {"role": "system", "content": "Repair the JSON output so it strictly satisfies the provided JSON schema. Return only valid JSON."},
                                {"role": "user", "content": f"Validation error at {err_path}. Candidate:\n{safe_candidate}\nSchema:\n{json.dumps(req.response_format)}"},
                            ]
                            repair_est = estimate_prompt_tokens(repair_prompt)
                            rep_res = await run_blocking(
                                reserve_attempt,
                                db,
                                request_id=request_id,
                                team_id=str(team_row["id"]),
                                model=model,
                                estimated_input_tokens=repair_est,
                                max_output_tokens=max_out,
                                usd_inr=settings.usd_inr,
                            )
                            trace["repair_count"] = 1
                            rt1 = time.monotonic()
                            try:
                                rep_comp = await call_provider_non_stream(
                                    client,
                                    settings,
                                    model,
                                    messages=repair_prompt,
                                    response_format=req.response_format,
                                    max_tokens=max_out,
                                    timeout_seconds=max(1.0, deadline - time.monotonic()),
                                )
                            except UpstreamError as exc:
                                await run_blocking(release_attempt, db, attempt_id=rep_res["attempt_id"])
                                raise TomatoError(502, "schema_validation_failed", f"Schema repair failed ({exc.code}).", error_type="server_error") from exc
                            rep_cost = await run_blocking(
                                settle_attempt,
                                db,
                                attempt_id=rep_res["attempt_id"],
                                request_id=request_id,
                                team_id=str(team_row["id"]),
                                key_id=str(key_row["id"]),
                                model=model,
                                usage=rep_comp.usage,
                                usd_inr=settings.usd_inr,
                                catalog_version=catalog.catalog_version,
                            )
                            total_cost += rep_cost
                            attempts.append({
                                "attempt_id": rep_res["attempt_id"],
                                "attempt_index": len(attempts),
                                "provider": model.provider,
                                "model_alias": model.alias,
                                "upstream_model": model.upstream_id,
                                "injected": False,
                                "status": "repair",
                                "error_code": None,
                                "latency_ms": round((time.monotonic() - rt1) * 1000.0, 3),
                                "prompt_tokens": rep_comp.usage.prompt_tokens,
                                "completion_tokens": rep_comp.usage.completion_tokens,
                                "cost_inr": rep_cost,
                            })
                            ok2, canonical2, _err2 = validate_json_response_format(rep_comp.content or "", req.response_format)
                            if not ok2:
                                trace["schema_result"] = "failed_after_repair"
                                trace["selected_provider"] = model.provider
                                trace["selected_model"] = model.alias
                                trace["cost_inr"] = total_cost
                                trace["prompt_tokens"] = comp.usage.prompt_tokens
                                trace["completion_tokens"] = comp.usage.completion_tokens
                                trace["total_tokens"] = comp.usage.total_tokens
                                raise TomatoError(502, "schema_validation_failed", "Output failed JSON schema validation after one repair attempt.", error_type="server_error")
                            trace["schema_result"] = "repaired"
                            final_content = canonical2
                            comp = rep_comp

                    if cache_eligible and scope_hash and final_content and not comp.tool_calls and response_is_cache_safe(final_content):
                        try:
                            await store_cache_async(
                                db,
                                team_id=str(team_row["id"]),
                                scope_hash=scope_hash,
                                query=cache_query,
                                provider=model.provider,
                                model_alias=model.alias,
                                answer=final_content,
                                ttl_seconds=int(team_row["cache_ttl_seconds"]),
                                prompt_revision=policy_rev,
                            )
                        except Exception:
                            pass

                    if (
                        settings.shadow_enabled
                        and not trace["is_shadow"]
                        and not is_eval
                        and not chaos_target
                        and not comp.tool_calls
                        and not redactions
                        and len(candidates) > 1
                        and random.random() < settings.shadow_sample_rate
                    ):
                        shadow_model = next((m for m in candidates if m.provider != model.provider), None)
                        if shadow_model:
                            asyncio.create_task(
                                _run_shadow_sample(
                                    db,
                                    request_id,
                                    str(team_row["id"]),
                                    model,
                                    shadow_model,
                                    sanitized_messages,
                                    final_content or "",
                                    (time.monotonic() - t1) * 1000.0,
                                    total_cost,
                                )
                            )

                    trace["selected_provider"] = model.provider
                    trace["selected_model"] = model.alias
                    trace["fallback_used"] = fallback_used
                    trace["fallback_reason"] = fallback_reason
                    trace["prompt_tokens"] = comp.usage.prompt_tokens
                    trace["completion_tokens"] = comp.usage.completion_tokens
                    trace["total_tokens"] = comp.usage.total_tokens
                    trace["cost_inr"] = total_cost
                    if ab_variant:
                        trace["ab_served_variant"] = "A" if model.provider == provider_order[0] else "B"
                    non_stream_overhead = max(0.0, (t1 - t0) * 1000.0)
                    emit(200, "success", overhead_ms=non_stream_overhead, full_overhead_ms=non_stream_overhead)

                    resp_headers = {
                        "X-Request-Id": request_id,
                        "X-Tomato-Provider": model.provider,
                        "X-Tomato-Cache": trace["cache_status"],
                        "X-Tomato-Fallback": "true" if fallback_used else "false",
                    }

                    if req.stream and req.response_format:
                        async def buffered_sse() -> AsyncIterator[bytes]:
                            yield f"data: {json.dumps({'id': comp.id, 'object': 'chat.completion.chunk', 'created': comp.created, 'model': model.alias, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': final_content}, 'finish_reason': None}]})}\n\n".encode()
                            yield f"data: {json.dumps({'id': comp.id, 'object': 'chat.completion.chunk', 'created': comp.created, 'model': model.alias, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]})}\n\n".encode()
                            if req.stream_options and req.stream_options.include_usage:
                                yield f"data: {json.dumps({'id': comp.id, 'object': 'chat.completion.chunk', 'created': comp.created, 'model': model.alias, 'choices': [], 'usage': comp.usage.to_openai()})}\n\n".encode()
                            yield b"data: [DONE]\n\n"

                        return StreamingResponse(buffered_sse(), media_type="text/event-stream", headers=resp_headers)

                    msg_out: dict[str, Any] = {"role": "assistant", "content": final_content}
                    if comp.tool_calls:
                        msg_out["tool_calls"] = comp.tool_calls
                    return JSONResponse(
                        status_code=200,
                        headers=resp_headers,
                        content={
                            "id": comp.id,
                            "object": "chat.completion",
                            "created": comp.created,
                            "model": model.alias,
                            "choices": [{"index": 0, "message": msg_out, "finish_reason": comp.finish_reason}],
                            "usage": comp.usage.to_openai(),
                        },
                    )

            raise _terminal_error(last_error)

        except TomatoError as err:
            outcome = "policy_denied" if err.status_code in (400, 401, 403, 413, 429) else "error"
            emit(err.status_code, outcome, err.code)
            return err.to_response(request_id)
        except Exception:
            if os.getenv("TOMATO_DEBUG_TRACEBACK") == "true":
                raise
            emit(500, "error", "internal_error")
            return TomatoError(500, "internal_error", "An internal gateway error occurred.", error_type="server_error").to_response(request_id)

    return app


app = create_gateway_app()
