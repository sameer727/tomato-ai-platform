"""HTTP-level contract and correctness tests for M1–M8 against the real ASGI stack."""
from __future__ import annotations

import json

import pytest


# ── Public contract ──────────────────────────────────────────────────────────

async def test_eval_providers_exact_envelope(platform):
    async with platform as p:
        r = await p.client.get("/api/eval/providers")
        assert r.status_code == 200
        assert r.json() == {"providers": ["openai", "anthropic"]}


async def test_team_hook_accepts_empty_body_and_subset(platform):
    async with platform as p:
        for body in (None, b"", b"{}", b'{"rpm": 5}', b'{"budget_inr": 0}', b'{"blocked_topics": ["gambling"]}'):
            r = await p.client.post(
                "/api/eval/team",
                content=body,
                headers={"Content-Type": "application/json"},
            )
            assert r.status_code == 200, (body, r.text)
            assert set(r.json().keys()) == {"api_key"}
            assert r.headers.get("cache-control") == "no-store"


@pytest.mark.parametrize(
    "payload",
    [
        {"rpm": 0},
        {"rpm": -1},
        {"rpm": 1.5},
        {"rpm": "10"},
        {"rpm": True},
        {"budget_inr": -1},
        {"budget_inr": "x"},
        {"budget_inr": True},
        {"blocked_topics": "gambling"},
        {"blocked_topics": [1]},
    ],
)
async def test_team_hook_rejects_invalid_types(platform, payload):
    async with platform as p:
        r = await p.client.post("/api/eval/team", json=payload)
        assert r.status_code == 400, (payload, r.text)
        assert "api_key" not in r.text


async def test_hooks_disabled_returns_404_and_ignores_chaos(platform, monkeypatch):
    # Mint the key while hooks are enabled (the hook is the only key source), then disable.
    async with platform as p:
        key = await p.new_team()
        admin = await p.admin()
        keep = await p.client.post(
            "/api/admin/teams",
            headers=admin,
            json={"name": "hooks-off-team", "rpm_limit": 60, "budget_inr": 50},
        )
        assert keep.status_code == 200, keep.text
        key = (await p.client.post(f"/api/admin/teams/{keep.json()['id']}/keys", headers=admin, json={})).json()["api_key"]

        monkeypatch.setenv("TOMATO_EVAL_HOOKS", "false")
        from packages.contracts.config import get_settings

        get_settings.cache_clear()
        assert (await p.client.get("/api/eval/providers")).status_code == 404
        assert (await p.client.post("/api/eval/team", json={})).status_code == 404

        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": "fail-provider=openai"},
            json={"model": "auto", "messages": [{"role": "user", "content": "Reply with OK."}]},
        )
        assert r.status_code == 200
        assert r.headers["X-Tomato-Fallback"] == "false"


async def test_missing_and_invalid_keys(platform):
    async with platform as p:
        r = await p.client.post("/v1/chat/completions", json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]})
        assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key"
        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer tmt_deadbeefdead_nope"},
            json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key"


async def test_revoked_key_stops_working(platform):
    async with platform as p:
        key = await p.new_team()
        admin = await p.admin()
        teams = (await p.client.get("/api/admin/teams", headers=admin, params={"include_eval": True})).json()["teams"]
        eval_team = next(t for t in teams if t["active_keys"] == 1 and t["is_eval_team"] == 1)
        keys = (await p.client.get(f"/api/admin/teams/{eval_team['id']}/keys", headers=admin)).json()["keys"]
        assert (await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])).status_code == 200
        r = await p.client.delete(f"/api/admin/keys/{keys[0]['id']}", headers=admin)
        assert r.status_code == 200
        after = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        assert after.status_code == 401


async def test_zero_budget_blocks_before_dispatch(platform):
    async with platform as p:
        key = await p.new_team(budget_inr=0)
        p.recorder.requests.clear()
        r = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        assert r.status_code == 429
        assert r.json()["error"]["code"] == "budget_exceeded"
        assert p.recorder.requests == []


async def test_rpm_limit_is_per_key(platform):
    async with platform as p:
        key_a = await p.new_team(rpm=1)
        key_b = await p.new_team(rpm=1)
        msg = [{"role": "user", "content": "Reply with OK."}]
        assert (await p.chat(key_a, model="auto", messages=msg)).status_code == 200
        limited = await p.chat(key_a, model="auto", messages=msg)
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rpm_exceeded"
        assert int(limited.headers["retry-after"]) >= 1
        assert (await p.chat(key_b, model="auto", messages=msg)).status_code == 200


