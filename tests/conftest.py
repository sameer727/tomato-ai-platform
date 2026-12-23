"""Shared fixtures: full HTTP-level gateway harness over ASGI transport.

The gateway's outbound provider client is pointed at the deterministic simulator app
through a recording transport, so tests can assert on real outbound bodies, counts,
and that injected chaos never reaches an upstream.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecordingTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.requests: list[dict[str, Any]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        try:
            parsed = json.loads(body or b"{}")
        except Exception:
            parsed = {}
        self.requests.append(
            {
                "url": str(request.url),
                "headers": {k.lower(): v for k, v in request.headers.items()},
                "json": parsed,
                "raw": body.decode("utf-8", errors="replace"),
            }
        )
        new_request = httpx.Request(
            method=request.method,
            url=request.url,
            headers=request.headers,
            content=body,
        )
        return await self.inner.handle_async_request(new_request)

    def bodies_text(self) -> str:
        return "\n".join(r["raw"] for r in self.requests)


@pytest.fixture()
def platform(tmp_path, monkeypatch):
    """Fresh isolated platform: new SQLite file, simulator transport, edge app."""
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PROVIDER_MODE", "simulator")
    monkeypatch.setenv("TOMATO_EVAL_HOOKS", "true")
    monkeypatch.setenv("STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("REDIS_BACKEND", "memory")
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash-384-fallback")
    monkeypatch.setenv("CACHE_SIMILARITY_THRESHOLD", "0.93")
    monkeypatch.setenv("KEY_HASH_PEPPER", "test-pepper")
    monkeypatch.setenv("ADMIN_SESSION_SECRET", "test-admin-secret")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "test-admin")
    monkeypatch.setenv("SIMULATOR_BASE_URL", "http://sim.test")
    monkeypatch.setenv("SHADOW_ENABLED", "false")

    from packages.contracts.config import get_settings
    from packages.storage.db import get_db, reset_db_singleton

    get_settings.cache_clear()
    reset_db_singleton(None)
    db = get_db()

    from db.seed.seed import seed_all

    seed_all(db)

    import services.gateway.app as gw

    gw._http_client = None
    gw._trace_pipeline = None
    gw._rate_limiter = None
    gw._breaker.reset()

    from services.simulator.app import app as simulator_app

    recorder = RecordingTransport(httpx.ASGITransport(app=simulator_app))
    gw._http_client = httpx.AsyncClient(transport=recorder)

    from services.edge.app import create_edge_app

    app = create_edge_app()

    from services.internal_client import set_internal_transport

    set_internal_transport(app)

    class Harness:
        def __init__(self) -> None:
            self.db = db
            self.app = app
            self.recorder = recorder
            self.client: httpx.AsyncClient | None = None

        async def __aenter__(self) -> "Harness":
            self.client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://tomato.test",
                timeout=60.0,
            )
            gw.get_trace_pipeline(self.db).start()
            return self

        async def __aexit__(self, *exc: Any) -> None:
            assert self.client is not None
            await self.client.aclose()
            pipeline = gw.get_trace_pipeline(self.db)
            await pipeline.flush()
            await pipeline.stop()

        async def new_team(self, **opts: Any) -> str:
            assert self.client is not None
            r = await self.client.post("/api/eval/team", json=opts)
            assert r.status_code == 200, r.text
            return r.json()["api_key"]

        async def chat(self, key: str, **body: Any) -> httpx.Response:
            assert self.client is not None
            return await self.client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=body,
            )

        async def admin(self) -> dict[str, str]:
            assert self.client is not None
            r = await self.client.post("/api/admin/auth/login", json={"password": "test-admin"})
            assert r.status_code == 200, r.text
            return {"Authorization": f"Bearer {r.json()['token']}"}

        async def drain_traces(self) -> None:
            await gw.get_trace_pipeline(self.db).flush()

        def ledger_rows(self) -> list[dict[str, Any]]:
            with self.db.read() as conn:
                return [dict(r) for r in conn.execute("SELECT * FROM usage_ledger").fetchall()]

        def budget(self, team_id: str) -> dict[str, Any]:
            with self.db.read() as conn:
                row = conn.execute("SELECT * FROM budget_periods WHERE team_id = ?", (team_id,)).fetchone()
            return dict(row) if row else {}

    return Harness()


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"
