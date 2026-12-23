"""M8: Reference Refund Agent service.

Calls ONLY the Tomato Gateway (INTERNAL_GATEWAY_URL) using a scoped Tomato API key.
Holds ZERO upstream provider credentials.
Enforces customer ownership, server-side eligibility, explicit confirmation tokens,
and idempotent single-refund DB invariants.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from packages.contracts.config import get_settings
from packages.contracts.models import TomatoError
from packages.contracts.security import utc_now_iso
from packages.storage.db import TomatoDB, get_db

AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Look up a mock order belonging to the authenticated customer.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_refund_eligibility",
            "description": "Check deterministic server-side refund eligibility for an order.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_support_ticket",
            "description": "Escalate a delivered order for human review.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "reason": {"type": "string", "enum": ["delivered_review", "payment_dispute", "missing_item"]},
                },
                "required": ["order_id", "reason"],
                "additionalProperties": False,
            },
        },
    },
]

# In-memory demo session store (session_id -> {customer_id, messages, pending_confirmation, trace_ids})
_SESSIONS: dict[str, dict[str, Any]] = {}


def tool_get_order(db: TomatoDB, customer_id: str, order_id: str) -> dict[str, Any]:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id.upper(),)).fetchone()
    if row is None or str(row["customer_id"]) != customer_id:
        return {"found": False, "error": "Order not found or does not belong to this customer."}
    return {
        "found": True,
        "order_id": row["order_id"],
        "amount_inr": round(int(row["amount_paise"]) / 100.0, 2),
        "payment_status": row["payment_status"],
        "order_status": row["order_status"],
        "delivery_status": row["delivery_status"],
        "item_summary": row["item_summary"],
        "version": row["version"],
    }


def tool_check_eligibility(db: TomatoDB, customer_id: str, order_id: str) -> dict[str, Any]:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id.upper(),)).fetchone()
        if row is None or str(row["customer_id"]) != customer_id:
            return {"eligible": False, "reason": "unauthorized_or_not_found"}
        existing = conn.execute("SELECT * FROM refunds WHERE order_id = ?", (order_id.upper(),)).fetchone()
    if existing is not None:
        return {
            "eligible": False,
            "reason": "already_refunded",
            "receipt_code": existing["receipt_code"],
            "amount_inr": round(int(existing["amount_paise"]) / 100.0, 2),
        }
    if row["payment_status"] == "unpaid":
        return {"eligible": False, "reason": "unpaid_order"}
    if row["delivery_status"] == "delivered":
        return {"eligible": False, "reason": "delivered_requires_human_review"}
    if row["payment_status"] == "paid" and row["order_status"] == "cancelled" and row["delivery_status"] == "undelivered":
        return {
            "eligible": True,
            "reason": "paid_cancelled_undelivered",
            "order_id": row["order_id"],
            "amount_paise": int(row["amount_paise"]),
            "amount_inr": round(int(row["amount_paise"]) / 100.0, 2),
            "order_version": int(row["version"]),
        }
    return {"eligible": False, "reason": "requires_human_review"}


def create_confirmation(
    db: TomatoDB,
    *,
    session_id: str,
    customer_id: str,
    order_id: str,
    amount_paise: int,
    order_version: int,
    ttl_seconds: float = 300.0,
) -> str:
    token = f"cfm_{uuid.uuid4().hex[:14]}"
    with db.tx() as conn:
        conn.execute(
            """
            INSERT INTO confirmations
                (token, session_id, customer_id, order_id, amount_paise, order_version, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (token, session_id, customer_id, order_id.upper(), amount_paise, order_version, time.time() + ttl_seconds, utc_now_iso()),
        )
    return token


