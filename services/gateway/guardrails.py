"""M5 + B1: PII redaction (English & Hindi/Devanagari), blocked topics, strict template rendering, JSON schema checks."""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from jsonschema import Draft202012Validator, SchemaError, ValidationError
from jsonschema.validators import validator_for
from packages.contracts.models import TomatoError

# Devanagari digit translation table (०-९ -> 0-9)
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Ordered from most-specific/longest to shorter to prevent partial clobbering (Aadhaar before phone)
_AADHAAR_RE = re.compile(r"(?<!\d)(?:\d{4}[\s\-]?\d{4}[\s\-]?\d{4})(?!\d)")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+91[\s\-]?)?(?:\(?[6-9]\d{2}\)?[\s\-]?\d{3}[\s\-]?\d{4}|[6-9]\d{4}[\s\-]?\d{5}|[6-9]\d{9})(?!\d)"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PAN_RE = re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")


def normalize_unicode_digits(text: str) -> str:
    """Normalize Devanagari and other Unicode decimal digits to ASCII 0-9."""
    out = text.translate(_DEVANAGARI_DIGITS)
    chars: list[str] = []
    for ch in out:
        if ch.isdigit() and not ch.isascii():
            try:
                chars.append(str(unicodedata.digit(ch)))
            except ValueError:
                chars.append(ch)
        else:
            chars.append(ch)
    return "".join(chars)


def _match_spans(text: str) -> list[tuple[int, int, str]]:
    """Return non-overlapping (start, end, pii_type) spans in normalized text."""
    # Order matters: Aadhaar (12 digits) before Phone (10 digits)
    patterns = [
        ("EMAIL", _EMAIL_RE),
        ("AADHAAR", _AADHAAR_RE),
        ("PAN", _PAN_RE),
        ("PHONE", _PHONE_RE),
    ]
    raw: list[tuple[int, int, str]] = []
    for kind, regex in patterns:
        for m in regex.finditer(text):
            raw.append((m.start(), m.end(), kind))

    # Deterministic resolution: longer span first, then earlier start, then priority
    priority = {"AADHAAR": 0, "EMAIL": 1, "PAN": 2, "PHONE": 3}
    raw.sort(key=lambda item: (-(item[1] - item[0]), item[0], priority.get(item[2], 9)))

    selected: list[tuple[int, int, str]] = []
    for s, e, kind in raw:
        if any(not (e <= es or s >= ee) for es, ee, _ in selected):
            continue
        selected.append((s, e, kind))
    selected.sort(key=lambda item: item[0])
    return selected


def redact_text(
    text: str,
    repl_map: dict[str, str] | None = None,
    counts: dict[str, int] | None = None,
) -> tuple[str, dict[str, int]]:
    """Redact PII deterministically in a single string. Returns (redacted_text, counts)."""
    if counts is None:
        counts = {}
    if repl_map is None:
        repl_map = {}
    if not text:
        return text, counts

    normalized = normalize_unicode_digits(text)
    spans = _match_spans(normalized)
    if not spans:
        return text, counts

    # Replace in original-aligned positions (Devanagari digits are 1:1 code points with ASCII digits)
    pieces: list[str] = []
    cursor = 0
    for s, e, kind in spans:
        pieces.append(text[cursor:s])
        canonical = re.sub(r"[\s\-()]+", "", normalized[s:e]).lower()
        key = f"{kind}:{canonical}"
        if key not in repl_map:
            counts[kind] = counts.get(kind, 0) + 1
            repl_map[key] = f"[{kind}_{counts[kind]}]"
        pieces.append(repl_map[key])
        cursor = e
    pieces.append(text[cursor:])
    return "".join(pieces), counts


