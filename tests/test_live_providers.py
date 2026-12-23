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


def _live_ready() -> tuple[bool, str]:
    if os.getenv("PROVIDER_MODE", "simulator") != "live":
        return False, "PROVIDER_MODE is not live"
    if not os.getenv("OPENAI_API_KEY") or not os.getenv("ANTHROPIC_API_KEY"):
        return False, "OPENAI_API_KEY / ANTHROPIC_API_KEY missing"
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
    assert ready["disclosure"]["jointly_operated_account"] in (True, False)


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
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


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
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


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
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
    return "anthropic" if provider == "openai" else "openai"
