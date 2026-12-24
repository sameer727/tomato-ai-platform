"""M1: OpenAI Chat Completions and Anthropic Messages upstream adapters.

Both adapters disable hidden SDK retries so the gateway owns attempt counts,
budgets, circuit breakers, and fallback decisions.
"""
from __future__ import annotations

import json
import math
import re
import time
import uuid
from typing import Any, AsyncIterator

import httpx
from packages.contracts.config import ModelCatalogEntry, Settings
from packages.contracts.models import NormalizedCompletion, NormalizedUsage, extract_text_content


class UpstreamError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        retryable: bool = True,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.retry_after = retry_after


_RETRY_DELAY_RE = re.compile(r"(\d+(?:\.\d+)?)s")
_QUOTA_ID_RE = re.compile(r"GenerateRequestsPer\w+|PerProjectPerModel\w*|free_tier_\w+", re.IGNORECASE)


def _parse_retry_after_header(value: str | None) -> int | None:
    if not value:
        return None
    raw = value.strip()
    try:
        secs = float(raw)
        if secs > 0:
            return max(1, int(math.ceil(secs)))
    except ValueError:
        return None
    return None


def _build_upstream_http_error(resp: httpx.Response, provider: str) -> UpstreamError:
    """Build a safe UpstreamError preserving retry hints and daily-quota signals without echoing secrets."""
    retry_after = _parse_retry_after_header(resp.headers.get("Retry-After"))
    is_daily_quota = False
    quota_hint = ""
    if resp.status_code == 429:
        body_text = ""
        try:
            body_text = resp.text[:4096]
        except Exception:
            body_text = ""
        lowered = body_text.lower()
        # Match explicit quota identifiers only (never generic help text that mentions "per day").
        m_qid = _QUOTA_ID_RE.search(body_text)
        if m_qid:
            quota_hint = m_qid.group(0)[:80]
        qid_lower = quota_hint.lower()
        if any(tok in qid_lower for tok in ("perday", "per_day")) or any(
            tok in lowered for tok in ("requestsperday", "perdayperproject", "daily quota exceeded")
        ):
            is_daily_quota = True
        if retry_after is None and body_text:
            try:
                parsed = json.loads(body_text)
                err_obj = parsed[0].get("error", {}) if isinstance(parsed, list) and parsed else (parsed.get("error", {}) if isinstance(parsed, dict) else {})
                for detail in err_obj.get("details") or []:
                    if isinstance(detail, dict) and isinstance(detail.get("retryDelay"), str):
                        m = _RETRY_DELAY_RE.search(detail["retryDelay"])
                        if m:
                            retry_after = max(1, int(math.ceil(float(m.group(1)))))
                            break
            except Exception:
                pass
    suffix = f" [{quota_hint}]" if quota_hint else ""
    if is_daily_quota:
        err = UpstreamError(
            429,
            "upstream_daily_quota",
            f"{provider} upstream daily quota exhausted (HTTP 429){suffix}",
            retryable=False,
            retry_after=retry_after,
        )
        import logging
        logging.getLogger("tomato.providers").warning("%s retry_after=%s", err.message, err.retry_after)
        return err
    err = UpstreamError(
        resp.status_code,
        f"upstream_{resp.status_code}",
        f"{provider} upstream returned HTTP {resp.status_code}{suffix}",
        retryable=resp.status_code in (429, 500, 502, 503, 504),
        retry_after=retry_after,
    )
    if resp.status_code == 429:
        import logging
        logging.getLogger("tomato.providers").warning("%s retry_after=%s", err.message, err.retry_after)
    return err


def _openai_endpoint(settings: Settings) -> str:
    if settings.provider_mode == "simulator":
        return f"{settings.simulator_base_url.rstrip('/')}/v1/chat/completions"
    return f"{settings.openai_base_url.rstrip('/')}/chat/completions"