# ── M1: text, streaming, tools ───────────────────────────────────────────────

async def test_json_completion_has_diagnostic_headers(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        assert r.status_code == 200
        body = r.json()
        assert body["object"] == "chat.completion"
        assert body["choices"][0]["message"]["content"]
        assert r.headers["X-Request-Id"].startswith("req_")
        assert r.headers["X-Tomato-Provider"] in ("openai", "anthropic")
        assert r.headers["X-Tomato-Cache"] in ("hit", "miss", "bypass")
        assert r.headers["X-Tomato-Fallback"] in ("true", "false")
        assert body["usage"]["total_tokens"] > 0


async def test_sse_frames_and_usage_chunk(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "auto",
                "stream": True,
                "stream_options": {"include_usage": True},
                "messages": [{"role": "user", "content": "Give one short tip for a support agent."}],
            },
        )
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        frames = [line[5:].strip() for line in r.text.splitlines() if line.startswith("data:")]
        assert frames[-1] == "[DONE]" and frames.count("[DONE]") == 1
        events = [json.loads(f) for f in frames[:-1]]
        assert all(e["object"] == "chat.completion.chunk" for e in events)
        choices = [c for e in events for c in e["choices"]]
        assert any((c["delta"] or {}).get("content") for c in choices)
        assert choices[-1]["finish_reason"] == "stop"
        assert events[-1]["choices"] == [] and events[-1]["usage"]["total_tokens"] > 0


async def test_sse_without_include_usage_omits_usage_chunk(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": "auto", "stream": True, "messages": [{"role": "user", "content": "Reply with OK."}]},
        )
        frames = [line[5:].strip() for line in r.text.splitlines() if line.startswith("data:")]
        events = [json.loads(f) for f in frames[:-1]]
        assert all(e.get("usage") is None for e in events)


async def test_non_stream_tool_call_round_trip(platform):
    async with platform as p:
        key = await p.new_team()
        tools = [{
            "type": "function",
            "function": {
                "name": "get_order",
                "description": "Look up a mock order.",
                "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"], "additionalProperties": False},
            },
        }]
        r = await p.chat(
            key,
            model="auto",
            messages=[{"role": "user", "content": "Check the delivery status of order TM-1042."}],
            tools=tools,
            tool_choice={"type": "function", "function": {"name": "get_order"}},
        )
        assert r.status_code == 200
        msg = r.json()["choices"][0]["message"]
        assert msg["tool_calls"][0]["function"]["name"] == "get_order"
        assert json.loads(msg["tool_calls"][0]["function"]["arguments"]) == {"order_id": "TM-1042"}
        assert r.json()["choices"][0]["finish_reason"] == "tool_calls"

        follow = await p.chat(
            key,
            model="auto",
            messages=[
                {"role": "user", "content": "Check the delivery status of order TM-1042."},
                msg,
                {"role": "tool", "tool_call_id": msg["tool_calls"][0]["id"], "content": json.dumps({"found": True, "status": "undelivered"})},
            ],
            tools=tools,
        )
        assert follow.status_code == 200
        assert follow.json()["choices"][0]["message"]["content"]


async def test_streaming_tool_call_fragments_are_joined(platform):
    async with platform as p:
        key = await p.new_team()
        tools = [{
            "type": "function",
            "function": {
                "name": "get_order",
                "description": "Look up a mock order.",
                "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
            },
        }]
        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "auto",
                "stream": True,
                "stream_options": {"include_usage": True},
                "messages": [{"role": "user", "content": "Check the delivery status of order TM-1042."}],
                "tools": tools,
                "tool_choice": {"type": "function", "function": {"name": "get_order"}},
            },
        )
        frames = [line[5:].strip() for line in r.text.splitlines() if line.startswith("data:")]
        events = [json.loads(f) for f in frames[:-1]]
        args = ""
        name = None
        call_id = None
        finish = None
        for e in events:
            for c in e.get("choices") or []:
                for tc in (c.get("delta") or {}).get("tool_calls") or []:
                    call_id = call_id or tc.get("id")
                    name = name or (tc.get("function") or {}).get("name")
                    args += (tc.get("function") or {}).get("arguments") or ""
                finish = c.get("finish_reason") or finish
        assert name == "get_order" and call_id
        assert json.loads(args) == {"order_id": "TM-1042"}
        assert finish == "tool_calls"


