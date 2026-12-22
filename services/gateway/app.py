"""Tomato AI Platform Gateway FastAPI app (/v1/chat/completions, /v1/models, health)."""
from __future__ import annotations

import asyncio
import json
import random
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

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
    lookup_cache,
    store_cache,
)
from services.gateway.guardrails import (
    check_blocked_topics,
    render_prompt_template,
    sanitize_messages,
    validate_json_response_format,
)
from services.gateway.limits import SlidingWindowRateLimiter
from services.gateway.providers import (
    UpstreamError,
    call_provider_non_stream,
    stream_provider_events,
)
from services.gateway.routing import assign_ab_variant, rank_candidates
from services.gateway.telemetry import AsyncTracePipeline

_rate_limiter = SlidingWindowRateLimiter(window_seconds=60.0)
_breaker = CircuitBreaker()
_http_client: httpx.AsyncClient | None = None
_trace_pipeline: AsyncTracePipeline | None = None


def get_rate_limiter() -> SlidingWindowRateLimiter:
    return _rate_limiter


def get_breaker() -> CircuitBreaker:
    return _breaker


def get_trace_pipeline(db: TomatoDB | None = None) -> AsyncTracePipeline:
    global _trace_pipeline
    if _trace_pipeline is None:
        settings = get_settings()
        _trace_pipeline = AsyncTracePipeline(db or get_db(), maxsize=settings.trace_buffer_size, batch_size=settings.trace_batch_size)
    return _trace_pipeline


def get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        limits = httpx.Limits(max_connections=200, max_keepalive_connections=100)
        _http_client = httpx.AsyncClient(limits=limits)
    return _http_client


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
    """G3: Best-effort background shadow call. Never affects the primary response."""
    settings = get_settings()
    t0 = time.monotonic()
    failed = False
    shadow_cost = 0.0
    agreement = False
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

        catalog = load_catalog(settings.model_catalog_path)
        shadow_cost = compute_cost_inr(comp.usage, shadow_model.pricing_per_million.model_dump(), settings.usd_inr, shadow_model.currency)
        agreement = (comp.content or "").strip().lower() == primary_content.strip().lower()
        with db.tx() as conn:
            conn.execute(
                """
                INSERT INTO shadow_comparisons (
                    id, request_id, team_id, primary_provider, shadow_provider,
                    primary_latency_ms, shadow_latency_ms, primary_cost_inr,
                    shadow_cost_inr, exact_agreement, shadow_failed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"shd_{uuid.uuid4().hex[:12]}",
                    primary_req_id,
                    team_id,
                    primary_model.provider,
                    shadow_model.provider,
                    primary_latency_ms,
                    (time.monotonic() - t0) * 1000.0,
                    primary_cost_inr,
                    shadow_cost,
                    1 if agreement else 0,
                    0,
                    utc_now_iso(),
                ),
            )
    except Exception:
        failed = True
        with db.tx() as conn:
            conn.execute(
                """
                INSERT INTO shadow_comparisons (
                    id, request_id, team_id, primary_provider, shadow_provider,
                    primary_latency_ms, shadow_latency_ms, primary_cost_inr,
                    shadow_cost_inr, exact_agreement, shadow_failed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"shd_{uuid.uuid4().hex[:12]}",
                    primary_req_id,
                    team_id,
                    primary_model.provider,
                    shadow_model.provider,
                    primary_latency_ms,
                    (time.monotonic() - t0) * 1000.0,
                    primary_cost_inr,
                    0.0,
                    0,
                    1,
                    utc_now_iso(),
                ),
            )


