"""Deterministic upstream provider simulator for offline testing and benchmarking.

Emits realistic OpenAI-native and Anthropic-native JSON & SSE streams, tool calls,
schema repair scenarios, 429/5xx failures, and delayed chunks.
Never used silently in live mode.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI(title="Tomato Provider Simulator", version="1.0.0")


def _extract_last_user_text(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            content = msg.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return ""


def _classify_text(text: str) -> str:
    low = text.lower()
    if any(w in low for w in ("money back", "refund", "reverse", "charge", "credit my card", "charged twice")):
        return "refund"
    if any(w in low for w in ("arrive", "where is", "rider", "eta", "tracking", "driver", "map")):
        return "delivery"
    return "other"


def _build_reply_text(messages: list[dict[str, Any]], provider: str, response_format: dict[str, Any] | None = None) -> str:
    user_text = _extract_last_user_text(messages)
    low = user_text.lower()
    sys_text = " ".join(str(m.get("content", "")) for m in messages if m.get("role") in ("system", "developer")).lower()

    # Check if this is a classification prompt (for 2x2 evals)
    if "classify" in sys_text and ("refund" in sys_text and "delivery" in sys_text):
        is_v2 = "priority" in sys_text or "explicit request" in sys_text
        label = _classify_text(user_text)
        # Simulate v1 making realistic mistakes on mixed-intent / negation cases
        if not is_v2 and ("late" in low and "money back" in low):
            label = "delivery"
        elif not is_v2 and ("not want a refund" in low or "not asking for money back" in low):
            label = "refund"
        elif provider == "anthropic" and not is_v2 and "charged twice" in low:
            label = "other"
        return label

    # Check for JSON schema response
    if response_format and response_format.get("type") == "json_schema":
        if "sim_invalid_always" in low:
            return "not valid json {sim_invalid_always}"
        if "sim_invalid_once" in low and "validation" not in sys_text and "repair" not in sys_text:
            return '{"decision": "maybe_invalid"}'
        decision = "eligible" if "cancel" in low or "refund" in low else "review"
        return json.dumps({"decision": decision})

    # FAQ deterministic replies for semantic cache testing
    if "how long" in low and "refund" in low:
        return "Standard refunds are credited back to the original payment method within 5 to 7 business days."
    if "7 days" in low and "refund" in low:
        return "The refund window for eligible cancelled orders is 7 days from cancellation."
    if "30 days" in low and "refund" in low:
        return "No, the standard refund window is 7 days, not 30 days."
    if "reply with ok" in low:
        return "OK"

    # Refund tool follow-up summary
    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    if tool_msgs:
        last_tool = tool_msgs[-1].get("content", "")
        if "receipt_code" in str(last_tool):
            return f"Your mock refund has been completed. Receipt: {last_tool}"
        if "eligible" in str(last_tool):
            return f"I checked your order eligibility: {last_tool}. Please confirm to issue the refund."
        return f"Here is your order status: {last_tool}"

    return f"[{provider}-sim] I received your request safely and can help with that."


def _conversation_text(messages: list[dict[str, Any]]) -> str:
    """Concatenate every textual turn, including tool_result blocks.

    A real model sees the original request alongside the tool result, so the
    simulator must not look only at the final user turn (which, after Anthropic
    conversion, is the tool_result carrier with no free text).
    """
    parts: list[str] = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for p in content:
                if isinstance(p, dict):
                    if isinstance(p.get("text"), str):
                        parts.append(p["text"])
                    if isinstance(p.get("content"), str):
                        parts.append(p["content"])
                    if isinstance(p.get("input"), dict):
                        parts.append(json.dumps(p["input"]))
    return " ".join(parts)


def _maybe_tool_call(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, tool_choice: Any) -> dict[str, Any] | None:
    if not tools or tool_choice == "none":
        return None
    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    user_text = _conversation_text(messages)
    # Forced function call
    if isinstance(tool_choice, dict) and tool_choice.get("type") == "function":
        fn_name = tool_choice["function"]["name"]
        order_id = _extract_order_id(user_text) or "TM-1042"
        return {"id": f"call_{uuid.uuid4().hex[:8]}", "name": fn_name, "arguments": json.dumps({"order_id": order_id})}

    order_id = _extract_order_id(user_text)
    if not order_id:
        return None

    tool_names = {t.get("function", {}).get("name") or t.get("name") for t in tools}
    if len(tool_msgs) == 0 and "get_order" in tool_names:
        return {"id": f"call_{uuid.uuid4().hex[:8]}", "name": "get_order", "arguments": json.dumps({"order_id": order_id})}
    if len(tool_msgs) == 1 and "check_refund_eligibility" in tool_names:
        return {"id": f"call_{uuid.uuid4().hex[:8]}", "name": "check_refund_eligibility", "arguments": json.dumps({"order_id": order_id})}
    return None


def _extract_order_id(text: str) -> str | None:
    import re

    m = re.search(r"\bTM-\d{4}\b", text.upper())
    return m.group(0) if m else None


@app.get("/health/live")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "simulator"}


@app.post("/v1/chat/completions")
async def openai_chat(request: Request):
    """OpenAI-compatible simulator endpoint."""
    body = await request.json()
    messages = body.get("messages", [])
    user_text = _extract_last_user_text(messages)
    if "__sim_500__" in user_text:
        return JSONResponse(status_code=500, content={"error": {"message": "Simulated 500 error"}})
    if "__sim_429__" in user_text:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": "1"},
            content={"error": {"message": "Simulated 429 rate limit"}},
        )

    delay_ms = float(request.headers.get("X-Sim-Delay-Ms", "0"))
    chunk_delay_ms = float(request.headers.get("X-Sim-Chunk-Delay-Ms", "5"))
    if delay_ms > 0:
        await asyncio.sleep(delay_ms / 1000.0)

    req_id = f"chatcmpl-sim-{uuid.uuid4().hex[:10]}"
    model = body.get("model", "sim-gpt-4o-mini")
    created = int(time.time())
    tc = _maybe_tool_call(messages, body.get("tools"), body.get("tool_choice"))
    reply = _build_reply_text(messages, "openai", body.get("response_format"))
    prompt_tokens = max(8, len(json.dumps(messages)) // 4)
    completion_tokens = max(2, len(reply) // 4 + (8 if tc else 0))

    if body.get("stream"):
        async def gen() -> AsyncIterator[bytes]:
            yield f"data: {json.dumps({'id': req_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {'role': 'assistant'}, 'finish_reason': None}]})}\n\n".encode()
            if tc:
                args = tc["arguments"]
                mid = max(1, len(args) // 2)
                yield f"data: {json.dumps({'id': req_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {'tool_calls': [{'index': 0, 'id': tc['id'], 'type': 'function', 'function': {'name': tc['name'], 'arguments': args[:mid]}}]}, 'finish_reason': None}]})}\n\n".encode()
                await asyncio.sleep(chunk_delay_ms / 1000.0)
                yield f"data: {json.dumps({'id': req_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {'tool_calls': [{'index': 0, 'function': {'arguments': args[mid:]}}]}, 'finish_reason': None}]})}\n\n".encode()
                yield f"data: {json.dumps({'id': req_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}]})}\n\n".encode()
            else:
                words = reply.split(" ")
                for i, w in enumerate(words):
                    piece = w if i == 0 else " " + w
                    yield f"data: {json.dumps({'id': req_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {'content': piece}, 'finish_reason': None}]})}\n\n".encode()
                    if chunk_delay_ms > 0 and i < len(words) - 1:
                        await asyncio.sleep(chunk_delay_ms / 1000.0)
                yield f"data: {json.dumps({'id': req_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]})}\n\n".encode()
            yield f"data: {json.dumps({'id': req_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [], 'usage': {'prompt_tokens': prompt_tokens, 'completion_tokens': completion_tokens, 'total_tokens': prompt_tokens + completion_tokens}})}\n\n".encode()
            yield b"data: [DONE]\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    msg: dict[str, Any] = {"role": "assistant", "content": None if tc else reply}
    finish = "tool_calls" if tc else "stop"
    if tc:
        msg["tool_calls"] = [{"id": tc["id"], "type": "function", "function": {"name": tc["name"], "arguments": tc["arguments"]}}]

    return JSONResponse(
        {
            "id": req_id,
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
                "prompt_tokens_details": {"cached_tokens": 0},
            },
        }
    )


@app.post("/v1/messages")
async def anthropic_messages(request: Request):
    """Anthropic Messages-compatible simulator endpoint."""
    body = await request.json()
    messages = list(body.get("messages", []))
    if body.get("system"):
        messages = [{"role": "system", "content": body["system"]}] + messages
    user_text = _extract_last_user_text(messages)
    if "__sim_500__" in user_text:
        return JSONResponse(status_code=500, content={"error": {"type": "api_error", "message": "Simulated 500 error"}})
    if "__sim_429__" in user_text:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": "1"},
            content={"error": {"type": "rate_limit_error", "message": "Simulated 429 rate limit"}},
        )

    delay_ms = float(request.headers.get("X-Sim-Delay-Ms", "0"))
    chunk_delay_ms = float(request.headers.get("X-Sim-Chunk-Delay-Ms", "5"))
    if delay_ms > 0:
        await asyncio.sleep(delay_ms / 1000.0)

    msg_id = f"msg_sim_{uuid.uuid4().hex[:10]}"
    model = body.get("model", "sim-claude-3-5-haiku")
    # Convert Anthropic tool_result blocks to role=tool count for multi-turn tool loop
    norm_msgs = list(messages)
    for m in messages:
        if isinstance(m.get("content"), list):
            for blk in m["content"]:
                if isinstance(blk, dict) and blk.get("type") == "tool_result":
                    norm_msgs.append({"role": "tool", "content": blk.get("content", "")})
    tc = _maybe_tool_call(norm_msgs, body.get("tools"), body.get("tool_choice"))
    reply = _build_reply_text(norm_msgs, "anthropic")
    in_tok = max(8, len(json.dumps(messages)) // 4)
    out_tok = max(2, len(reply) // 4 + (8 if tc else 0))

    if body.get("stream"):
        async def gen() -> AsyncIterator[bytes]:
            yield f"event: message_start\ndata: {json.dumps({'type': 'message_start', 'message': {'id': msg_id, 'model': model, 'usage': {'input_tokens': in_tok, 'output_tokens': 0}}})}\n\n".encode()
            yield f"event: content_block_start\ndata: {json.dumps({'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}})}\n\n".encode()
            words = reply.split(" ")
            for i, w in enumerate(words):
                piece = w if i == 0 else " " + w
                yield f"event: content_block_delta\ndata: {json.dumps({'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': piece}})}\n\n".encode()
                if chunk_delay_ms > 0 and i < len(words) - 1:
                    await asyncio.sleep(chunk_delay_ms / 1000.0)
            yield f"event: content_block_stop\ndata: {json.dumps({'type': 'content_block_stop', 'index': 0})}\n\n".encode()
            yield f"event: message_delta\ndata: {json.dumps({'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': out_tok}})}\n\n".encode()
            yield f"event: message_stop\ndata: {json.dumps({'type': 'message_stop'})}\n\n".encode()

        return StreamingResponse(gen(), media_type="text/event-stream")

    if tc:
        return JSONResponse(
            {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [{"type": "tool_use", "id": tc["id"], "name": tc["name"], "input": json.loads(tc["arguments"])}],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": in_tok, "output_tokens": out_tok},
            }
        )

    return JSONResponse(
        {
            "id": msg_id,
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": reply}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": in_tok, "output_tokens": out_tok},
        }
    )
