"""Internal service-to-service HTTP client for gateway calls.

Production: a normal network client to ``INTERNAL_GATEWAY_URL``.
Tests: an optional in-process ASGI transport can be injected so background services
(agent, eval worker) exercise the real gateway app without binding a socket. The
override is only ever set by tests; production never sets ``_ASGI_APP``.
"""
from __future__ import annotations

from typing import Any

import httpx

_ASGI_APP: Any | None = None


def set_internal_transport(app: Any | None) -> None:
    global _ASGI_APP
    _ASGI_APP = app


def internal_client(timeout: float = 60.0) -> httpx.AsyncClient:
    if _ASGI_APP is not None:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_ASGI_APP),
            base_url="http://internal.tomato",
            timeout=timeout,
        )
    return httpx.AsyncClient(timeout=timeout)