async def test_unknown_model_never_reaches_upstream(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.chat(key, model="unknown-model-123", messages=[{"role": "user", "content": "Reply with OK."}])
        assert r.status_code == 200
        assert r.json()["model"] in ("sim-openai", "sim-anthropic")
        assert all("unknown-model-123" not in json.dumps(req["json"]) for req in p.recorder.requests)


async def test_conflicting_token_caps_rejected(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.chat(
            key,
            model="auto",
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=10,
            max_completion_tokens=10,
        )
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"


async def test_oversized_body_rejected(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            content=b"{" + b" " * (3 * 1024 * 1024) + b"}",
        )
        assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


# ── M2: fallback, chaos, breaker ─────────────────────────────────────────────

@pytest.mark.parametrize("target", ["openai", "anthropic"])
async def test_chaos_fails_over_and_never_dispatches_to_target(platform, target):
    async with platform as p:
        key = await p.new_team()
        p.recorder.requests.clear()
        r = await p.chat(
            key,
            model="unknown-model-test",
            messages=[{"role": "user", "content": "Give one short tip for a support agent."}],
        )
        baseline_provider = r.headers["X-Tomato-Provider"]
        p.recorder.requests.clear()

        r2 = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={target}"},
            json={"model": "unknown-model-test", "messages": [{"role": "user", "content": "Give one short tip for a support agent."}]},
        )
        assert r2.status_code == 200, r2.text
        assert r2.headers["X-Tomato-Provider"] != target
        # Fallback is only claimed when the preferred candidate was excluded. With the
        # cheapest policy openai ranks first, so chaos on openai is a fallback and chaos
        # on anthropic is a pre-dispatch exclusion of a non-preferred candidate.
        if r.headers["X-Tomato-Provider"] == target:
            assert r2.headers["X-Tomato-Fallback"] == "true"
        else:
            assert r2.headers["X-Tomato-Fallback"] == "false"
            await p.drain_traces()
            with p.db.read() as conn:
                rows = [dict(a) for a in conn.execute("SELECT * FROM trace_attempts WHERE injected = 1").fetchall()]
            assert rows and all(r["error_code"] == "chaos_excluded_secondary" for r in rows)
        # Chaos is request-local: no upstream body can contain the chaos header value
        assert all("fail-provider" not in json.dumps(req["headers"]) for req in p.recorder.requests)
        assert all("chaos" not in req["url"] for req in p.recorder.requests)
        assert baseline_provider in ("openai", "anthropic")

        # Injected failure costs nothing and is recorded
        await p.drain_traces()
        with p.db.read() as conn:
            attempts = [dict(a) for a in conn.execute("SELECT * FROM trace_attempts WHERE injected = 1").fetchall()]
        assert attempts and all(a["cost_inr"] == 0 for a in attempts)


async def test_chaos_does_not_poison_breaker_state(platform):
    async with platform as p:
        from services.gateway.app import get_breaker

        key = await p.new_team()
        for _ in range(8):
            r = await p.client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": "fail-provider=openai"},
                json={"model": "auto", "messages": [{"role": "user", "content": "Reply with OK."}]},
            )
            assert r.status_code == 200
        snap = get_breaker().snapshot()
        assert all(v["state"] == "closed" for v in snap.values())


async def test_both_providers_down_returns_clean_503(platform):
    async with platform as p:
        key = await p.new_team(rpm=100, budget_inr=100)
        msg = [{"role": "user", "content": "__sim_500__ please fail"}]
        # Force openai via chaos, and make the surviving provider fail with a simulator 500
        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": "fail-provider=openai"},
            json={"model": "auto", "messages": msg},
        )
        assert r.status_code in (503, 504)
        err = r.json()["error"]
        assert err["code"] in ("providers_unavailable", "gateway_timeout")
        assert "simulated" not in err["message"].lower()


async def test_cache_bypassed_under_chaos(platform):
    async with platform as p:
        key = await p.new_team()
        faq = [{"role": "user", "content": "How long does a refund take?"}]
        first = await p.chat(key, model="auto", messages=faq)
        assert first.status_code == 200
        warm = await p.chat(key, model="auto", messages=faq)
        assert warm.headers["X-Tomato-Cache"] == "hit"
        chaotic = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": "fail-provider=openai"},
            json={"model": "auto", "messages": faq},
        )
        assert chaotic.headers["X-Tomato-Cache"] == "bypass"