def _reject_remote_refs(value: Any, depth: int = 0) -> None:
    """Disable remote reference resolution: only local #/... refs are permitted."""
    if depth > 20:
        raise TomatoError(400, "invalid_request", "JSON schema nesting is too deep.", param="response_format")
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("$ref", "$dynamicRef") and isinstance(v, str) and not v.startswith("#"):
                raise TomatoError(400, "invalid_request", "Remote JSON schema references are not supported.", param="response_format")
            _reject_remote_refs(v, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _reject_remote_refs(v, depth + 1)


def validate_tool_schemas(tools: list[dict[str, Any]]) -> None:
    """Validate tool declarations before dispatch (bounded, offline, no remote refs)."""
    if len(tools) > 64:
        raise TomatoError(400, "invalid_request", "Too many tool definitions (max 64).", param="tools")
    for tool in tools:
        if tool.get("type") != "function":
            raise TomatoError(400, "unsupported_parameter", "Only function tools are supported.", param="tools")
        fn = tool.get("function") or {}
        name = fn.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name):
            raise TomatoError(400, "invalid_request", "Invalid tool function name.", param="tools")
        params = fn.get("parameters")
        if params is not None:
            if not isinstance(params, dict):
                raise TomatoError(400, "invalid_request", "Tool parameters must be a JSON schema object.", param="tools")
            _reject_remote_refs(params)
            try:
                Draft202012Validator.check_schema(params)
            except SchemaError as exc:
                raise TomatoError(400, "invalid_request", f"Invalid schema for tool '{name}'.", param="tools") from exc


def validate_confirmation_requirements(content: str) -> None:
    """Placeholder hook kept for symmetry; confirmation policy is enforced server-side in the agent."""