def create_gateway_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        settings = get_settings()
        _breaker.failure_threshold = settings.breaker_failure_threshold
        _breaker.window_seconds = settings.breaker_window_seconds
        _breaker.open_seconds = settings.breaker_open_seconds
        pipeline = get_trace_pipeline()
        pipeline.start()
        yield
        await pipeline.stop()
        if _http_client is not None:
            await _http_client.aclose()

    app = FastAPI(title="Tomato AI Gateway", version="1.0.0", lifespan=lifespan)

    @app.get("/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "ok", "service": "gateway"}

    @app.get("/health/ready")
    async def health_ready() -> dict[str, Any]:
        settings = get_settings()
        return {
            "status": "ok",
            "service": "gateway",
            "provider_mode": settings.provider_mode,
            "providers": settings.configured_providers(),
            "eval_hooks": settings.tomato_eval_hooks,
            "telemetry": get_trace_pipeline().health(),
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

        def emit(status_code: int, outcome: str, error_code: str | None = None, overhead_ms: float | None = None) -> None:
            trace["status_code"] = status_code
            trace["outcome"] = outcome
            trace["error_code"] = error_code
            trace["total_latency_ms"] = round((time.monotonic() - t0) * 1000.0, 3)
            if overhead_ms is not None:
                trace["overhead_ms"] = round(overhead_ms, 3)
            pipeline.offer(trace, attempts)

        # Bounded body size check
        raw_body = await request.body()
        if len(raw_body) > settings.max_body_bytes:
            err = TomatoError(413, "payload_too_large", "Request body exceeds maximum allowed size.")
            emit(413, "policy_denied", "payload_too_large")
            return err.to_response(request_id)

        try:
            # 1. Authenticate key & load team
            key_row, team_row = _authenticate_key(db, request.headers.get("Authorization"), settings.key_hash_pepper)
            trace["team_id"] = team_row["id"]
            trace["key_id"] = key_row["id"]

            # 2. Check RPM limit (shared atomic)
            rpm_limit = int(key_row.get("rpm_limit") or team_row["rpm_limit"])
            allowed, retry_after = _rate_limiter.check_and_admit(str(key_row["id"]), rpm_limit)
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
            is_eval = bool(trace["eval_run_id"])
            strict_pin = request.headers.get("X-Tomato-Strict-Model") == "true" and is_eval
            chaos_target = _parse_chaos_header(request.headers.get("X-Tomato-Chaos"), settings.tomato_eval_hooks)
            trace["chaos_target"] = chaos_target

            # 4. Resolve team route policy
            route_name = trace["route_name"]
            with db.read() as conn:
                rp = conn.execute(
                    """
                    SELECT * FROM route_policies
                    WHERE team_id = ? AND route_name = ? AND is_active = 1
                    ORDER BY revision DESC LIMIT 1
                    """,
                    (team_row["id"], route_name),
                ).fetchone()
            policy = str(rp["policy"]) if rp else str(team_row["default_policy"])
            policy_rev = int(rp["revision"]) if rp else int(team_row["active_policy_rev"])
            provider_order = json.loads(rp["provider_order_json"]) if rp else json.loads(team_row["allowed_providers_json"])
            expected_out = min(max_out, int(rp["expected_output_tokens"]) if rp else 256)
            trace["policy"] = policy
            trace["policy_revision"] = policy_rev

            # 5. Resolve Tomato prompt extension if present
            raw_messages = [m.model_dump(exclude_none=True) for m in req.messages]
            if req.tomato_prompt is not None:
                slug, ver_num, rendered_sys = _resolve_prompt(
                    db,
                    str(team_row["id"]),
                    req.tomato_prompt.slug,
                    req.tomato_prompt.version,
                    req.tomato_prompt.variables,
                )
                trace["prompt_slug"] = slug
                trace["prompt_version"] = ver_num
                raw_messages = [{"role": "system", "content": rendered_sys}] + raw_messages

            # 6. Check blocked topics BEFORE redaction/cache/provider
            blocked_topics = json.loads(team_row["blocked_topics_json"] or "[]")
            all_texts = [extract_text_content(m.get("content")) for m in raw_messages]
            policy_hit = check_blocked_topics(all_texts, blocked_topics)
            if policy_hit is not None:
                trace["blocked_policy_id"] = policy_hit
                raise TomatoError(
                    400,
                    "topic_blocked",
                    f"Request blocked by team content policy ({policy_hit}).",
                    error_type="invalid_request_error",
                )

            # 7. Sanitize PII before outbound calls, caching, or logs
            sanitized_messages, redactions = sanitize_messages(raw_messages)
            trace["redactions"] = redactions

            # 8. Rank eligible candidates
            tools_dict = [t.model_dump() for t in req.tools] if req.tools else None
            est_in = estimate_prompt_tokens(sanitized_messages, tools_dict)
            allowed_providers = json.loads(team_row["allowed_providers_json"] or '["openai","anthropic"]')

            # Sticky A/B assignment if active experiment exists on team
            ab_variant: str | None = None
            with db.read() as conn:
                exp = conn.execute(
                    "SELECT * FROM ab_experiments WHERE team_id = ? AND active = 1 LIMIT 1",
                    (team_row["id"],),
                ).fetchone()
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
                strict_model_pin=strict_pin,
                latency_stats=pipeline.get_latency_stats(),
            )
            if not candidates:
                raise TomatoError(503, "providers_unavailable", "No eligible provider model is configured for this request.", error_type="server_error")

            # 9. Semantic cache check (safe subset only)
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
                    embedding_backend=settings.embedding_backend,
                )
                hit = lookup_cache(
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

            if req.stream and not req.response_format:
                # Try candidates until first usable event arrives, then commit SSE headers
                for cand_idx, model in enumerate(candidates):
                    if time.monotonic() >= deadline:
                        last_error = TomatoError(504, "gateway_timeout", "Request deadline exceeded.", error_type="server_error")
                        break

                    if chaos_target and model.provider == chaos_target:
                        attempts.append({
                            "attempt_id": f"att_inj_{uuid.uuid4().hex[:10]}",
                            "attempt_index": len(attempts),
                            "provider": model.provider,
                            "model_alias": model.alias,
                            "upstream_model": model.upstream_id,
                            "injected": True,
                            "status": "injected_failure",
                            "error_code": "chaos_injected",
                            "latency_ms": 0.0,
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "cost_inr": 0.0,
                        })
                        fallback_used = True
                        fallback_reason = "chaos_injected"
                        continue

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

                    # Reserve before upstream dispatch (never hold DB lock during I/O)
                    res_info = reserve_attempt(
                        db,
                        request_id=request_id,
                        team_id=str(team_row["id"]),
                        model=model,
                        estimated_input_tokens=est_in,
                        max_output_tokens=max_out,
                        usd_inr=settings.usd_inr,
                    )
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
                        extra_headers={k: v for k, v in request.headers.items() if k.lower().startswith("x-sim-")},
                    )
                    first_events: list[dict[str, Any]] = []
                    final_usage = NormalizedUsage()
                    got_content = False
                    t2 = t1
                    try:
                        async for evt in event_iter:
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
                                    break
                        if not got_content:
                            raise UpstreamError(502, "empty_stream", "Provider closed stream without content.", retryable=True)
                    except UpstreamError as exc:
                        _breaker.record_failure(breaker_key, probe_token)
                        release_attempt(db, attempt_id=attempt_id)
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
                        fallback_used = True
                        fallback_reason = exc.code
                        last_error = TomatoError(exc.status_code, exc.code, exc.message, error_type="server_error")
                        continue

                    # Commit streaming response headers
                    include_usage = bool(req.stream_options and req.stream_options.include_usage)
                    trace["selected_provider"] = model.provider
                    trace["selected_model"] = model.alias
                    trace["fallback_used"] = fallback_used
                    trace["fallback_reason"] = fallback_reason
                    if ab_variant:
                        trace["ab_served_variant"] = "A" if cand_idx == 0 else "B"

                    async def sse_generator() -> AsyncIterator[bytes]:
                        nonlocal final_usage
                        t3 = time.monotonic()
                        first_overhead_ms = ((t1 - t0) + (t3 - t2)) * 1000.0
                        trace["first_content_ms"] = round((t3 - t0) * 1000.0, 3)
                        stream_err: str | None = None
                        try:
                            for e in first_events:
                                yield f"data: {json.dumps(e)}\n\n".encode("utf-8")
                            async for evt in event_iter:
                                if "_usage" in evt:
                                    final_usage = evt["_usage"]
                                    continue
                                yield f"data: {json.dumps(evt)}\n\n".encode("utf-8")
                            if include_usage:
                                yield f"data: {json.dumps({'id': f'chatcmpl-{request_id}', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': model.alias, 'choices': [], 'usage': final_usage.to_openai()})}\n\n".encode("utf-8")
                            yield b"data: [DONE]\n\n"
                            _breaker.record_success(breaker_key, probe_token)
                        except Exception:
                            stream_err = "stream_interrupted"
                            yield f"data: {json.dumps({'error': {'code': 'stream_interrupted', 'message': 'Upstream stream interrupted.'}})}\n\n".encode("utf-8")
                        finally:
                            cost = settle_attempt(
                                db,
                                attempt_id=attempt_id,
                                request_id=request_id,
                                team_id=str(team_row["id"]),
                                key_id=str(key_row["id"]),
                                model=model,
                                usage=final_usage,
                                usd_inr=settings.usd_inr,
                                catalog_version=catalog.catalog_version,
                                charge_status="settled" if not stream_err else "unknown_usage",
                                is_shadow=bool(trace["is_shadow"]),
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
                            emit(200 if not stream_err else 502, "success" if not stream_err else "interrupted", stream_err, overhead_ms=first_overhead_ms)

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

                raise last_error or TomatoError(503, "providers_unavailable", "All eligible providers failed.", error_type="server_error")

            # Non-streaming path (also used when response_format is set with stream=True)
            for cand_idx, model in enumerate(candidates):
                if time.monotonic() >= deadline:
                    last_error = TomatoError(504, "gateway_timeout", "Request deadline exceeded.", error_type="server_error")
                    break

                if chaos_target and model.provider == chaos_target:
                    attempts.append({
                        "attempt_id": f"att_inj_{uuid.uuid4().hex[:10]}",
                        "attempt_index": len(attempts),
                        "provider": model.provider,
                        "model_alias": model.alias,
                        "upstream_model": model.upstream_id,
                        "injected": True,
                        "status": "injected_failure",
                        "error_code": "chaos_injected",
                        "latency_ms": 0.0,
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "cost_inr": 0.0,
                    })
                    fallback_used = True
                    fallback_reason = "chaos_injected"
                    continue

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

                # Up to 1 same-provider retry on transient 5xx/timeout, max 3 real attempts total
                for retry_idx in range(2):
                    if real_attempts_made >= 3:
                        break
                    res_info = reserve_attempt(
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
                            extra_headers={k: v for k, v in request.headers.items() if k.lower().startswith("x-sim-")},
                        )
                    except UpstreamError as exc:
                        _breaker.record_failure(breaker_key, probe_token)
                        release_attempt(db, attempt_id=attempt_id)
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
                        last_error = TomatoError(exc.status_code, exc.code, exc.message, error_type="server_error")
                        # Do not immediately retry 429; fail over to another provider
                        if not exc.retryable or exc.status_code == 429 or retry_idx == 1:
                            fallback_used = True
                            fallback_reason = exc.code
                            break
                        jitter = random.uniform(0, min(1.0, 0.1 * (2**retry_idx)))
                        await asyncio.sleep(min(jitter, max(0.0, deadline - time.monotonic())))
                        continue

                    _breaker.record_success(breaker_key, probe_token)
                    cost = settle_attempt(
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
                            # Make exactly ONE repair call (no tools, no cache, no nested repair)
                            repair_prompt = [
                                {"role": "system", "content": "Repair the JSON output so it strictly satisfies the provided JSON schema. Return only valid JSON."},
                                {"role": "user", "content": f"Validation error at {err_path}. Candidate:\n{final_content}\nSchema:\n{json.dumps(req.response_format)}"},
                            ]
                            repair_est = estimate_prompt_tokens(repair_prompt)
                            rep_res = reserve_attempt(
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
                                release_attempt(db, attempt_id=rep_res["attempt_id"])
                                raise TomatoError(502, "schema_validation_failed", f"Schema repair failed ({exc.code}).", error_type="server_error") from exc
                            rep_cost = settle_attempt(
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
                                raise TomatoError(502, "schema_validation_failed", "Output failed JSON schema validation after one repair attempt.", error_type="server_error")
                            trace["schema_result"] = "repaired"
                            final_content = canonical2
                            comp = rep_comp

                    # Store eligible safe answer in semantic cache
                    if cache_eligible and scope_hash and final_content and not comp.tool_calls:
                        store_cache(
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

                    # Schedule G3 shadow call outside response path if enabled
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
                        trace["ab_served_variant"] = "A" if cand_idx == 0 else "B"
                    emit(200, "success")

                    resp_headers = {
                        "X-Request-Id": request_id,
                        "X-Tomato-Provider": model.provider,
                        "X-Tomato-Cache": trace["cache_status"],
                        "X-Tomato-Fallback": "true" if fallback_used else "false",
                    }
                    # If caller asked for stream=True + response_format, emit validated SSE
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

            raise last_error or TomatoError(503, "providers_unavailable", "All eligible providers failed.", error_type="server_error")

        except TomatoError as err:
            outcome = "policy_denied" if err.status_code in (400, 401, 403, 413, 429) else "error"
            emit(err.status_code, outcome, err.code)
            return err.to_response(request_id)
        except Exception:
            emit(500, "error", "internal_error")
            return TomatoError(500, "internal_error", "An internal gateway error occurred.", error_type="server_error").to_response(request_id)

    return app


app = create_gateway_app()