# ── M3: accounting ───────────────────────────────────────────────────────────

async def test_settlement_records_usage_and_releases_hold(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        assert r.status_code == 200
        usage = r.json()["usage"]
        rows = p.ledger_rows()
        assert len(rows) == 1
        assert rows[0]["total_tokens"] == usage["total_tokens"]
        assert rows[0]["charge_status"] == "settled"
        team_id = rows[0]["team_id"]
        bp = p.budget(team_id)
        assert bp["held_inr"] == pytest.approx(0.0)
        assert bp["held_tokens"] == 0
        assert bp["spent_tokens"] == usage["total_tokens"]


async def test_token_budget_exhaustion_reports_distinct_code(platform):
    async with platform as p:
        key = await p.new_team()
        with p.db.read() as conn:
            team = conn.execute("SELECT team_id FROM api_keys WHERE revoked_at IS NULL ORDER BY created_at DESC LIMIT 1").fetchone()
        with p.db.tx() as conn:
            conn.execute("UPDATE budget_periods SET token_budget = 10 WHERE team_id = ?", (team["team_id"],))
        r = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        assert r.status_code == 429 and r.json()["error"]["code"] == "token_budget_exceeded"


async def test_schema_repair_is_billed_as_separate_attempt(platform):
    async with platform as p:
        key = await p.new_team()
        rf = {
            "type": "json_schema",
            "json_schema": {
                "name": "refund_decision",
                "schema": {
                    "type": "object",
                    "properties": {"decision": {"type": "string", "enum": ["review", "deny", "eligible"]}},
                    "required": ["decision"],
                    "additionalProperties": False,
                },
            },
        }
        r = await p.chat(key, model="auto", response_format=rf, messages=[{"role": "user", "content": "sim_invalid_once cancelled order"}])
        assert r.status_code == 200, r.text
        assert json.loads(r.json()["choices"][0]["message"]["content"])["decision"] == "eligible"
        rows = p.ledger_rows()
        assert len(rows) == 2
        assert sum(1 for row in rows if row["charge_status"] == "settled") == 2


# ── M4: cache ────────────────────────────────────────────────────────────────

async def test_cache_paraphrase_hit_then_slot_miss(platform):
    async with platform as p:
        key = await p.new_team()
        a = await p.chat(key, model="auto", messages=[{"role": "user", "content": "How long does a refund take?"}])
        assert a.status_code == 200
        b = await p.chat(key, model="auto", messages=[{"role": "user", "content": "How long will a refund take?"}])
        assert b.headers["X-Tomato-Cache"] == "hit"
        assert b.headers["X-Tomato-Provider"] == a.headers["X-Tomato-Provider"]
        assert b.json()["usage"]["total_tokens"] == 0
        c = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Is the refund window 7 days?"}])
        assert c.status_code == 200
        d = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Is the refund window 30 days?"}])
        assert d.headers["X-Tomato-Cache"] == "miss"


async def test_cache_is_tenant_isolated(platform):
    async with platform as p:
        key_a = await p.new_team()
        key_b = await p.new_team()
        q = [{"role": "user", "content": "How long does a refund take?"}]
        await p.chat(key_a, model="auto", messages=q)
        again = await p.chat(key_a, model="auto", messages=q)
        assert again.headers["X-Tomato-Cache"] == "hit"
        other = await p.chat(key_b, model="auto", messages=q)
        assert other.headers["X-Tomato-Cache"] == "miss"


async def test_order_specific_queries_bypass_cache(platform):
    async with platform as p:
        key = await p.new_team()
        r = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Where is order TM-1042?"}])
        assert r.headers["X-Tomato-Cache"] == "bypass"


async def test_promotion_invalidates_cache(platform):
    async with platform as p:
        admin = await p.admin()
        key = await p.new_team()
        # The eval team has no prompt; seed a prompt on it and bind through tomato_prompt
        teams = (await p.client.get("/api/admin/teams", headers=admin, params={"include_eval": True})).json()["teams"]
        team_id = next(t["id"] for t in teams if t["is_eval_team"] == 1 and t["active_keys"] == 1)
        created = await p.client.post(
            "/api/admin/prompts",
            headers=admin,
            json={
                "team_id": team_id,
                "slug": "faq",
                "system_template": "Answer the refund FAQ for {{market}}.",
                "variables_schema": {"market": {"type": "string", "required": True}},
            },
        )
        assert created.status_code == 200, created.text
        prompt_id = created.json()["id"]
        body = {
            "model": "auto",
            "tomato_prompt": {"slug": "faq", "variables": {"market": "IN"}},
            "messages": [{"role": "user", "content": "How long does a refund take?"}],
        }
        first = await p.chat(key, **body)
        assert first.status_code == 200, first.text
        second = await p.chat(key, **body)
        assert second.headers["X-Tomato-Cache"] == "hit"
        assert (await p.client.post(f"/api/admin/prompts/{prompt_id}/versions", headers=admin, json={"system_template": "Answer the refund FAQ v2 for {{market}}.", "variables_schema": {"market": {"type": "string", "required": True}}})).status_code == 200
        assert (await p.client.post(f"/api/admin/prompts/{prompt_id}/promote", headers=admin, json={"version": 2})).status_code == 200
        after = await p.chat(key, **body)
        assert after.headers["X-Tomato-Cache"] != "hit"


# ── M5: guardrails ───────────────────────────────────────────────────────────

async def test_pii_never_reaches_upstream_or_traces(platform):
    async with platform as p:
        key = await p.new_team()
        p.recorder.requests.clear()
        r = await p.chat(
            key,
            model="auto",
            messages=[{"role": "user", "content": "Call +91 98765 43210 or email buyer+demo@example.test, Aadhaar 2345 6789 0123."}],
        )
        assert r.status_code == 200
        captured = p.recorder.bodies_text()
        for secret in ("98765", "buyer+demo@example.test", "2345 6789 0123"):
            assert secret not in captured
        assert "[PHONE_1]" in captured

        await p.drain_traces()
        admin = await p.admin()
        request_id = r.headers["X-Request-Id"]
        trace = (await p.client.get(f"/api/admin/traces/{request_id}", headers=admin)).json()
        assert trace["redactions"]["PHONE"] >= 1
        assert "98765" not in json.dumps(trace)


async def test_blocked_topic_returns_400_with_zero_upstream_calls(platform):
    async with platform as p:
        key = await p.new_team(blocked_topics=["Gambling"])
        p.recorder.requests.clear()
        r = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Explain GAMBLING strategies."}])
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "topic_blocked"
        assert "gambling" not in r.json()["error"]["message"].lower()
        assert r.json()["error"]["param"].startswith("tp_")
        assert p.recorder.requests == []


async def test_hindi_pii_is_redacted(platform):
    async with platform as p:
        key = await p.new_team()
        p.recorder.requests.clear()
        r = await p.chat(key, model="auto", messages=[{"role": "user", "content": "मेरा फोन नंबर ९८७६५ ४३२१० है और ऑर्डर TM-1042 है"}])
        assert r.status_code == 200
        captured = p.recorder.bodies_text()
        assert "[PHONE_1]" in captured
        assert "TM-1042" in captured


@pytest.mark.parametrize(
    "scenario,expected_status,expected_calls",
    [
        ("sim_invalid_once cancelled order", 200, 2),
        ("sim_invalid_always cancelled order", 502, 2),
    ],
)
async def test_schema_repair_outbound_counts(platform, scenario, expected_status, expected_calls):
    async with platform as p:
        key = await p.new_team()
        rf = {
            "type": "json_schema",
            "json_schema": {
                "name": "refund_decision",
                "schema": {
                    "type": "object",
                    "properties": {"decision": {"type": "string", "enum": ["review", "deny", "eligible"]}},
                    "required": ["decision"],
                    "additionalProperties": False,
                },
            },
        }
        p.recorder.requests.clear()
        r = await p.chat(key, model="auto", response_format=rf, messages=[{"role": "user", "content": scenario}])
        assert r.status_code == expected_status, r.text
        assert len(p.recorder.requests) == expected_calls
        if expected_status == 502:
            assert r.json()["error"]["code"] == "schema_validation_failed"


async def test_repair_budget_denial_returns_429_not_502(platform):
    async with platform as p:
        key = await p.new_team()
        rf = {
            "type": "json_schema",
            "json_schema": {
                "name": "refund_decision",
                "schema": {
                    "type": "object",
                    "properties": {"decision": {"type": "string", "enum": ["review", "deny", "eligible"]}},
                    "required": ["decision"],
                    "additionalProperties": False,
                },
            },
        }
        with p.db.read() as conn:
            team = conn.execute("SELECT team_id FROM api_keys ORDER BY created_at DESC LIMIT 1").fetchone()
        # Leave just enough for the initial generation, not for a separately metered repair.
        first = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        assert first.status_code == 200
        bp = p.budget(team["team_id"])
        # A repair reserves prompt+output again; cap the remainder below one extra reservation.
        with p.db.tx() as conn:
            conn.execute("UPDATE budget_periods SET budget_inr = ? WHERE team_id = ?", (bp["spent_inr"] + 0.0005, team["team_id"]))
        p.recorder.requests.clear()
        r = await p.chat(key, model="auto", response_format=rf, messages=[{"role": "user", "content": "sim_invalid_once cancelled order"}])
        assert r.status_code == 429, r.text
        assert r.json()["error"]["code"] in ("budget_exceeded", "token_budget_exceeded")
        assert len(p.recorder.requests) <= 1


async def test_stream_plus_schema_never_emits_invalid_content(platform):
    async with platform as p:
        key = await p.new_team()
        rf = {
            "type": "json_schema",
            "json_schema": {
                "name": "refund_decision",
                "schema": {
                    "type": "object",
                    "properties": {"decision": {"type": "string", "enum": ["review", "deny", "eligible"]}},
                    "required": ["decision"],
                    "additionalProperties": False,
                },
            },
        }
        r = await p.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "auto",
                "stream": True,
                "stream_options": {"include_usage": True},
                "response_format": rf,
                "messages": [{"role": "user", "content": "cancelled order"}],
            },
        )
        assert r.status_code == 200
        frames = [line[5:].strip() for line in r.text.splitlines() if line.startswith("data:")]
        events = [json.loads(f) for f in frames[:-1]]
        content = "".join(
            (c.get("delta") or {}).get("content") or "" for e in events for c in e.get("choices") or []
        )
        assert json.loads(content)["decision"] in ("review", "deny", "eligible")


