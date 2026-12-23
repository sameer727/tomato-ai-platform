"""Live provider suite (explicitly enabled). Never runs in ordinary CI.

Run with real credentials in .env and:

    python -m pytest tests/test_live_providers.py -m live -v

Every test is skipped unless PROVIDER_MODE=live and both provider keys are present, so a
skipped live job is visibly skipped rather than silently passing.
"""
from __future__ import annotations

import os

import httpx
import pytest

pytestmark = pytest.mark.live

BASE_URL = os.getenv("LIVE_BASE_URL", "http://127.0.0.1:8080")


def _live_providers() -> list[str]:
    names: list[str] = []
    for env, name in (
        ("OPENAI_API_KEY", "openai"),
        ("ANTHROPIC_API_KEY", "anthropic"),
        ("GEMINI_API_KEY", "gemini"),
        ("GROQ_API_KEY", "groq"),
        ("CEREBRAS_API_KEY", "cerebras"),
        ("FREEPI_API_KEY", "freepi"),
    ):
        if os.getenv(env):
            names.append(name)
    return names


def _live_ready() -> tuple[bool, str]:
    if os.getenv("PROVIDER_MODE", "simulator") != "live":
        return False, "PROVIDER_MODE is not live"
    if len(_live_providers()) < 2:
        return False, "Fewer than 2 independent provider API keys set (e.g. OPENAI_API_KEY+ANTHROPIC_API_KEY or GEMINI_API_KEY+GROQ_API_KEY)"
    try:
        httpx.get(f"{BASE_URL}/health/live", timeout=3.0).raise_for_status()
    except Exception as exc:
        return False, f"gateway not reachable at {BASE_URL}: {exc.__class__.__name__}"
    return True, ""


@pytest.fixture(scope="module")
def live_client():
    ready, why = _live_ready()
    if not ready:
        pytest.skip(f"live suite not enabled: {why}")
    with httpx.Client(base_url=BASE_URL, timeout=120.0) as c:
        yield c


def _team(c: httpx.Client, **opts) -> str:
    r = c.post("/api/eval/team", json=opts)
    r.raise_for_status()
    return r.json()["api_key"]


def test_live_provider_inventory(live_client):
    r = live_client.get("/api/eval/providers")
    assert r.status_code == 200
    assert len(r.json()["providers"]) >= 2
    ready = live_client.get("/health/ready").json()
    assert ready["provider_mode"] == "live"
    assert isinstance(ready["disclosure"]["independent_provider_redundancy"], bool)
    assert "shared_upstream_account" in ready["disclosure"]


@pytest.mark.parametrize("provider", _live_providers() or ["openai", "anthropic"])
def test_live_single_provider_non_stream(live_client, provider):
    key = _team(live_client, budget_inr=5)
    r = live_client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={_other(provider)}"},
        json={"model": "auto", "max_tokens": 32, "messages": [{"role": "user", "content": "Reply with the single word OK."}]},
    )
    assert r.status_code == 200, r.text
    assert r.headers["x-tomato-provider"] == provider
    assert r.json()["choices"][0]["message"]["content"]
    assert r.json()["usage"]["total_tokens"] > 0


@pytest.mark.parametrize("provider", _live_providers() or ["openai", "anthropic"])
def test_live_single_provider_stream(live_client, provider):
    key = _team(live_client, budget_inr=5)
    with live_client.stream(
        "POST",
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={_other(provider)}"},
        json={
            "model": "auto",
            "max_tokens": 32,
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "Count from 1 to 3."}],
        },
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["x-tomato-provider"] == provider
        frames = [ln[5:].strip() for ln in resp.iter_lines() if ln.startswith("data:")]
    assert frames[-1] == "[DONE]"


@pytest.mark.parametrize("provider", _live_providers() or ["openai", "anthropic"])
def test_live_tool_round_trip(live_client, provider):
    key = _team(live_client, budget_inr=5)
    tools = [{
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Look up a mock order belonging to the caller.",
            "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
        },
    }]
    r = live_client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={_other(provider)}"},
        json={
            "model": "auto",
            "max_tokens": 128,
            "messages": [{"role": "user", "content": "Check the delivery status of order TM-1042."}],
            "tools": tools,
            "tool_choice": {"type": "function", "function": {"name": "get_order"}},
        },
    )
    assert r.status_code == 200, r.text
    msg = r.json()["choices"][0]["message"]
    assert msg["tool_calls"], r.text
    assert msg["tool_calls"][0]["function"]["name"] == "get_order"
    import json as _json

    assert "TM-1042" in _json.loads(msg["tool_calls"][0]["function"]["arguments"])["order_id"]


def test_live_failover_both_directions(live_client):
    key = _team(live_client, budget_inr=5)
    names = live_client.get("/api/eval/providers").json()["providers"]
    for target in names:
        r = live_client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={target}"},
            json={"model": "auto", "max_tokens": 32, "messages": [{"role": "user", "content": "Reply with OK."}]},
        )
        assert r.status_code == 200, r.text
        assert r.headers["x-tomato-provider"] != target


def _other(provider: str) -> str:
    provs = _live_providers() or ["openai", "anthropic"]
    others = [p for p in provs if p != provider]
    return others[0] if others else ("anthropic" if provider == "openai" else "openai")


def test_live_token_accounting_matches_provider_usage(live_client):
    """A real JSON completion must settle provider-reported usage into the ledger."""
    key = _team(live_client, budget_inr=5)
    r = live_client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "auto", "max_tokens": 32, "messages": [{"role": "user", "content": "Reply with OK."}]},
    )
    assert r.status_code == 200, r.text
    usage = r.json()["usage"]
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
    assert usage["total_tokens"] > 0
    ready = live_client.get("/health/ready").json()
    assert ready["provider_mode"] == "live"
    assert ready["disclosure"]["independent_provider_redundancy"] is True


def test_live_two_model_evaluation_matrix(live_client):
    """Prepare a real 2x2 eval only when both official providers are reachable."""
    admin_login = live_client.post("/api/admin/auth/login", json={"password": os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "tomato-admin-local")})
    assert admin_login.status_code == 200, admin_login.text
    headers = {"Authorization": f"Bearer {admin_login.json()['token']}"}
    meta = live_client.get("/api/admin/meta").json()
    live_models = [m["alias"] for m in meta.get("models", []) if m.get("mode") == "live"]
    assert len(live_models) >= 2, "live catalog must contain two independent provider models"
    created = live_client.post(
        "/api/admin/evals",
        headers=headers,
        json={
            "dataset_id": "ds_support_triage_v1",
            "prompt_slug": "support-triage",
            "version_a": 1,
            "version_b": 2,
            "model_a": live_models[0],
            "model_b": live_models[1],
            "team_id": "team_40",
        },
    )
    assert created.status_code == 202, created.text
    run_id = created.json()["run_id"]
    import time

    final = None
    for _ in range(240):
        time.sleep(2)
        detail = live_client.get(f"/api/admin/evals/{run_id}", headers=headers).json()
        final = detail
        if detail["run"]["status"] in ("completed", "failed"):
            break
    assert final and final["run"]["status"] == "completed", final
    cells = {(c["prompt_version"], c["model_alias"]): c for c in final["cells"]}
    assert len(cells) == 4, "expected all four prompt-version x model cells"