def _resolve_openai_compat(settings: Settings, provider: str) -> tuple[str, str]:
    """Resolve endpoint URL and API key for OpenAI-compatible independent providers."""
    if settings.provider_mode == "simulator":
        return f"{settings.simulator_base_url.rstrip('/')}/v1/chat/completions", ""
    mapping = {
        "openai": (settings.openai_base_url, settings.openai_api_key),
        "gemini": (settings.gemini_base_url, settings.gemini_api_key),
        "groq": (settings.groq_base_url, settings.groq_api_key),
        "cerebras": (settings.cerebras_base_url, settings.cerebras_api_key),
        "freepi": (settings.freepi_base_url, settings.freepi_api_key),
    }
    base, key = mapping[provider]
    return f"{base.rstrip('/')}/chat/completions", key


def _anthropic_endpoint(settings: Settings) -> str:
    if settings.provider_mode == "simulator":
        return f"{settings.simulator_base_url.rstrip('/')}/v1/messages"
    return f"{settings.anthropic_base_url.rstrip('/')}/v1/messages"


def _convert_messages_to_anthropic(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    system_parts: list[str] = []
    out: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content")
        if role in ("system", "developer"):
            txt = extract_text_content(content)
            if txt:
                system_parts.append(txt)
            continue
        if role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": msg.get("tool_call_id", "unknown"),
                "content": extract_text_content(content) if not isinstance(content, str) else content,
            }
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) and out[-1]["content"] and out[-1]["content"][0].get("type") == "tool_result":
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
            continue
        if role == "assistant" and msg.get("tool_calls"):
            blocks: list[dict[str, Any]] = []
            txt = extract_text_content(content)
            if txt:
                blocks.append({"type": "text", "text": txt})
            for tc in msg["tool_calls"]:
                fn = tc.get("function", {})
                try:
                    parsed_input = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    parsed_input = {}
                blocks.append({
                    "type": "tool_use",
                    "id": tc.get("id", f"toolu_{uuid.uuid4().hex[:8]}"),
                    "name": fn.get("name", "unknown"),
                    "input": parsed_input,
                })
            out.append({"role": "assistant", "content": blocks})
            continue
        out.append({"role": role if role in ("user", "assistant") else "user", "content": extract_text_content(content)})
    system_text = "\n\n".join(system_parts) if system_parts else None
    return system_text, out