def execute_confirmed_refund(db: TomatoDB, *, token: str, session_id: str, customer_id: str) -> dict[str, Any]:
    """Atomic, idempotent server-side refund write.

    Rechecks ownership, expiry, eligibility, and prior refund uniqueness inside a single tx.
    """
    now = utc_now_iso()
    with db.tx() as conn:
        cfm = conn.execute("SELECT * FROM confirmations WHERE token = ?", (token,)).fetchone()
        if cfm is None:
            raise TomatoError(404, "invalid_confirmation", "Confirmation token not found.")
        if str(cfm["session_id"]) != session_id or str(cfm["customer_id"]) != customer_id:
            raise TomatoError(403, "access_denied", "Confirmation token does not match this session or customer.")
        if float(cfm["expires_at"]) < time.time():
            raise TomatoError(400, "confirmation_expired", "Confirmation token has expired.")

        order_id = str(cfm["order_id"])
        existing_refund = conn.execute("SELECT * FROM refunds WHERE order_id = ?", (order_id,)).fetchone()
        if existing_refund is not None:
            return {
                "status": "already_refunded",
                "idempotent_replay": True,
                "order_id": order_id,
                "amount_inr": round(int(existing_refund["amount_paise"]) / 100.0, 2),
                "receipt_code": existing_refund["receipt_code"],
            }

        order = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if order is None or str(order["customer_id"]) != customer_id:
            raise TomatoError(403, "access_denied", "Order ownership check failed.")
        if order["payment_status"] != "paid" or order["order_status"] != "cancelled" or order["delivery_status"] != "undelivered":
            raise TomatoError(400, "not_eligible", "Order is no longer eligible for automatic refund.")

        amount_paise = int(order["amount_paise"])
        receipt_code = f"RCPT-{order_id}-{uuid.uuid4().hex[:6].upper()}"
        idem_key = f"idem_{order_id}_{customer_id}"
        ref_id = f"ref_{uuid.uuid4().hex[:10]}"

        conn.execute(
            """
            INSERT INTO refunds (id, order_id, customer_id, amount_paise, idempotency_key, status, receipt_code, created_at)
            VALUES (?, ?, ?, ?, ?, 'completed', ?, ?)
            """,
            (ref_id, order_id, customer_id, amount_paise, idem_key, receipt_code, now),
        )
        conn.execute(
            "UPDATE orders SET payment_status = 'refunded', version = version + 1, updated_at = ? WHERE order_id = ?",
            (now, order_id),
        )
        conn.execute(
            "UPDATE confirmations SET consumed_at = ? WHERE token = ?",
            (now, token),
        )
        return {
            "status": "completed",
            "idempotent_replay": False,
            "order_id": order_id,
            "amount_inr": round(amount_paise / 100.0, 2),
            "receipt_code": receipt_code,
        }


def _get_or_provision_agent_key(db: TomatoDB) -> str:
    settings = get_settings()
    if settings.agent_gateway_key:
        return settings.agent_gateway_key
    from packages.contracts.security import generate_api_key, hash_api_key
    plaintext, lookup, masked = generate_api_key("tmt")
    digest = hash_api_key(plaintext, settings.key_hash_pepper)
    with db.tx() as conn:
        conn.execute(
            """
            INSERT INTO api_keys (id, team_id, lookup_id, key_digest, masked_prefix, name, rpm_limit, scopes_json, created_at)
            VALUES (?, 'team_39', ?, ?, ?, 'refund-agent-runtime', 600, '["chat"]', ?)
            """,
            (f"key_agt_{uuid.uuid4().hex[:8]}", lookup, digest, masked, utc_now_iso()),
        )
    settings.agent_gateway_key = plaintext
    return plaintext


