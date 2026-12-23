from __future__ import annotations

from typing import Any, Literal

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field


class TomatoError(Exception):
    """Structured API error rendered in OpenAI-compatible error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        error_type: str = "invalid_request_error",
        param: str | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.error_type = error_type
        self.param = param
        self.retry_after = retry_after

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": {
                "message": self.message,
                "type": self.error_type,
                "param": self.param,
                "code": self.code,
            }
        }

    def to_response(self, request_id: str | None = None) -> JSONResponse:
        headers: dict[str, str] = {}
        if request_id:
            headers["X-Request-Id"] = request_id
        if self.retry_after is not None:
            headers["Retry-After"] = str(max(1, int(self.retry_after)))
        return JSONResponse(status_code=self.status_code, content=self.to_payload(), headers=headers)


class ToolFunctionDef(BaseModel):
    name: str
    description: str = ""
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


class ToolDef(BaseModel):
    type: Literal["function"] = "function"
    function: ToolFunctionDef


class ToolCallFunction(BaseModel):
    name: str
    arguments: str = "{}"


class ToolCall(BaseModel):
    id: str
    type: Literal["function"] = "function"
    function: ToolCallFunction


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: Literal["system", "developer", "user", "assistant", "tool"]
    content: str | list[dict[str, Any]] | None = None
    name: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None


class StreamOptions(BaseModel):
    include_usage: bool = False


class TomatoPromptExtension(BaseModel):
    slug: str
    version: int | None = None
    variables: dict[str, Any] = Field(default_factory=dict)


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = "auto"
    messages: list[ChatMessage]
    tools: list[ToolDef] | None = None
    tool_choice: str | dict[str, Any] | None = None
    stream: bool = False
    stream_options: StreamOptions | None = None
    temperature: float | None = None
    top_p: float | None = None
    stop: str | list[str] | None = None
    max_tokens: int | None = None
    max_completion_tokens: int | None = None
    response_format: dict[str, Any] | None = None
    n: int = 1
    tomato_prompt: TomatoPromptExtension | None = None


class NormalizedUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_prompt_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    reasoning_tokens: int = 0
    estimated: bool = False

    def to_openai(self) -> dict[str, Any]:
        return {
            "prompt_tokens": int(self.prompt_tokens),
            "completion_tokens": int(self.completion_tokens),
            "total_tokens": int(self.total_tokens),
        }


class EvalTeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rpm: int | None = None
    budget_inr: float | None = None
    blocked_topics: list[str] | None = None


class NormalizedCompletion(BaseModel):
    id: str
    provider: str
    model_alias: str
    upstream_model: str
    content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    finish_reason: str = "stop"
    usage: NormalizedUsage = Field(default_factory=NormalizedUsage)
    raw_usage: dict[str, Any] = Field(default_factory=dict)
    created: int = 0


def extract_text_content(content: str | list[dict[str, Any]] | None) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            parts.append(str(part.get("text", "")))
    return "\n".join(parts)


def compute_cost_inr(
    usage: NormalizedUsage,
    pricing: dict[str, float],
    usd_inr: float,
    currency: str = "USD",
) -> float:
    """Exact floating-point INR cost calculation from pricing per 1M tokens.

    OpenAI: prompt_tokens already includes cached_prompt_tokens -> subtract before normal rate.
    Anthropic: cache_creation_tokens and cache_read_tokens are billed at their separate rates.
    """
    in_rate = float(pricing.get("input", 0.0))
    out_rate = float(pricing.get("output", 0.0))
    cached_rate = float(pricing.get("cached_input", in_rate))
    cc_rate = float(pricing.get("cache_creation_input", in_rate))
    cr_rate = float(pricing.get("cache_read_input", in_rate))

    if usage.cache_creation_tokens or usage.cache_read_tokens:
        normal_in = max(0, usage.prompt_tokens - usage.cache_creation_tokens - usage.cache_read_tokens)
        cost_usd = (
            normal_in * in_rate
            + usage.cache_creation_tokens * cc_rate
            + usage.cache_read_tokens * cr_rate
            + usage.completion_tokens * out_rate
        ) / 1_000_000.0
    else:
        cached = min(usage.cached_prompt_tokens, usage.prompt_tokens)
        normal_in = max(0, usage.prompt_tokens - cached)
        cost_usd = (
            normal_in * in_rate
            + cached * cached_rate
            + usage.completion_tokens * out_rate
        ) / 1_000_000.0

    multiplier = 1.0 if currency.upper() == "INR" else float(usd_inr)
    return cost_usd * multiplier