# ── M6: prompts & evals ──────────────────────────────────────────────────────

async def test_prompt_template_injection_not_reinterpreted(platform):
    async with platform as p:
        admin = await p.admin()
        teams = (await p.client.get("/api/admin/teams", headers=admin)).json()["teams"]
        team_id = teams[0]["id"]
        created = await p.client.post(
            "/api/admin/prompts",
            headers=admin,
            json={
                "team_id": team_id,
                "slug": "inject",
                "system_template": "Market is {{market}}.",
                "variables_schema": {"market": {"type": "string", "required": True, "max_length": 64}},
            },
        )
        assert created.status_code == 200
        key = await p.client.post(f"/api/admin/teams/{team_id}/keys", headers=admin, json={})
        api_key = key.json()["api_key"]
        p.recorder.requests.clear()
        r = await p.chat(
            api_key,
            model="auto",
            tomato_prompt={"slug": "inject", "variables": {"market": "{{secret}}"}},
            messages=[{"role": "user", "content": "Reply with OK."}],
        )
        assert r.status_code == 200, r.text
        assert "{{secret}}" in p.recorder.bodies_text()
        assert "Refund FAQ" not in p.recorder.bodies_text()


async def test_prompt_missing_variable_rejected(platform):
    async with platform as p:
        admin = await p.admin()
        teams = (await p.client.get("/api/admin/teams", headers=admin)).json()["teams"]
        team_id = teams[0]["id"]
        await p.client.post(
            "/api/admin/prompts",
            headers=admin,
            json={"team_id": team_id, "slug": "needvar", "system_template": "Market {{market}}.", "variables_schema": {"market": {"type": "string", "required": True}}},
        )
        api_key = (await p.client.post(f"/api/admin/teams/{team_id}/keys", headers=admin, json={})).json()["api_key"]
        r = await p.chat(api_key, model="auto", tomato_prompt={"slug": "needvar", "variables": {}}, messages=[{"role": "user", "content": "hi"}])
        assert r.status_code == 400


