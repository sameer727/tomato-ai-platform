"""Real-network integration tests: two Uvicorn processes, no ASGI shortcuts.

Boots the deterministic provider simulator and the single-origin edge server as real
HTTP servers on loopback, then verifies the public contract, streaming, tools, chaos,
PII redaction, budgets and rate limits over actual sockets.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_live(url: str, timeout: float = 45.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"server did not become live: {url}")


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("server")
    sim_port = _free_port()
    edge_port = _free_port()
    env = {
        **os.environ,
        "APP_ENV": "test",
        "PROVIDER_MODE": "simulator",
        "TOMATO_EVAL_HOOKS": "true",
        "STORAGE_BACKEND": "sqlite",
        "SQLITE_PATH": str(tmp / "server.db"),
        "REDIS_BACKEND": "memory",
        "EMBEDDING_BACKEND": "hash-384-fallback",
        "SIMULATOR_BASE_URL": f"http://127.0.0.1:{sim_port}",
        "INTERNAL_GATEWAY_URL": f"http://127.0.0.1:{edge_port}/v1",
        "KEY_HASH_PEPPER": "server-pepper",
        "ADMIN_SESSION_SECRET": "server-admin-secret",
        "ADMIN_BOOTSTRAP_PASSWORD": "server-admin",
    }
    sim = subprocess.Popen(
        [PY, "-m", "uvicorn", "services.simulator.app:app", "--host", "127.0.0.1", "--port", str(sim_port), "--log-level", "warning"],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    edge = subprocess.Popen(
        [PY, "-m", "uvicorn", "services.edge.app:app", "--host", "127.0.0.1", "--port", str(edge_port), "--log-level", "warning"],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        _wait_live(f"http://127.0.0.1:{sim_port}/health/live")
        _wait_live(f"http://127.0.0.1:{edge_port}/health/live")
        _wait_live(f"http://127.0.0.1:{edge_port}/api/eval/providers")
        yield f"http://127.0.0.1:{edge_port}"
    finally:
        for proc in (edge, sim):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if edge.returncode not in (0, 1, -15, None) and edge.stdout:
            sys.stderr.write(edge.stdout.read().decode("utf-8", "replace")[-2000:])


def test_real_server_public_contract(live_server):
    base = live_server
    with httpx.Client(base_url=base, timeout=60.0) as c:
        providers = c.get("/api/eval/providers")
        assert providers.status_code == 200
        assert providers.json() == {"providers": ["openai", "anthropic"]}

        team = c.post("/api/eval/team", json={"rpm": 30, "budget_inr": 25.5, "blocked_topics": ["gambling"]})
        assert team.status_code == 200 and set(team.json()) == {"api_key"}
        key = team.json()["api_key"]
        assert team.headers["cache-control"] == "no-store"

        anon = c.post("/v1/chat/completions", json={"model": "auto", "messages": [{"role": "user", "content": "Reply with OK."}]})
        assert anon.status_code == 401

        ok = c.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": "auto", "messages": [{"role": "user", "content": "Reply with OK."}]},
        )
        assert ok.status_code == 200
        assert ok.json()["object"] == "chat.completion"
        assert ok.headers["x-request-id"].startswith("req_")
        assert ok.headers["x-tomato-provider"] in ("openai", "anthropic")

        blocked = c.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": "auto", "messages": [{"role": "user", "content": "Explain gambling."}]},
        )
        assert blocked.status_code == 400 and blocked.json()["error"]["code"] == "topic_blocked"


def test_real_server_stream_and_tools(live_server):
    base = live_server
    with httpx.Client(base_url=base, timeout=60.0) as c:
        key = c.post("/api/eval/team", json={}).json()["api_key"]
        tools = [{
            "type": "function",
            "function": {
                "name": "get_order",
                "description": "Look up a mock order.",
                "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
            },
        }]
        with c.stream(
            "POST",
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "unknown-model-123",
                "stream": True,
                "stream_options": {"include_usage": True},
                "messages": [{"role": "user", "content": "Check delivery status of order TM-1042."}],
                "tools": tools,
                "tool_choice": {"type": "function", "function": {"name": "get_order"}},
            },
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            frames = [line[5:].strip() for line in resp.iter_lines() if line.startswith("data:")]
        assert frames[-1] == "[DONE]"
        events = [json.loads(f) for f in frames[:-1]]
        args = ""
        for e in events:
            for ch in e.get("choices") or []:
                for tc in (ch.get("delta") or {}).get("tool_calls") or []:
                    args += (tc.get("function") or {}).get("arguments") or ""
        assert json.loads(args) == {"order_id": "TM-1042"}
        assert events[-1]["choices"] == [] and events[-1]["usage"]["total_tokens"] > 0


def test_real_server_chaos_both_directions(live_server):
    base = live_server
    with httpx.Client(base_url=base, timeout=60.0) as c:
        key = c.post("/api/eval/team", json={"rpm": 100, "budget_inr": 50}).json()["api_key"]
        for target in ("openai", "anthropic"):
            r = c.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={target}"},
                json={"model": "unrecognized-model-test", "messages": [{"role": "user", "content": "Give one short tip."}]},
            )
            assert r.status_code == 200, r.text
            assert r.headers["x-tomato-provider"] != target
            assert r.headers["x-tomato-cache"] == "bypass"


def test_real_server_budget_and_rpm(live_server):
    base = live_server
    with httpx.Client(base_url=base, timeout=60.0) as c:
        zero = c.post("/api/eval/team", json={"budget_inr": 0}).json()["api_key"]
        r = c.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {zero}"},
            json={"model": "auto", "messages": [{"role": "user", "content": "Reply with OK."}]},
        )
        assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exceeded"

        limited = c.post("/api/eval/team", json={"rpm": 1}).json()["api_key"]
        msg = {"model": "auto", "messages": [{"role": "user", "content": "Reply with OK."}]}
        assert c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {limited}"}, json=msg).status_code == 200
        second = c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {limited}"}, json=msg)
        assert second.status_code == 429 and second.json()["error"]["code"] == "rpm_exceeded"


def test_real_server_pii_and_ledger(live_server):
    base = live_server
    with httpx.Client(base_url=base, timeout=60.0) as c:
        key = c.post("/api/eval/team", json={}).json()["api_key"]
        r = c.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": "auto", "messages": [{"role": "user", "content": "Call +91 98765 43210 and email buyer+demo@example.test"}]},
        )
        assert r.status_code == 200
        admin = c.post("/api/admin/auth/login", json={"password": "server-admin"}).json()["token"]
        # Trace delivery is asynchronous by design; poll briefly for the sanitized row.
        trace = None
        deadline = time.time() + 8.0
        while time.time() < deadline:
            resp = c.get(f"/api/admin/traces/{r.headers['x-request-id']}", headers={"Authorization": f"Bearer {admin}"})
            if resp.status_code == 200:
                trace = resp.json()
                break
            time.sleep(0.1)
        assert trace is not None, "trace was not persisted asynchronously"
        assert trace["redactions"]["PHONE"] >= 1 and trace["redactions"]["EMAIL"] >= 1
        assert "98765" not in json.dumps(trace)