def sanitize_messages(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Sanitize all message text, parts, tool calls, and tool results consistently within a request."""
    repl_map: dict[str, str] = {}
    counts: dict[str, int] = {}
    sanitized: list[dict[str, Any]] = []

    for msg in messages:
        new_msg = dict(msg)
        content = msg.get("content")
        if isinstance(content, str):
            new_msg["content"], counts = redact_text(content, repl_map, counts)
        elif isinstance(content, list):
            # Join text parts temporarily to prevent cross-part phone splitting evasion
            text_indices = [i for i, p in enumerate(content) if isinstance(p, dict) and p.get("type") == "text"]
            new_parts = [dict(p) if isinstance(p, dict) else p for p in content]
            if text_indices:
                joined = "\n".join(str(new_parts[i].get("text", "")) for i in text_indices)
                redacted_joined, counts = redact_text(joined, repl_map, counts)
                split_parts = redacted_joined.split("\n")
                if len(split_parts) == len(text_indices):
                    for idx, rtext in zip(text_indices, split_parts):
                        new_parts[idx]["text"] = rtext
                else:
                    # A redacted span crossed a part boundary: keep placeholder once in first part
                    new_parts[text_indices[0]]["text"] = redacted_joined
                    for idx in text_indices[1:]:
                        new_parts[idx]["text"] = ""
            new_msg["content"] = new_parts

        tool_calls = msg.get("tool_calls")
        if isinstance(tool_calls, list):
            new_tcs = []
            for tc in tool_calls:
                ntc = dict(tc)
                fn = tc.get("function")
                if isinstance(fn, dict):
                    nfn = dict(fn)
                    args_val = fn.get("arguments")
                    if isinstance(args_val, str):
                        nfn["arguments"], counts = redact_text(args_val, repl_map, counts)
                    elif isinstance(args_val, (dict, list)):
                        def _walk_args(v: Any) -> Any:
                            nonlocal counts
                            if isinstance(v, str):
                                out, counts = redact_text(v, repl_map, counts)
                                return out
                            if isinstance(v, dict):
                                return {k: _walk_args(val) for k, val in v.items()}
                            if isinstance(v, list):
                                return [_walk_args(val) for val in v]
                            return v

                        nfn["arguments"] = _walk_args(args_val)
                    ntc["function"] = nfn
                new_tcs.append(ntc)
            new_msg["tool_calls"] = new_tcs

        sanitized.append(new_msg)

    return sanitized, counts


def sanitize_tools(tools: list[dict[str, Any]] | None) -> tuple[list[dict[str, Any]] | None, dict[str, int]]:
    """Redact PII from tool names/descriptions/parameter schemas before any outbound call."""
    if not tools:
        return tools, {}
    repl_map: dict[str, str] = {}
    counts: dict[str, int] = {}

    def _walk(value: Any) -> Any:
        nonlocal counts
        if isinstance(value, str):
            out, counts = redact_text(value, repl_map, counts)
            return out
        if isinstance(value, dict):
            return {k: _walk(v) for k, v in value.items()}
        if isinstance(value, list):
            return [_walk(v) for v in value]
        return value

    return [_walk(t) for t in tools], counts


def check_blocked_topics(texts: list[str], blocked_topics: list[str]) -> str | None:
    """Return a safe policy identifier if any blocked topic matches; otherwise None.

    Uses Unicode normalization and word-boundary checks. Lexical matching does not
    catch semantic obfuscation; documented as a known limitation.
    """
    if not blocked_topics:
        return None
    normalized_corpus = " ".join(
        re.sub(r"[^\w\s]+", " ", unicodedata.normalize("NFKC", normalize_unicode_digits(t)).lower())
        for t in texts
        if t
    )
    normalized_corpus = re.sub(r"\s+", " ", normalized_corpus).strip()

    for topic in blocked_topics:
        clean = re.sub(r"[^\w\s]+", " ", unicodedata.normalize("NFKC", topic).lower())
        clean = re.sub(r"\s+", " ", clean).strip()
        if not clean:
            continue
        pattern = r"(?<!\w)" + re.escape(clean) + r"(?!\w)"
        if re.search(pattern, normalized_corpus):
            slug = re.sub(r"[^a-z0-9]+", "_", clean).strip("_")[:32]
            return f"topic:{slug}"
    return None


def render_prompt_template(
    template: str,
    variables: dict[str, Any],
    schema: dict[str, Any] | None = None,
) -> str:
    """Strict non-executable {{variable}} renderer. Does not re-interpret substituted values."""
    schema = schema or {}
    # Find required and declared placeholders
    placeholders = set(re.findall(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}", template))

    for name, rules in schema.items():
        if isinstance(rules, dict) and rules.get("required") and name not in variables:
            raise TomatoError(400, "invalid_request", f"Missing required prompt variable: {name}", param="tomato_prompt.variables")
        if name in variables and isinstance(rules, dict):
            val = variables[name]
            expected_type = rules.get("type")
            if expected_type == "string" and not isinstance(val, str):
                raise TomatoError(400, "invalid_request", f"Variable '{name}' must be a string.", param="tomato_prompt.variables")
            max_len = int(rules.get("max_length", 4000))
            if isinstance(val, str) and len(val) > max_len:
                raise TomatoError(400, "invalid_request", f"Variable '{name}' exceeds max length {max_len}.", param="tomato_prompt.variables")

    # Reject unknown extra variables when schema is present
    if schema:
        extras = set(variables.keys()) - set(schema.keys()) - placeholders
        if extras:
            raise TomatoError(400, "invalid_request", f"Unexpected prompt variable(s): {', '.join(sorted(extras))}", param="tomato_prompt.variables")

    for ph in placeholders:
        if ph not in variables:
            raise TomatoError(400, "invalid_request", f"Missing prompt variable: {ph}", param="tomato_prompt.variables")

    def _sub(match: re.Match[str]) -> str:
        return str(variables[match.group(1)])

    # Single-pass substitution prevents template injection / double rendering
    return re.sub(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}", _sub, template)


def validate_json_response_format(content: str, response_format: dict[str, Any]) -> tuple[bool, str | None, str | None]:
    """Validate model output against json_object or json_schema.

    Returns (valid, canonical_json_or_none, safe_error_path_or_none).
    """
    fmt_type = response_format.get("type")
    if fmt_type == "json_object":
        try:
            obj = json.loads(content)
            if not isinstance(obj, dict):
                return False, None, "$ (expected object)"
            return True, json.dumps(obj), None
        except Exception:
            return False, None, "$ (invalid json)"

    if fmt_type == "json_schema":
        js = response_format.get("json_schema") or {}
        schema = js.get("schema")
        if not isinstance(schema, dict):
            raise TomatoError(400, "invalid_request", "response_format.json_schema.schema must be an object.", param="response_format")
        _reject_remote_refs(schema)
        try:
            cls = validator_for(schema)
            cls.check_schema(schema)
        except SchemaError as exc:
            raise TomatoError(400, "invalid_request", "The supplied JSON schema is invalid.", param="response_format.json_schema.schema") from exc
        try:
            obj = json.loads(content)
        except Exception:
            return False, None, "$ (invalid json)"
        try:
            validator = cls(schema)
            validator.validate(obj)
            return True, json.dumps(obj), None
        except ValidationError as exc:
            path = ".".join(str(p) for p in exc.absolute_path) or "$"
            return False, None, f"{path}: {exc.validator}"

    return True, content, None