def _convert_tools_to_anthropic(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    converted = []
    for t in tools:
        fn = t.get("function", {})
        converted.append({
            "name": fn.get("name", ""),
            "description": fn.get("description", ""),
            "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
        })
    return converted


def _convert_tool_choice_to_anthropic(tool_choice: Any) -> dict[str, Any] | None:
    if tool_choice is None:
        return None
    if tool_choice == "auto":
        return {"type": "auto"}
    if tool_choice == "required":
        return {"type": "any"}
    if isinstance(tool_choice, dict) and tool_choice.get("type") == "function":
        return {"type": "tool", "name": tool_choice["function"]["name"]}
    return None


def _normalize_openai_usage(raw: dict[str, Any] | None) -> NormalizedUsage:
    """Normalize OpenAI usage without double counting cached or reasoning tokens.

    ``completion_tokens`` already includes reasoning tokens, and cached prompt tokens are
    already part of ``prompt_tokens``; both are kept only as priced sub-categories.
    """
    if not raw:
        return NormalizedUsage()
    prompt_tokens = int(raw.get("prompt_tokens", 0))
    completion_tokens = int(raw.get("completion_tokens", 0))
    reported_total = raw.get("total_tokens")
    total_tokens = int(reported_total) if reported_total is not None else prompt_tokens + completion_tokens
    details = raw.get("prompt_tokens_details") or {}
    cached = min(int(details.get("cached_tokens", 0) or 0), prompt_tokens)
    return NormalizedUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=max(total_tokens, prompt_tokens + completion_tokens),
        cached_prompt_tokens=cached,
        reasoning_tokens=int((raw.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0),
    )


def _normalize_anthropic_usage(raw: dict[str, Any] | None) -> NormalizedUsage:
    if not raw:
        return NormalizedUsage()
    inp = int(raw.get("input_tokens", 0))
    cc = int(raw.get("cache_creation_input_tokens", 0))
    cr = int(raw.get("cache_read_input_tokens", 0))
    out = int(raw.get("output_tokens", 0))
    prompt_total = inp + cc + cr
    return NormalizedUsage(
        prompt_tokens=prompt_total,
        completion_tokens=out,
        total_tokens=prompt_total + out,
        cache_creation_tokens=cc,
        cache_read_tokens=cr,
        reasoning_tokens=out if bool(raw.get("reasoning_tokens_included")) else 0,
    )


def _map_anthropic_stop(reason: str | None) -> str:
    if reason == "max_tokens":
        return "length"
    if reason == "tool_use":
        return "tool_calls"
    return "stop"


def _build_openai_compat_payload(
    model: ModelCatalogEntry,
    *,
    messages: list[dict[str, Any]],
    max_tokens: int,
    stream: bool,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: Any = None,
    temperature: float | None = None,
    top_p: float | None = None,
    stop: str | list[str] | None = None,
    response_format: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build normalized OpenAI-compatible payload honoring provider-specific quirks.

    * Groq deprecates ``max_tokens`` in favor of ``max_completion_tokens`` (never send both).
    * Cerebras prefers ``max_completion_tokens`` and enforces ``n=1`` / no ``tool_stream``.
    * OpenAI and Gemini accept ``max_tokens``; ``reasoning_effort`` is sent only when
      explicitly configured on the catalog entry.
    """
    token_param = "max_completion_tokens" if model.provider in ("groq", "cerebras") else "max_tokens"
    payload: dict[str, Any] = {
        "model": model.upstream_id,
        "messages": messages,
        token_param: max_tokens,
        "stream": stream,
    }
    if stream:
        payload["stream_options"] = {"include_usage": True}
    if model.chat_reasoning_effort:
        payload["reasoning_effort"] = model.chat_reasoning_effort
    if tools and tool_choice != "none":
        payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
    if temperature is not None:
        payload["temperature"] = temperature
    if top_p is not None:
        payload["top_p"] = top_p
    if stop is not None:
        payload["stop"] = stop
    if not stream and response_format is not None:
        payload["response_format"] = response_format
    return payload


async def call_provider_non_stream(
    client: httpx.AsyncClient,
    settings: Settings,
    model: ModelCatalogEntry,
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    tool_choice: Any = None,
    temperature: float | None = None,
    top_p: float | None = None,
    stop: str | list[str] | None = None,
    max_tokens: int = 512,
    response_format: dict[str, Any] | None = None,
    timeout_seconds: float = 20.0,
    extra_headers: dict[str, str] | None = None,
) -> NormalizedCompletion:
    headers = dict(extra_headers or {})
    try:
        if model.provider in ("openai", "gemini", "groq", "cerebras", "freepi"):
            compat_url, compat_key = _resolve_openai_compat(settings, model.provider)
            if settings.provider_mode == "live":
                if not compat_key:
                    raise UpstreamError(503, "provider_not_configured", f"{model.provider} adapter has no configured API key.", retryable=False)
                headers["Authorization"] = f"Bearer {compat_key}"
            payload = _build_openai_compat_payload(
                model,
                messages=messages,
                max_tokens=max_tokens,
                stream=False,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                top_p=top_p,
                stop=stop,
                response_format=response_format,
            )

            resp = await client.post(compat_url, json=payload, headers=headers, timeout=timeout_seconds)
            if resp.status_code >= 400:
                raise _build_upstream_http_error(resp, model.provider)
            data = resp.json()
            choice = data["choices"][0]
            msg = choice["message"]
            raw_usage = data.get("usage") or {}
            return NormalizedCompletion(
                id=data.get("id", f"chatcmpl-{uuid.uuid4().hex[:12]}"),
                provider=model.provider,
                model_alias=model.alias,
                upstream_model=model.upstream_id,
                content=msg.get("content"),
                tool_calls=msg.get("tool_calls"),
                finish_reason=choice.get("finish_reason") or "stop",
                usage=_normalize_openai_usage(raw_usage),
                raw_usage=raw_usage,
                created=int(data.get("created") or time.time()),
            )

        # Anthropic adapter
        if settings.provider_mode == "live":
            if not settings.anthropic_api_key:
                raise UpstreamError(503, "provider_not_configured", "Anthropic adapter has no configured API key.", retryable=False)
            headers["x-api-key"] = settings.anthropic_api_key
            headers["anthropic-version"] = settings.anthropic_version
        system_text, ant_messages = _convert_messages_to_anthropic(messages)
        payload = {
            "model": model.upstream_id,
            "messages": ant_messages,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if system_text:
            payload["system"] = system_text
        if tools and tool_choice != "none":
            payload["tools"] = _convert_tools_to_anthropic(tools)
            tc = _convert_tool_choice_to_anthropic(tool_choice)
            if tc:
                payload["tool_choice"] = tc
        if temperature is not None:
            payload["temperature"] = temperature
        if top_p is not None:
            payload["top_p"] = top_p
        if stop is not None:
            payload["stop_sequences"] = [stop] if isinstance(stop, str) else list(stop)

        resp = await client.post(_anthropic_endpoint(settings), json=payload, headers=headers, timeout=timeout_seconds)
        if resp.status_code >= 400:
            raise _build_upstream_http_error(resp, "Anthropic")
        data = resp.json()
        text_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for block in data.get("content", []):
            if block.get("type") == "text":
                text_parts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                tool_calls.append({
                    "id": block.get("id", f"call_{uuid.uuid4().hex[:8]}"),
                    "type": "function",
                    "function": {
                        "name": block.get("name", ""),
                        "arguments": json.dumps(block.get("input", {})),
                    },
                })
        raw_usage = data.get("usage") or {}
        return NormalizedCompletion(
            id=f"chatcmpl-{data.get('id', uuid.uuid4().hex[:12])}",
            provider="anthropic",
            model_alias=model.alias,
            upstream_model=model.upstream_id,
            content="".join(text_parts) if text_parts else (None if tool_calls else ""),
            tool_calls=tool_calls or None,
            finish_reason=_map_anthropic_stop(data.get("stop_reason")),
            usage=_normalize_anthropic_usage(raw_usage),
            raw_usage=raw_usage,
            created=int(time.time()),
        )
    except UpstreamError:
        raise
    except httpx.TimeoutException as exc:
        raise UpstreamError(504, "upstream_timeout", f"{model.provider} request timed out", retryable=True) from exc
    except httpx.HTTPError as exc:
        raise UpstreamError(503, "upstream_connection_error", f"{model.provider} connection failed", retryable=True) from exc


async def stream_provider_events(
    client: httpx.AsyncClient,
    settings: Settings,
    model: ModelCatalogEntry,
    *,
    request_id: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    tool_choice: Any = None,
    temperature: float | None = None,
    top_p: float | None = None,
    stop: str | list[str] | None = None,
    max_tokens: int = 512,
    timeout_seconds: float = 30.0,
    extra_headers: dict[str, str] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Yield normalized OpenAI-style event dicts plus a final internal '_usage' event."""
    headers = dict(extra_headers or {})
    created = int(time.time())
    completion_id = f"chatcmpl-{request_id}"

    try:
        if model.provider in ("openai", "gemini", "groq", "cerebras", "freepi"):
            compat_url, compat_key = _resolve_openai_compat(settings, model.provider)
            if settings.provider_mode == "live":
                if not compat_key:
                    raise UpstreamError(503, "provider_not_configured", f"{model.provider} adapter has no configured API key.", retryable=False)
                headers["Authorization"] = f"Bearer {compat_key}"
            payload = _build_openai_compat_payload(
                model,
                messages=messages,
                max_tokens=max_tokens,
                stream=True,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                top_p=top_p,
                stop=stop,
            )

            async with client.stream("POST", compat_url, json=payload, headers=headers, timeout=timeout_seconds) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    raise _build_upstream_http_error(resp, model.provider)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    obj = json.loads(data_str)
                    if obj.get("usage"):
                        yield {"_usage": _normalize_openai_usage(obj["usage"])}
                    choices = obj.get("choices") or []
                    if choices:
                        yield {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model.alias,
                            "choices": choices,
                        }
            return

        # Anthropic streaming adapter -> OpenAI SSE chunks
        if settings.provider_mode == "live":
            if not settings.anthropic_api_key:
                raise UpstreamError(503, "provider_not_configured", "Anthropic adapter has no configured API key.", retryable=False)
            headers["x-api-key"] = settings.anthropic_api_key
            headers["anthropic-version"] = settings.anthropic_version
        system_text, ant_messages = _convert_messages_to_anthropic(messages)
        payload = {
            "model": model.upstream_id,
            "messages": ant_messages,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if system_text:
            payload["system"] = system_text
        if tools and tool_choice != "none":
            payload["tools"] = _convert_tools_to_anthropic(tools)
            tc = _convert_tool_choice_to_anthropic(tool_choice)
            if tc:
                payload["tool_choice"] = tc
        if temperature is not None:
            payload["temperature"] = temperature

        usage_accum = {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}
        tool_idx_map: dict[int, int] = {}
        next_tool_idx = 0
        stop_reason: str | None = None

        async with client.stream("POST", _anthropic_endpoint(settings), json=payload, headers=headers, timeout=timeout_seconds) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                raise _build_upstream_http_error(resp, "Anthropic")
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str:
                    continue
                evt = json.loads(data_str)
                etype = evt.get("type")
                if etype == "message_start":
                    u = (evt.get("message") or {}).get("usage") or {}
                    usage_accum["input_tokens"] = int(u.get("input_tokens", 0))
                    usage_accum["cache_creation_input_tokens"] = int(u.get("cache_creation_input_tokens", 0))
                    usage_accum["cache_read_input_tokens"] = int(u.get("cache_read_input_tokens", 0))
                    yield {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model.alias,
                        "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                    }
                elif etype == "content_block_start":
                    idx = int(evt.get("index", 0))
                    cb = evt.get("content_block") or {}
                    if cb.get("type") == "tool_use":
                        tool_idx_map[idx] = next_tool_idx
                        next_tool_idx += 1
                        yield {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model.alias,
                            "choices": [{
                                "index": 0,
                                "delta": {
                                    "tool_calls": [{
                                        "index": tool_idx_map[idx],
                                        "id": cb.get("id", f"call_{uuid.uuid4().hex[:8]}"),
                                        "type": "function",
                                        "function": {"name": cb.get("name", ""), "arguments": ""},
                                    }]
                                },
                                "finish_reason": None,
                            }],
                        }
                elif etype == "content_block_delta":
                    idx = int(evt.get("index", 0))
                    delta = evt.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        yield {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model.alias,
                            "choices": [{"index": 0, "delta": {"content": delta.get("text", "")}, "finish_reason": None}],
                        }
                    elif delta.get("type") == "input_json_delta":
                        tidx = tool_idx_map.get(idx, 0)
                        yield {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model.alias,
                            "choices": [{
                                "index": 0,
                                "delta": {"tool_calls": [{"index": tidx, "function": {"arguments": delta.get("partial_json", "")}}]},
                                "finish_reason": None,
                            }],
                        }
                elif etype == "message_delta":
                    stop_reason = (evt.get("delta") or {}).get("stop_reason") or stop_reason
                    u = evt.get("usage") or {}
                    if "output_tokens" in u:
                        usage_accum["output_tokens"] = int(u["output_tokens"])
            yield {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model.alias,
                "choices": [{"index": 0, "delta": {}, "finish_reason": _map_anthropic_stop(stop_reason)}],
            }
            yield {"_usage": _normalize_anthropic_usage(usage_accum)}
    except UpstreamError:
        raise
    except httpx.TimeoutException as exc:
        raise UpstreamError(504, "upstream_timeout", f"{model.provider} stream timed out", retryable=True) from exc
    except httpx.HTTPError as exc:
        raise UpstreamError(503, "upstream_connection_error", f"{model.provider} stream connection failed", retryable=True) from exc