def create_agent_app() -> FastAPI:
    app = FastAPI(title="Tomato Refund Agent", version="1.0.0")

    @app.exception_handler(TomatoError)
    async def err_handler(_req: Request, exc: TomatoError):
        return exc.to_response()

    @app.get("/health/live")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "refund_agent"}

    @app.get("/api/agent/orders")
    async def list_orders(customer_id: str = "demo-A"):
        db = get_db()
        with db.read() as conn:
            rows = conn.execute("SELECT * FROM orders WHERE customer_id = ? ORDER BY order_id ASC", (customer_id,)).fetchall()
            refs = {
                str(r["order_id"]): dict(r)
                for r in conn.execute("SELECT * FROM refunds WHERE customer_id = ?", (customer_id,)).fetchall()
            }
        out = []
        for r in rows:
            d = dict(r)
            d["amount_inr"] = round(int(d["amount_paise"]) / 100.0, 2)
            d["refund"] = refs.get(str(r["order_id"]))
            out.append(d)
        return {"orders": out}

    @app.post("/api/agent/sessions")
    async def create_session(request: Request):
        body = await request.json() if await request.body() else {}
        customer_id = str(body.get("customer_id", "demo-A"))
        if customer_id not in ("demo-A", "demo-B"):
            raise TomatoError(400, "invalid_request", "customer_id must be demo-A or demo-B.")
        session_id = f"sess_{uuid.uuid4().hex[:12]}"
        _SESSIONS[session_id] = {
            "session_id": session_id,
            "customer_id": customer_id,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a Tomato AI refund support agent. Always call get_order and check_refund_eligibility before discussing refunds. Never invent a refund receipt.",
                }
            ],
            "trace_ids": [],
            "pending_confirmation": None,
            "created_at": utc_now_iso(),
        }
        return {"session_id": session_id, "customer_id": customer_id}

    @app.post("/api/agent/sessions/{session_id}/messages")
    async def send_message(session_id: str, request: Request):
        sess = _SESSIONS.get(session_id)
        if sess is None:
            raise TomatoError(404, "not_found", "Session not found.")
        body = await request.json()
        text = str(body.get("content", "")).strip()
        chaos = body.get("chaos_fail_provider")
        if not text:
            raise TomatoError(400, "invalid_request", "Message content is required.")

        db = get_db()
        settings = get_settings()
        agent_key = _get_or_provision_agent_key(db)
        gw_url = f"{settings.internal_gateway_url.rstrip('/')}/chat/completions"
        sess["messages"].append({"role": "user", "content": text})

        tool_events: list[dict[str, Any]] = []
        turn_traces: list[dict[str, Any]] = []
        pending_confirmation: dict[str, Any] | None = None
        final_reply = ""

        import httpx
        from services.internal_client import internal_client

        async with internal_client(timeout=60.0) as client:
            for turn in range(6):
                headers = {
                    "Authorization": f"Bearer {agent_key}",
                    "X-Tomato-Session-Id": session_id,
                    "X-Tomato-Route": "default",
                }
                if chaos and turn == 0:
                    headers["X-Tomato-Chaos"] = f"fail-provider={chaos}"

                try:
                    resp = await client.post(
                        gw_url,
                        headers=headers,
                        json={
                            "model": "auto",
                            "messages": sess["messages"],
                            "tools": AGENT_TOOLS,
                            "tool_choice": "auto",
                        },
                    )
                except httpx.TimeoutException as exc:
                    raise TomatoError(504, "gateway_timeout", "Gateway timed out during agent turn.", error_type="server_error") from exc
                except httpx.HTTPError as exc:
                    raise TomatoError(503, "gateway_unavailable", "Gateway unreachable during agent turn.", error_type="server_error") from exc
                req_id = resp.headers.get("X-Request-Id")
                provider = resp.headers.get("X-Tomato-Provider")
                fallback = resp.headers.get("X-Tomato-Fallback") == "true"
                if req_id:
                    sess["trace_ids"].append(req_id)
                    turn_traces.append({"request_id": req_id, "provider": provider, "fallback": fallback, "turn": turn + 1})
                if resp.status_code != 200:
                    raise TomatoError(resp.status_code, "gateway_error", "Gateway refused agent turn.")

                data = resp.json()
                msg = data["choices"][0]["message"]
                sess["messages"].append(msg)

                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    final_reply = str(msg.get("content") or "")
                    break

                for tc in tool_calls:
                    fn = tc.get("function", {})
                    name = fn.get("name", "")
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except Exception:
                        args = {}

                    if name == "get_order":
                        result = tool_get_order(db, sess["customer_id"], str(args.get("order_id", "")))
                    elif name == "check_refund_eligibility":
                        result = tool_check_eligibility(db, sess["customer_id"], str(args.get("order_id", "")))
                        if result.get("eligible"):
                            token = create_confirmation(
                                db,
                                session_id=session_id,
                                customer_id=sess["customer_id"],
                                order_id=str(result["order_id"]),
                                amount_paise=int(result["amount_paise"]),
                                order_version=int(result["order_version"]),
                            )
                            pending_confirmation = {
                                "confirmation_token": token,
                                "order_id": result["order_id"],
                                "amount_inr": result["amount_inr"],
                            }
                            sess["pending_confirmation"] = pending_confirmation
                    elif name == "create_support_ticket":
                        oid = str(args.get("order_id", "")).upper()
                        reason = str(args.get("reason", "delivered_review"))
                        with db.tx() as conn:
                            conn.execute(
                                "INSERT OR IGNORE INTO support_tickets (id, order_id, customer_id, reason, status, created_at) VALUES (?, ?, ?, ?, 'open', ?)",
                                (f"tkt_{uuid.uuid4().hex[:8]}", oid, sess["customer_id"], reason, utc_now_iso()),
                            )
                        result = {"ticket_created": True, "order_id": oid, "reason": reason}
                    else:
                        result = {"error": f"Unknown tool: {name}"}

                    tool_events.append({"tool": name, "result": result})
                    sess["messages"].append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(result)})

        return {
            "session_id": session_id,
            "reply": final_reply,
            "tool_events": tool_events,
            "pending_confirmation": pending_confirmation or sess.get("pending_confirmation"),
            "traces": turn_traces,
        }

    @app.post("/api/agent/sessions/{session_id}/confirm")
    async def confirm_refund(session_id: str, request: Request):
        sess = _SESSIONS.get(session_id)
        if sess is None:
            raise TomatoError(404, "not_found", "Session not found.")
        body = await request.json()
        token = str(body.get("confirmation_token") or (sess.get("pending_confirmation") or {}).get("confirmation_token") or "")
        if not token:
            raise TomatoError(400, "invalid_request", "confirmation_token is required.")
        db = get_db()
        receipt = execute_confirmed_refund(db, token=token, session_id=session_id, customer_id=sess["customer_id"])
        sess["pending_confirmation"] = None
        return {"session_id": session_id, "receipt": receipt, "trace_ids": sess["trace_ids"]}

    return app


app = create_agent_app()