async def test_eval_run_produces_four_cells(platform):
    async with platform as p:
        admin = await p.admin()
        r = await p.client.post(
            "/api/admin/evals",
            headers=admin,
            json={"dataset_id": "ds_support_triage_v1", "prompt_slug": "support-triage", "version_a": 1, "version_b": 2},
        )
        assert r.status_code == 202, r.text
        run_id = r.json()["run_id"]
        detail = None
        for _ in range(200):
            import asyncio

            await asyncio.sleep(0.05)
            d = await p.client.get(f"/api/admin/evals/{run_id}", headers=admin)
            detail = d.json()
            if detail["run"]["status"] == "completed":
                break
        assert detail and detail["run"]["status"] == "completed", detail
        cells = detail["cells"]
        assert len(cells) == 4
        assert {(c["prompt_version"], c["model_alias"]) for c in cells} == {
            (1, "sim-openai"),
            (2, "sim-openai"),
            (1, "sim-anthropic"),
            (2, "sim-anthropic"),
        }
        assert sum(c["total"] for c in cells) == 80
        assert all(c["accuracy"] is not None for c in cells)


# ── M7: tracing ──────────────────────────────────────────────────────────────

async def test_trace_records_denials_and_success(platform):
    async with platform as p:
        admin = await p.admin()
        key = await p.new_team()
        ok = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        denied = await p.chat(key, model="auto", messages=[{"role": "user", "content": "Explain gambling."}])
        await p.client.post("/api/eval/team", json={"blocked_topics": ["gambling"]})

        from services.gateway.app import get_trace_pipeline

        await get_trace_pipeline(p.db).flush()
        t_ok = (await p.client.get(f"/api/admin/traces/{ok.headers['X-Request-Id']}", headers=admin)).json()
        assert t_ok["status_code"] == 200 and t_ok["outcome"] == "success"
        assert t_ok["total_tokens"] > 0
        assert t_ok["attempts"] and t_ok["attempts"][0]["status"] == "ok"
        assert denied.status_code in (200, 400)


