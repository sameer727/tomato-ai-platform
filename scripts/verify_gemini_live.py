"""Live single-provider verification for Google Gemini (OpenAI-compatible endpoint).

Reads GEMINI_API_KEY and GEMINI_BASE_URL from environment/.env. NEVER prints or stores
the API key. Saves sanitized verification evidence to artifacts/live/providers/gemini_live.json.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(override=True)

from packages.contracts.config import ModelCatalogEntry, ModelPricing, Settings
from services.gateway.providers import call_provider_non_stream, stream_provider_events


def _redact(s: str, secret: str) -> str:
    return s.replace(secret, "[REDACTED]") if secret else s


async def _verify_model(client: httpx.AsyncClient, settings: Settings, model_id: str) -> dict[str, Any]:
    entry = ModelCatalogEntry(
        alias="gemini-live-test",
        provider="gemini",
        upstream_id=model_id,
        mode="live",
        supports_streaming=True,
        supports_tools=True,
        supports_json_schema=True,
        pricing_per_million=ModelPricing(input=0.0, cached_input=0.0, output=0.0),
        chat_reasoning_effort="none",
        source_url="https://ai.google.dev/gemini-api/docs/openai",
        effective_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    )
    res: dict[str, Any] = {"model_id": model_id, "checks": {}}

    # 1. Basic chat completion
    t0 = time.monotonic()
    try:
        comp = await call_provider_non_stream(
            client, settings, entry,
            messages=[{"role": "system", "content": "Reply tersely."}, {"role": "user", "content": "Reply with the single word OK."}],
            max_tokens=32, timeout_seconds=45.0,
        )
        res["checks"]["chat_completion"] = {
            "status": "PASS" if comp.content else "FAIL",
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "content_preview": (comp.content or "")[:60],
            "usage": comp.usage.to_openai(),
            "finish_reason": comp.finish_reason,
            "request_id": comp.id,
        }
    except Exception as exc:
        res["checks"]["chat_completion"] = {"status": "FAIL", "error": _redact(f"{type(exc).__name__}: {exc}", settings.gemini_api_key)[:200]}
        return res

    # 2. Streaming SSE with include_usage
    t0 = time.monotonic()
    try:
        chunks = 0
        text_parts: list[str] = []
        usage_seen = None
        async for evt in stream_provider_events(
            client, settings, entry,
            request_id="req_gem_stream",
            messages=[{"role": "user", "content": "Count from 1 to 3 separated by spaces."}],
            max_tokens=64, timeout_seconds=30.0,
        ):
            if "_usage" in evt:
                usage_seen = evt["_usage"].to_openai()
                continue
            chunks += 1
            ch = (evt.get("choices") or [{}])[0]
            delta = ch.get("delta") or {}
            if delta.get("content"):
                text_parts.append(delta["content"])
        joined = "".join(text_parts).strip()
        res["checks"]["sse_streaming"] = {
            "status": "PASS" if chunks > 0 and joined else "FAIL",
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "chunks": chunks,
            "content_preview": joined[:80],
            "usage": usage_seen,
        }
    except Exception as exc:
        res["checks"]["sse_streaming"] = {"status": "FAIL", "error": _redact(f"{type(exc).__name__}: {exc}", settings.gemini_api_key)[:200]}

    # 3. Tool calling + multi-turn tool response
    tools = [{
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Look up a mock order status.",
            "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
        },
    }]
    t0 = time.monotonic()
    try:
        tc_comp = await call_provider_non_stream(
            client, settings, entry,
            messages=[{"role": "user", "content": "Check delivery status of order TM-1042."}],
            tools=tools,
            tool_choice={"type": "function", "function": {"name": "get_order"}},
            max_tokens=128, timeout_seconds=30.0,
        )
        tcs = tc_comp.tool_calls or []
        ok_tc = bool(tcs) and tcs[0]["function"]["name"] == "get_order" and "TM-1042" in tcs[0]["function"]["arguments"]
        res["checks"]["tool_calling"] = {
            "status": "PASS" if ok_tc else "FAIL",
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "tool_name": tcs[0]["function"]["name"] if tcs else None,
            "tool_args": tcs[0]["function"]["arguments"] if tcs else None,
            "usage": tc_comp.usage.to_openai(),
        }
        if ok_tc:
            t1 = time.monotonic()
            follow = await call_provider_non_stream(
                client, settings, entry,
                messages=[
                    {"role": "user", "content": "Check delivery status of order TM-1042."},
                    {"role": "assistant", "content": None, "tool_calls": tcs},
                    {"role": "tool", "tool_call_id": tcs[0]["id"], "content": json.dumps({"order_id": "TM-1042", "delivery_status": "undelivered", "order_status": "cancelled"})},
                ],
                tools=tools,
                max_tokens=128, timeout_seconds=30.0,
            )
            res["checks"]["multi_turn_tool"] = {
                "status": "PASS" if follow.content else "FAIL",
                "latency_ms": round((time.monotonic() - t1) * 1000, 1),
                "content_preview": (follow.content or "")[:120],
                "usage": follow.usage.to_openai(),
            }
    except Exception as exc:
        res["checks"]["tool_calling"] = {"status": "FAIL", "error": _redact(f"{type(exc).__name__}: {exc}", settings.gemini_api_key)[:200]}

    # 4. Structured JSON schema output
    t0 = time.monotonic()
    try:
        rf = {
            "type": "json_schema",
            "json_schema": {
                "name": "refund_decision",
                "schema": {
                    "type": "object",
                    "properties": {"decision": {"type": "string", "enum": ["eligible", "deny", "review"]}},
                    "required": ["decision"],
                    "additionalProperties": False,
                },
            },
        }
        js_comp = await call_provider_non_stream(
            client, settings, entry,
            messages=[{"role": "user", "content": "Order TM-1042 was paid, cancelled, and undelivered. Output the refund decision JSON."}],
            response_format=rf,
            max_tokens=64, timeout_seconds=30.0,
        )
        parsed = json.loads(js_comp.content or "{}")
        ok_js = parsed.get("decision") in ("eligible", "deny", "review")
        res["checks"]["structured_json_schema"] = {
            "status": "PASS" if ok_js else "FAIL",
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "parsed": parsed,
            "usage": js_comp.usage.to_openai(),
        }
    except Exception as exc:
        res["checks"]["structured_json_schema"] = {"status": "FAIL", "error": _redact(f"{type(exc).__name__}: {exc}", settings.gemini_api_key)[:200]}

    return res


async def main() -> int:
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY missing", file=sys.stderr)
        return 1
    settings = Settings(
        provider_mode="live",
        gemini_api_key=key,
        gemini_base_url=os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
    )
    candidates = ["gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-3.5-flash-lite"]
    probe_results: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None

    async with httpx.AsyncClient() as client:
        for mid in candidates:
            t0 = time.monotonic()
            try:
                r = await client.post(
                    f"{settings.gemini_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": mid, "messages": [{"role": "user", "content": "Reply OK."}], "max_tokens": 16, "reasoning_effort": "none"},
                    timeout=30.0,
                )
                dt = round((time.monotonic() - t0) * 1000, 1)
                detail = None if r.status_code == 200 else _redact(r.text, key)[:180]
                probe_results.append({"model_id": mid, "http_status": r.status_code, "latency_ms": dt, "detail": detail})
                print(f"probe {mid}: HTTP {r.status_code} ({dt}ms) {detail or ''}")
                if r.status_code == 200 and chosen is None:
                    chosen = await _verify_model(client, settings, mid)
                    if all(c.get("status") == "PASS" for c in chosen["checks"].values()):
                        break
            except Exception as exc:
                dt = round((time.monotonic() - t0) * 1000, 1)
                probe_results.append({"model_id": mid, "http_status": None, "error": type(exc).__name__, "latency_ms": dt})
                print(f"probe {mid}: ERR {type(exc).__name__} ({dt}ms)")

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "provider": "gemini",
        "endpoint": settings.gemini_base_url,
        "billing_tier": "unpaid_free_tier",
        "actual_billed_cost_inr": 0.0,
        "probe_results": probe_results,
        "verified_model": chosen,
        "two_provider_status": "PENDING_SECOND_PROVIDER_KEY",
    }
    out = ROOT / "artifacts" / "live" / "providers" / "gemini_live.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if chosen and all(c.get("status") == "PASS" for c in chosen["checks"].values()) else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
