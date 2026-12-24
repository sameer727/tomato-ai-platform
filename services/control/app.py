"""Control Plane API: Evaluator hooks, team/key lifecycle, prompt registry, 2x2 evals, metrics, and traces."""
from __future__ import annotations

import asyncio
import hmac
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from packages.contracts.config import get_active_models, get_settings
from packages.contracts.models import EvalTeamRequest, TomatoError
from packages.contracts.security import (
    create_session_token,
    current_period,
    generate_api_key,
    hash_api_key,
    sha256_text,
    utc_now_iso,
    verify_session_token,
)
from packages.storage.db import get_db
from services.eval_worker.worker import compute_eval_summary, run_eval_job
from services.gateway.app import get_breaker, get_trace_pipeline


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(s[int(k)], 2)
    return round(s[f] * (c - k) + s[c] * (k - f), 2)


def _require_admin(
    authorization: str | None = Header(default=None),
    x_admin_session: str | None = Header(default=None),
) -> dict[str, str]:
    settings = get_settings()
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:].strip()
    elif x_admin_session:
        token = x_admin_session.strip()
    if not token:
        # Allow local demo password header for curl convenience only when explicitly provided
        raise TomatoError(401, "access_denied", "Admin authentication required.", error_type="authentication_error")
    sess = verify_session_token(token, settings.admin_session_secret)
    if sess is None:
        raise TomatoError(401, "access_denied", "Invalid or expired admin session.", error_type="authentication_error")
    return sess


def _resolve_active_providers(settings: Any) -> list[str]:
    """Return active provider names without requiring provider secrets on control.

    In single-origin or simulator mode, local settings already know the active list.
    In separated Docker Compose live mode (where only gateway holds provider keys),
    query gateway /health/ready internally or fall back to CONFIGURED_PROVIDERS env.
    """
    local = settings.configured_providers()
    if settings.provider_mode == "simulator" or local:
        return local
    import os

    env_override = [p.strip() for p in os.getenv("CONFIGURED_PROVIDERS", "").split(",") if p.strip()]
    if env_override:
        return env_override
    try:
        import httpx

        base = settings.internal_gateway_url.rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        resp = httpx.get(f"{base}/health/ready", timeout=1.5)
        if resp.status_code == 200:
            provs = resp.json().get("providers")
            if isinstance(provs, list):
                return [str(p) for p in provs]
    except Exception:
        pass
    return local