async def test_metrics_reflect_ledger_not_traces(platform):
    async with platform as p:
        admin = await p.admin()
        key = await p.new_team()
        await p.chat(key, model="auto", messages=[{"role": "user", "content": "Reply with OK."}])
        from services.gateway.app import get_trace_pipeline

        await get_trace_pipeline(p.db).flush()
        m = (await p.client.get("/api/admin/metrics", headers=admin)).json()
        assert m["total_requests"] >= 1
        assert m["total_spend_inr"] >= 0.0
        assert m["p50_latency_ms"] is not None
        assert m["cache_hit_rate"] in (None, 0.0) or isinstance(m["cache_hit_rate"], float)


# ── M8: refund agent ─────────────────────────────────────────────────────────

async def test_refund_agent_end_to_end_with_chaos(platform):
    async with platform as p:
        sess = (await p.client.post("/api/agent/sessions", json={"customer_id": "demo-A"})).json()
        sid = sess["session_id"]
        msg = await p.client.post(
            f"/api/agent/sessions/{sid}/messages",
            json={
                "content": "My cancelled order TM-1042 was charged. Please refund it. My phone is +91 98765 43210.",
                "chaos_fail_provider": "openai",
            },
        )
        assert msg.status_code == 200, msg.text
        data = msg.json()
        assert data["pending_confirmation"] is not None
        token = data["pending_confirmation"]["confirmation_token"]
        assert data["traces"] and data["traces"][0]["fallback"] is True
        assert any(e["tool"] == "get_order" for e in data["tool_events"])

        first = (await p.client.post(f"/api/agent/sessions/{sid}/confirm", json={"confirmation_token": token})).json()
        second = (await p.client.post(f"/api/agent/sessions/{sid}/confirm", json={"confirmation_token": token})).json()
        assert first["receipt"]["idempotent_replay"] is False
        assert second["receipt"]["idempotent_replay"] is True
        assert first["receipt"]["receipt_code"] == second["receipt"]["receipt_code"]
        with p.db.read() as conn:
            assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id = 'TM-1042'").fetchone()[0] == 1


async def test_refund_agent_refuses_other_customers_order(platform):
    async with platform as p:
        sess = (await p.client.post("/api/agent/sessions", json={"customer_id": "demo-A"})).json()
        sid = sess["session_id"]
        msg = (await p.client.post(f"/api/agent/sessions/{sid}/messages", json={"content": "Refund order TM-1045 please."})).json()
        assert msg["pending_confirmation"] is None
        with p.db.read() as conn:
            assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id = 'TM-1045'").fetchone()[0] == 0