def create_control_app() -> FastAPI:
    app = FastAPI(title="Tomato Control API", version="1.0.0")

    @app.exception_handler(TomatoError)
    async def tomato_err_handler(_request: Request, exc: TomatoError):
        return exc.to_response()

    @app.get("/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "ok", "service": "control"}

    # ── Exact Evaluator Hook Routes ───────────────────────────────────────────

    @app.get("/api/eval/providers")
    async def eval_providers():
        settings = get_settings()
        if not settings.tomato_eval_hooks:
            return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "Eval hooks disabled."}})
        return JSONResponse(
            status_code=200,
            headers={"Cache-Control": "no-store"},
            content={"providers": _resolve_active_providers(settings)},
        )

    @app.post("/api/eval/team")
    async def eval_create_team(request: Request):
        settings = get_settings()
        if not settings.tomato_eval_hooks:
            return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "Eval hooks disabled."}})

        raw = await request.body()
        if not raw or not raw.strip():
            payload = EvalTeamRequest()
        else:
            try:
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("Body must be a JSON object")
                # Strict type checks (reject bool for int/float)
                if "rpm" in data and (isinstance(data["rpm"], bool) or not isinstance(data["rpm"], int) or data["rpm"] <= 0):
                    raise ValueError("rpm must be a positive integer")
                if "budget_inr" in data and (isinstance(data["budget_inr"], bool) or not isinstance(data["budget_inr"], (int, float)) or data["budget_inr"] < 0 or math.isnan(data["budget_inr"]) or math.isinf(data["budget_inr"])):
                    raise ValueError("budget_inr must be a non-negative number")
                if "blocked_topics" in data and (not isinstance(data["blocked_topics"], list) or not all(isinstance(x, str) for x in data["blocked_topics"])):
                    raise ValueError("blocked_topics must be an array of strings")
                payload = EvalTeamRequest.model_validate(data)
            except Exception as exc:
                return TomatoError(400, "invalid_request", f"Invalid eval team request: {exc}").to_response()

        rpm = payload.rpm if payload.rpm is not None else settings.default_rpm
        budget_inr = float(payload.budget_inr) if payload.budget_inr is not None else float(settings.default_budget_inr)
        blocked_topics = payload.blocked_topics if payload.blocked_topics is not None else []

        db = get_db()
        team_id = f"eval_{uuid.uuid4().hex[:10]}"
        slug = f"eval-{team_id}"
        name = f"Eval-{team_id}"
        plaintext, lookup, masked = generate_api_key("tmt")
        digest = hash_api_key(plaintext, settings.key_hash_pepper)
        now = utc_now_iso()
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=settings.eval_team_ttl_hours)).isoformat()
        period = current_period()

        with db.tx() as conn:
            eval_spent_row = conn.execute(
                """
                SELECT COALESCE(SUM(l.cost_inr), 0.0) AS total_spent
                FROM usage_ledger l
                JOIN teams t ON t.id = l.team_id
                WHERE t.is_eval_team = 1 AND l.charge_status = 'settled' AND l.injected = 0
                """
            ).fetchone()
            if eval_spent_row and float(eval_spent_row["total_spent"] or 0.0) >= float(settings.eval_global_budget_inr):
                return TomatoError(
                    429,
                    "budget_exceeded",
                    "Global evaluation spend cap has been reached.",
                    error_type="rate_limit_error",
                ).to_response()
            conn.execute(
                """
                INSERT INTO teams
                    (id, name, slug, rpm_limit, token_budget, budget_inr,
                     blocked_topics_json, allowed_providers_json, default_policy,
                     cache_enabled, cache_threshold, cache_ttl_seconds,
                     is_eval_team, expires_at, active_policy_rev, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'cheapest', 1, ?, ?, 1, ?, 1, ?)
                """,
                (
                    team_id,
                    name,
                    slug,
                    rpm,
                    settings.default_token_budget,
                    budget_inr,
                    json.dumps(blocked_topics),
                    json.dumps(_resolve_active_providers(settings)),
                    settings.cache_similarity_threshold,
                    settings.cache_ttl_seconds,
                    expires_at,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO budget_periods
                    (team_id, period, budget_inr, token_budget, spent_inr, held_inr, spent_tokens, held_tokens)
                VALUES (?, ?, ?, ?, 0.0, 0.0, 0, 0)
                """,
                (team_id, period, budget_inr, settings.default_token_budget),
            )
            conn.execute(
                """
                INSERT INTO api_keys
                    (id, team_id, lookup_id, key_digest, masked_prefix, name, rpm_limit, scopes_json, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, 'eval-key', ?, '["chat"]', ?, ?)
                """,
                (f"key_{uuid.uuid4().hex[:10]}", team_id, lookup, digest, masked, rpm, expires_at, now),
            )

        return JSONResponse(
            status_code=200,
            headers={"Cache-Control": "no-store"},
            content={"api_key": plaintext},
        )

    # ── Admin Auth ────────────────────────────────────────────────────────────

    @app.post("/api/admin/auth/login")
    async def admin_login(request: Request):
        settings = get_settings()
        body = await request.json()
        password = str(body.get("password", ""))
        if not hmac.compare_digest(password.encode("utf-8"), settings.admin_bootstrap_password.encode("utf-8")):
            raise TomatoError(401, "access_denied", "Invalid admin credentials.", error_type="authentication_error")
        token = create_session_token("admin", "owner", settings.admin_session_secret)
        return {"token": token, "actor": "admin", "role": "owner", "provider_mode": settings.provider_mode}

    @app.get("/api/admin/meta")
    async def admin_meta():
        settings = get_settings()
        payload = {
            "provider_mode": settings.provider_mode,
            "providers": _resolve_active_providers(settings),
            "eval_hooks": settings.tomato_eval_hooks,
            "usd_inr": settings.usd_inr,
            "embedding_backend": settings.embedding_backend,
            "shadow_enabled": settings.shadow_enabled,
            "live_readiness": settings.live_readiness(),
            "models": [m.model_dump() for m in get_active_models(settings)],
        }
        if settings.show_demo_password_hint and settings.admin_bootstrap_password:
            payload["demo_admin_password"] = settings.admin_bootstrap_password
        return payload

    # ── Teams & Keys ──────────────────────────────────────────────────────────

    @app.get("/api/admin/teams")
    async def list_teams(
        include_eval: bool = Query(default=False),
        _admin: dict[str, str] = Depends(_require_admin),
    ):
        db = get_db()
        period = current_period()
        with db.read() as conn:
            where = "" if include_eval else "WHERE t.is_eval_team = 0"
            rows = conn.execute(
                f"""
                SELECT t.*, COALESCE(bp.spent_inr, 0.0) AS spent_inr,
                       COALESCE(bp.held_inr, 0.0) AS held_inr,
                       COALESCE(bp.spent_tokens, 0) AS spent_tokens,
                       (SELECT COUNT(*) FROM api_keys k WHERE k.team_id = t.id AND k.revoked_at IS NULL) AS active_keys
                FROM teams t
                LEFT JOIN budget_periods bp ON bp.team_id = t.id AND bp.period = ?
                {where}
                ORDER BY t.created_at ASC
                """,
                (period,),
            ).fetchall()
        teams = []
        for r in rows:
            d = dict(r)
            d["blocked_topics"] = json.loads(d.pop("blocked_topics_json", "[]"))
            d["allowed_providers"] = json.loads(d.pop("allowed_providers_json", "[]"))
            teams.append(d)
        return {"teams": teams, "period": period}

    @app.post("/api/admin/teams")
    async def create_team(request: Request, admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json()
        name = str(body.get("name", "")).strip()
        if not name:
            raise TomatoError(400, "invalid_request", "Team name is required.")
        slug = str(body.get("slug") or name.lower().replace(" ", "-"))
        rpm = int(body.get("rpm_limit", 60))
        budget_inr = float(body.get("budget_inr", 100.0))
        token_budget = int(body.get("token_budget", 250000))
        blocked_topics = list(body.get("blocked_topics", []))
        default_policy = str(body.get("default_policy", "cheapest"))
        team_id = f"team_{uuid.uuid4().hex[:8]}"
        now = utc_now_iso()
        period = current_period()
        db = get_db()
        with db.tx() as conn:
            conn.execute(
                """
                INSERT INTO teams
                    (id, name, slug, rpm_limit, token_budget, budget_inr,
                     blocked_topics_json, allowed_providers_json, default_policy,
                     cache_enabled, cache_threshold, cache_ttl_seconds,
                     is_eval_team, active_policy_rev, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '["openai","anthropic"]', ?, 1, 0.93, 900, 0, 1, ?)
                """,
                (team_id, name, slug, rpm, token_budget, budget_inr, json.dumps(blocked_topics), default_policy, now),
            )
            conn.execute(
                "INSERT INTO budget_periods (team_id, period, budget_inr, token_budget) VALUES (?, ?, ?, ?)",
                (team_id, period, budget_inr, token_budget),
            )
            db.record_audit(conn, admin["subject"], "team.create", "team", team_id, after={"name": name, "budget_inr": budget_inr})
        return {"id": team_id, "name": name, "slug": slug, "rpm_limit": rpm, "budget_inr": budget_inr}

    @app.patch("/api/admin/teams/{team_id}")
    async def update_team(team_id: str, request: Request, admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json()
        db = get_db()
        period = current_period()
        with db.tx() as conn:
            existing = conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
            if existing is None:
                raise TomatoError(404, "not_found", "Team not found.")
            rpm = int(body.get("rpm_limit", existing["rpm_limit"]))
            budget_inr = float(body.get("budget_inr", existing["budget_inr"]))
            token_budget = int(body.get("token_budget", existing["token_budget"]))
            blocked_topics = json.dumps(body["blocked_topics"]) if "blocked_topics" in body else existing["blocked_topics_json"]
            default_policy = str(body.get("default_policy", existing["default_policy"]))
            cache_enabled = int(bool(body.get("cache_enabled", existing["cache_enabled"])))
            cache_threshold = float(body.get("cache_threshold", existing["cache_threshold"]))
            cache_ttl = int(body.get("cache_ttl_seconds", existing["cache_ttl_seconds"]))
            new_rev = int(existing["active_policy_rev"]) + 1
            conn.execute(
                """
                UPDATE teams
                SET rpm_limit = ?, budget_inr = ?, token_budget = ?, blocked_topics_json = ?,
                    default_policy = ?, cache_enabled = ?, cache_threshold = ?,
                    cache_ttl_seconds = ?, active_policy_rev = ?
                WHERE id = ?
                """,
                (rpm, budget_inr, token_budget, blocked_topics, default_policy, cache_enabled, cache_threshold, cache_ttl, new_rev, team_id),
            )
            conn.execute(
                "UPDATE budget_periods SET budget_inr = ?, token_budget = ? WHERE team_id = ? AND period = ?",
                (budget_inr, token_budget, team_id, period),
            )
            db.record_audit(conn, admin["subject"], "team.update", "team", team_id, after={"policy_rev": new_rev, "budget_inr": budget_inr})
        return {"id": team_id, "active_policy_rev": new_rev, "budget_inr": budget_inr, "rpm_limit": rpm}

    @app.get("/api/admin/teams/{team_id}/keys")
    async def list_team_keys(team_id: str, _admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            rows = conn.execute(
                "SELECT id, team_id, lookup_id, masked_prefix, name, rpm_limit, revoked_at, expires_at, last_used_at, created_at FROM api_keys WHERE team_id = ? ORDER BY created_at DESC",
                (team_id,),
            ).fetchall()
        return {"keys": [dict(r) for r in rows]}

    @app.post("/api/admin/teams/{team_id}/keys")
    async def create_team_key(team_id: str, request: Request, admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json() if await request.body() else {}
        settings = get_settings()
        db = get_db()
        plaintext, lookup, masked = generate_api_key("tmt")
        digest = hash_api_key(plaintext, settings.key_hash_pepper)
        key_id = f"key_{uuid.uuid4().hex[:10]}"
        name = str(body.get("name", "api-key"))
        with db.tx() as conn:
            team = conn.execute("SELECT rpm_limit FROM teams WHERE id = ?", (team_id,)).fetchone()
            if team is None:
                raise TomatoError(404, "not_found", "Team not found.")
            rpm = int(body.get("rpm_limit", team["rpm_limit"]))
            conn.execute(
                """
                INSERT INTO api_keys (id, team_id, lookup_id, key_digest, masked_prefix, name, rpm_limit, scopes_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '["chat"]', ?)
                """,
                (key_id, team_id, lookup, digest, masked, name, rpm, utc_now_iso()),
            )
            db.record_audit(conn, admin["subject"], "key.create", "api_key", key_id, after={"team_id": team_id, "masked_prefix": masked})
        return JSONResponse(
            status_code=200,
            headers={"Cache-Control": "no-store"},
            content={"id": key_id, "api_key": plaintext, "masked_prefix": masked, "name": name, "rpm_limit": rpm},
        )

    @app.delete("/api/admin/keys/{key_id}")
    async def revoke_key(key_id: str, admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        now = utc_now_iso()
        with db.tx() as conn:
            conn.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ?", (now, key_id))
            db.record_audit(conn, admin["subject"], "key.revoke", "api_key", key_id, after={"revoked_at": now})
        return {"id": key_id, "revoked_at": now}

    @app.put("/api/admin/teams/{team_id}/routes/{route_name}")
    async def update_route_policy(team_id: str, route_name: str, request: Request, admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json()
        policy = str(body.get("policy", "cheapest"))
        if policy not in ("cheapest", "fastest", "best_quality"):
            raise TomatoError(400, "invalid_request", "policy must be cheapest, fastest, or best_quality.")
        provider_order = list(body.get("provider_order", ["openai", "anthropic"]))
        db = get_db()
        with db.tx() as conn:
            cur = conn.execute(
                "SELECT COALESCE(MAX(revision), 0) AS m FROM route_policies WHERE team_id = ? AND route_name = ?",
                (team_id, route_name),
            ).fetchone()
            next_rev = int(cur["m"]) + 1
            conn.execute(
                "UPDATE route_policies SET is_active = 0 WHERE team_id = ? AND route_name = ?",
                (team_id, route_name),
            )
            rp_id = f"rp_{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO route_policies
                    (id, team_id, route_name, revision, policy, provider_order_json, expected_output_tokens, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (rp_id, team_id, route_name, next_rev, policy, json.dumps(provider_order), int(body.get("expected_output_tokens", 256)), utc_now_iso()),
            )
            db.record_audit(conn, admin["subject"], "route.update", "route_policy", rp_id, after={"route": route_name, "revision": next_rev, "policy": policy})
        return {"id": rp_id, "team_id": team_id, "route_name": route_name, "revision": next_rev, "policy": policy, "provider_order": provider_order}

    # ── Prompt Registry ───────────────────────────────────────────────────────

    @app.get("/api/admin/prompts")
    async def list_prompts(_admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            prompts = [dict(r) for r in conn.execute("SELECT * FROM prompts ORDER BY created_at DESC").fetchall()]
            for p in prompts:
                vers = conn.execute(
                    "SELECT * FROM prompt_versions WHERE prompt_id = ? ORDER BY version ASC",
                    (p["id"],),
                ).fetchall()
                p["versions"] = [
                    {**dict(v), "variables_schema": json.loads(v["variables_schema_json"] or "{}")}
                    for v in vers
                ]
        return {"prompts": prompts}

    @app.post("/api/admin/prompts")
    async def create_prompt(request: Request, admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json()
        team_id = str(body.get("team_id", "team_01"))
        slug = str(body.get("slug", "")).strip()
        system_template = str(body.get("system_template", "")).strip()
        if not slug or not system_template:
            raise TomatoError(400, "invalid_request", "slug and system_template are required.")
        schema = body.get("variables_schema", {})
        prm_id = f"prm_{uuid.uuid4().hex[:10]}"
        ver_id = f"{prm_id}_v1"
        checksum = sha256_text(f"{system_template}||{json.dumps(schema, sort_keys=True)}")
        now = utc_now_iso()
        db = get_db()
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO prompts (id, team_id, slug, description, active_version, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                (prm_id, team_id, slug, str(body.get("description", "")), now),
            )
            conn.execute(
                """
                INSERT INTO prompt_versions
                    (id, prompt_id, version, system_template, user_template, variables_schema_json, author, change_note, checksum, created_at)
                VALUES (?, ?, 1, ?, '', ?, ?, ?, ?, ?)
                """,
                (ver_id, prm_id, system_template, json.dumps(schema), admin["subject"], str(body.get("change_note", "Initial version")), checksum, now),
            )
            db.record_audit(conn, admin["subject"], "prompt.create", "prompt", prm_id, after={"slug": slug, "version": 1})
        return {"id": prm_id, "slug": slug, "active_version": 1}

    @app.post("/api/admin/prompts/{prompt_id}/versions")
    async def add_prompt_version(prompt_id: str, request: Request, admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json()
        system_template = str(body.get("system_template", "")).strip()
        if not system_template:
            raise TomatoError(400, "invalid_request", "system_template is required.")
        schema = body.get("variables_schema", {})
        checksum = sha256_text(f"{system_template}||{json.dumps(schema, sort_keys=True)}")
        db = get_db()
        with db.tx() as conn:
            prm = conn.execute("SELECT * FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
            if prm is None:
                raise TomatoError(404, "not_found", "Prompt not found.")
            cur = conn.execute("SELECT COALESCE(MAX(version), 0) AS m FROM prompt_versions WHERE prompt_id = ?", (prompt_id,)).fetchone()
            next_ver = int(cur["m"]) + 1
            ver_id = f"{prompt_id}_v{next_ver}"
            conn.execute(
                """
                INSERT INTO prompt_versions
                    (id, prompt_id, version, system_template, user_template, variables_schema_json, author, change_note, checksum, created_at)
                VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, ?)
                """,
                (ver_id, prompt_id, next_ver, system_template, json.dumps(schema), admin["subject"], str(body.get("change_note", "")), checksum, utc_now_iso()),
            )
            db.record_audit(conn, admin["subject"], "prompt.version", "prompt", prompt_id, after={"version": next_ver, "checksum": checksum})
        return {"id": ver_id, "prompt_id": prompt_id, "version": next_ver, "checksum": checksum}

    @app.post("/api/admin/prompts/{prompt_id}/promote")
    async def promote_prompt(prompt_id: str, request: Request, admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json()
        version = int(body.get("version", 1))
        db = get_db()
        with db.tx() as conn:
            prm = conn.execute("SELECT * FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
            if prm is None:
                raise TomatoError(404, "not_found", "Prompt not found.")
            ver = conn.execute("SELECT * FROM prompt_versions WHERE prompt_id = ? AND version = ?", (prompt_id, version)).fetchone()
            if ver is None:
                raise TomatoError(404, "not_found", f"Version {version} not found.")
            prev = int(prm["active_version"])
            conn.execute("UPDATE prompts SET active_version = ? WHERE id = ?", (version, prompt_id))
            # Invalidate semantic cache entries for this team on promotion
            conn.execute("DELETE FROM semantic_cache WHERE team_id = ?", (prm["team_id"],))
            db.record_audit(conn, admin["subject"], "prompt.promote", "prompt", prompt_id, before={"active_version": prev}, after={"active_version": version})
        return {"id": prompt_id, "previous_version": prev, "active_version": version}

    # ── Datasets & 2x2 Evaluations ────────────────────────────────────────────

    @app.get("/api/admin/datasets")
    async def list_datasets(_admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            rows = conn.execute(
                "SELECT d.*, (SELECT COUNT(*) FROM dataset_cases c WHERE c.dataset_id = d.id) AS case_count FROM datasets d ORDER BY d.created_at DESC"
            ).fetchall()
        return {"datasets": [dict(r) for r in rows]}

    @app.get("/api/admin/evals")
    async def list_evals(_admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            runs = [dict(r) for r in conn.execute("SELECT * FROM eval_runs ORDER BY created_at DESC LIMIT 20").fetchall()]
        return {"runs": runs}

    @app.post("/api/admin/evals", status_code=202)
    async def start_eval(request: Request, _admin: dict[str, str] = Depends(_require_admin)):
        body = await request.json()
        db = get_db()
        settings = get_settings()
        models = get_active_models(settings)
        default_a = models[0].alias if models else "sim-openai"
        default_b = models[1].alias if len(models) > 1 else default_a

        dataset_id = str(body.get("dataset_id", "ds_support_triage_v1"))
        prompt_slug = str(body.get("prompt_slug", "support-triage"))
        team_id = str(body.get("team_id", "team_01"))
        version_a = int(body.get("version_a", 1))
        version_b = int(body.get("version_b", 2))
        model_a = str(body.get("model_a", default_a))
        model_b = str(body.get("model_b", default_b))
        seed = int(body.get("seed", 42))

        with db.read() as conn:
            cc = conn.execute("SELECT COUNT(*) AS n FROM dataset_cases WHERE dataset_id = ?", (dataset_id,)).fetchone()
            n_cases = int(cc["n"]) if cc else 0
        if n_cases == 0:
            raise TomatoError(404, "not_found", "Dataset not found or empty.")

        run_id = f"eval_{uuid.uuid4().hex[:10]}"
        total = n_cases * 4
        est_cost = round(total * 0.04, 4)
        now = utc_now_iso()
        with db.tx() as conn:
            conn.execute(
                """
                INSERT INTO eval_runs
                    (id, team_id, dataset_id, prompt_slug, version_a, version_b,
                     model_a, model_b, status, seed, total_cases, completed_cases,
                     estimated_cost_inr, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, 0, ?, ?, ?)
                """,
                (run_id, team_id, dataset_id, prompt_slug, version_a, version_b, model_a, model_b, seed, total, est_cost, now, now),
            )

        asyncio.create_task(run_eval_job(run_id))
        return {"run_id": run_id, "status": "queued", "total_calls": total, "estimated_cost_inr": est_cost}

    @app.post("/api/admin/evals/{run_id}/resume", status_code=202)
    async def resume_eval(run_id: str, _admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            run = conn.execute("SELECT * FROM eval_runs WHERE id = ?", (run_id,)).fetchone()
            if run is None:
                raise TomatoError(404, "not_found", "Evaluation run not found.")
        with db.tx() as conn:
            conn.execute(
                "UPDATE eval_runs SET status = 'queued', error_message = NULL, updated_at = ? WHERE id = ?",
                (utc_now_iso(), run_id),
            )
        asyncio.create_task(run_eval_job(run_id, resume=True))
        return {"run_id": run_id, "status": "queued", "resumed": True}

    @app.get("/api/admin/evals/{run_id}")
    async def get_eval(run_id: str, _admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        return compute_eval_summary(db, run_id)

    # ── Metrics, Traces, Breakers, Shadow, A/B ────────────────────────────────

    @app.get("/api/admin/metrics")
    async def get_metrics(
        team_id: str | None = Query(default=None),
        _admin: dict[str, str] = Depends(_require_admin),
    ):
        db = get_db()
        where = "WHERE team_id = ?" if team_id else ""
        params = (team_id,) if team_id else ()
        with db.read() as conn:
            traces = conn.execute(
                f"SELECT outcome, status_code, total_latency_ms, first_content_ms, cache_status, fallback_used, error_code, cost_inr, selected_provider, team_id, created_at FROM traces {where}",
                params,
            ).fetchall()
            spend_rows = conn.execute(
                """
                SELECT t.name AS team_name, l.team_id, SUM(l.cost_inr) AS spend_inr, SUM(l.total_tokens) AS total_tokens, COUNT(*) AS attempts
                FROM usage_ledger l
                LEFT JOIN teams t ON t.id = l.team_id
                GROUP BY l.team_id
                ORDER BY spend_inr DESC
                LIMIT 12
                """
            ).fetchall()
            holds_row = conn.execute("SELECT COALESCE(SUM(held_inr), 0.0) AS total_held FROM budget_periods").fetchone()

        total = len(traces)
        success_lats = [float(r["total_latency_ms"]) for r in traces if r["outcome"] == "success"]
        ttft_lats = [float(r["first_content_ms"]) for r in traces if r["first_content_ms"] is not None]
        errors = sum(1 for r in traces if r["outcome"] not in ("success",))
        fallbacks = sum(1 for r in traces if r["fallback_used"])
        hits = sum(1 for r in traces if r["cache_status"] == "hit")
        misses = sum(1 for r in traces if r["cache_status"] == "miss")
        rpm_denials = sum(1 for r in traces if r["error_code"] == "rpm_exceeded")
        total_spend = sum(float(r["spend_inr"] or 0.0) for r in spend_rows)

        return {
            "total_requests": total,
            "p50_latency_ms": _percentile(success_lats, 50),
            "p95_latency_ms": _percentile(success_lats, 95),
            "p95_ttft_ms": _percentile(ttft_lats, 95),
            "error_rate": round(errors / total, 4) if total else 0.0,
            "fallback_rate": round(fallbacks / total, 4) if total else 0.0,
            "cache_hit_rate": round(hits / (hits + misses), 4) if (hits + misses) else None,
            "cache_hits": hits,
            "cache_misses": misses,
            "rpm_denials": rpm_denials,
            "total_spend_inr": round(total_spend, 4),
            "total_held_inr": round(float(holds_row["total_held"] or 0.0), 4),
            "spend_by_team": [dict(r) for r in spend_rows],
            "telemetry": get_trace_pipeline(db).health(),
            "breakers": get_breaker().snapshot(),
        }

    @app.get("/api/admin/traces")
    async def list_traces(
        team_id: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        request_id: str | None = Query(default=None),
        provider: str | None = Query(default=None),
        limit: int = Query(default=50, le=2000),
        _admin: dict[str, str] = Depends(_require_admin),
    ):
        db = get_db()
        clauses = []
        params: list[Any] = []
        if team_id:
            clauses.append("team_id = ?")
            params.append(team_id)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if request_id:
            clauses.append("request_id LIKE ?")
            params.append(f"%{request_id}%")
        if provider:
            clauses.append("selected_provider = ?")
            params.append(provider)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        with db.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM traces {where} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["redactions"] = json.loads(d.pop("redactions_json", "{}"))
            out.append(d)
        return {"traces": out}

    @app.get("/api/admin/traces/{request_id}")
    async def get_trace_detail(request_id: str, _admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            t = conn.execute("SELECT * FROM traces WHERE request_id = ?", (request_id,)).fetchone()
            if t is None:
                raise TomatoError(404, "not_found", "Trace not found.")
            atts = conn.execute(
                "SELECT * FROM trace_attempts WHERE request_id = ? ORDER BY attempt_index ASC",
                (request_id,),
            ).fetchall()
        d = dict(t)
        d["redactions"] = json.loads(d.pop("redactions_json", "{}"))
        d["attempts"] = [dict(a) for a in atts]
        return d

    @app.get("/api/admin/shadow")
    async def list_shadow(_admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM shadow_comparisons ORDER BY created_at DESC LIMIT 50").fetchall()]
        total = len(rows)
        agree = sum(1 for r in rows if r["exact_agreement"])
        return {
            "comparisons": rows,
            "sample_count": total,
            "agreement_rate": round(agree / total, 4) if total else None,
        }

    @app.get("/api/admin/ab")
    async def list_ab(_admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.read() as conn:
            exps = [dict(r) for r in conn.execute("SELECT * FROM ab_experiments ORDER BY created_at DESC").fetchall()]
            stats = [
                dict(r)
                for r in conn.execute(
                    "SELECT ab_variant, COUNT(*) AS requests, AVG(total_latency_ms) AS avg_latency_ms, SUM(cost_inr) AS total_cost_inr FROM traces WHERE ab_variant IS NOT NULL GROUP BY ab_variant"
                ).fetchall()
            ]
        return {"experiments": exps, "stats": stats}

    @app.post("/api/admin/ab/{exp_id}/stop")
    async def stop_ab(exp_id: str, admin: dict[str, str] = Depends(_require_admin)):
        db = get_db()
        with db.tx() as conn:
            conn.execute("UPDATE ab_experiments SET active = 0 WHERE id = ?", (exp_id,))
            db.record_audit(conn, admin["subject"], "ab.stop", "ab_experiment", exp_id)
        return {"id": exp_id, "active": False}

    return app


app = create_control_app()
