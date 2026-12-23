"""M4: Semantic cache with pinned MiniLM embeddings, scope binding and critical-slot guards."""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import Any

import numpy as np
from packages.contracts.security import sha256_text
from packages.storage.db import TomatoDB
from packages.storage.vector_store import PostgresVectorStore, select_store
from services.gateway.embeddings import get_embedder

_NEGATION_WORDS = frozenset({
    "not", "no", "never", "without", "undelivered", "unpaid", "non",
    "cant", "cannot", "dont", "doesnt", "didnt", "isnt", "arent", "wont", "shouldnt", "wouldnt",
})
_STATE_WORDS = frozenset({
    "delivered", "undelivered", "paid", "unpaid", "refunded", "cancelled", "canceled",
    "approved", "rejected", "denied", "eligible", "ineligible", "pending", "failed",
    "succeeded", "open", "closed", "cancel", "keep",
})
_CURRENCY_WORDS = frozenset({"inr", "rs", "rupee", "rupees", "usd", "dollar", "dollars", "eur", "gbp"})
_INTENT_WORDS = frozenset({"when", "where", "how", "can", "why", "who", "what"})
_COMMON_NON_NAMES = frozenset({"i", "ok", "faq", "upi", "otp", "pan", "gst", "inr", "usd", "rs", "cod", "ai", "api", "sku", "id"})
_ORDER_ID_RE = re.compile(r"\b(?:TM|ORD|INV|TXN)-\d{3,}\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_POSSESSIVE_RE = re.compile(r"\b([A-Za-z][A-Za-z]+)'s\b")
_CURRENCY_SYM_RE = re.compile(r"[₹$€£]")


def embed_text_384(text: str) -> np.ndarray:
    """Embed through the pinned local model, falling back to the documented hash embedder."""
    vec = get_embedder().embed_one(text)
    if vec is None:
        from services.gateway.embeddings import _hash_embed

        return _hash_embed(text)
    return np.asarray(vec, dtype=np.float32)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def extract_slot_signature(text: str) -> str:
    """Protect meaning: numbers, currency, names/entities, states, negation/polarity and intent."""
    low = text.lower()
    # Normalize apostrophes so "don't" -> "dont" and "Rahul's" stays detectable.
    norm_ap = text.replace("\u2019", "'")
    low_no_ap = norm_ap.lower().replace("'", "")
    tokens = re.findall(r"[a-z0-9]+", low_no_ap)
    numbers = sorted(_NUMBER_RE.findall(low))
    currencies = sorted(set(_CURRENCY_SYM_RE.findall(text)) | {t for t in tokens if t in _CURRENCY_WORDS})
    negations = sorted(t for t in tokens if t in _NEGATION_WORDS)
    state_flags = sorted(t for t in tokens if t in _STATE_WORDS)
    intents = sorted(t for t in tokens[:3] if t in _INTENT_WORDS)
    # Protect proper nouns / customer names (possessives and mid-sentence capitalized tokens)
    possessives = {m.group(1).lower() for m in _POSSESSIVE_RE.finditer(norm_ap)}
    raw_words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", norm_ap)
    mid_caps = {
        w.split("'")[0].lower()
        for idx, w in enumerate(raw_words)
        if idx > 0 and w[0].isupper() and w.split("'")[0].lower() not in _COMMON_NON_NAMES
    }
    entities = sorted(possessives | mid_caps)
    if "how long" in low or "when" in low:
        intent_bucket = "timing"
    elif "can i" in low or "eligible" in low:
        intent_bucket = "eligibility"
    else:
        intent_bucket = "general"
    sig = {
        "numbers": numbers,
        "currencies": currencies,
        "negations": negations,
        "state": state_flags,
        "entities": entities,
        "intent": intent_bucket,
        "q_words": intents,
    }
    return sha256_text(json.dumps(sig, sort_keys=True))


def is_cache_eligible(
    *,
    team_cache_enabled: bool,
    messages: list[dict[str, Any]],
    stream: bool,
    tools: list[dict[str, Any]] | None,
    response_format: dict[str, Any] | None,
    temperature: float | None,
    chaos_target: str | None,
    is_eval: bool,
    is_shadow: bool,
    redaction_counts: dict[str, int],
) -> tuple[bool, str | None, str]:
    """Return (eligible, bypass_reason, query_text)."""
    if not team_cache_enabled:
        return False, "cache_disabled", ""
    if chaos_target:
        return False, "chaos_active", ""
    if is_eval:
        return False, "eval_run", ""
    if is_shadow:
        return False, "shadow_run", ""
    if stream:
        return False, "stream_request", ""
    if tools:
        return False, "tools_present", ""
    if response_format:
        return False, "structured_output", ""
    if redaction_counts:
        return False, "pii_detected", ""
    if temperature is not None and temperature > 0.2:
        return False, "high_temperature", ""

    user_msgs = [m for m in messages if m.get("role") == "user"]
    if len(user_msgs) != 1:
        return False, "multi_turn", ""
    query = user_msgs[0].get("content")
    if not isinstance(query, str) or not query.strip():
        return False, "empty_or_non_text", ""
    if len(query) > 400:
        return False, "query_too_long", ""
    if _ORDER_ID_RE.search(query):
        return False, "order_specific", ""
    return True, None, query.strip()


def build_scope_hash(
    *,
    team_id: str,
    route_name: str,
    policy_revision: int,
    prompt_slug: str | None,
    prompt_version: int | None,
    model_alias: str,
    system_text: str,
    embedding_backend: str,
    generation_settings: dict[str, Any] | None = None,
    knowledge_revision: str = "none",
    safety_revision: str = "default",
    locale: str = "en",
) -> str:
    payload = {
        "team_id": team_id,
        "route": route_name,
        "policy_rev": policy_revision,
        "prompt_slug": prompt_slug or "",
        "prompt_version": prompt_version or 0,
        "model_alias": model_alias,
        "system": sha256_text(system_text),
        "embedder": embedding_backend,
        "generation": generation_settings or {},
        "knowledge_rev": knowledge_revision,
        "safety_rev": safety_revision,
        "locale": locale,
    }
    return sha256_text(json.dumps(payload, sort_keys=True))


_REFUSAL_PATTERNS = (
    "i cannot help", "i can't help", "i am unable", "i'm unable", "as an ai",
    "i won't", "i will not provide", "cannot assist", "can't assist",
)


def response_is_cache_safe(answer: str) -> bool:
    """Only cache bounded, non-refusal answers that contain no detectable PII."""
    from services.gateway.guardrails import redact_text

    if not answer or len(answer) > 4000:
        return False
    low = answer.lower()
    if any(p in low for p in _REFUSAL_PATTERNS):
        return False
    redacted, counts = redact_text(answer)
    return not counts and redacted == answer


def lookup_cache(
    db: TomatoDB,
    *,
    team_id: str,
    scope_hash: str,
    query: str,
    threshold: float,
    now: float | None = None,
) -> dict[str, Any] | None:
    ts = time.time() if now is None else now
    slot_hash = extract_slot_signature(query)
    qvec = embed_text_384(query)
    store = select_store(db)
    hits = store.lookup(
        team_id=team_id, scope_hash=scope_hash, slot_hash=slot_hash,
        query_vec=qvec, threshold=threshold, now=ts,
    )
    if not hits:
        return None
    best = hits[0]
    if len(hits) >= 2 and hits[1]["row"]["answer"] != best["row"]["answer"]:
        return None
    return {
        "id": best["row"]["id"],
        "provider": best["row"]["provider"],
        "model_alias": best["row"]["model_alias"],
        "answer": best["row"]["answer"],
        "similarity": round(float(best["similarity"]), 4),
    }


async def lookup_cache_async(
    db: TomatoDB,
    *,
    team_id: str,
    scope_hash: str,
    query: str,
    threshold: float,
    now: float | None = None,
) -> dict[str, Any] | None:
    """Async wrapper so synchronous/pgvector cache queries stay off the event loop."""
    return await asyncio.to_thread(
        lookup_cache, db, team_id=team_id, scope_hash=scope_hash,
        query=query, threshold=threshold, now=now,
    )


def store_cache(
    db: TomatoDB,
    *,
    team_id: str,
    scope_hash: str,
    query: str,
    provider: str,
    model_alias: str,
    answer: str,
    ttl_seconds: int,
    prompt_revision: int = 1,
    now: float | None = None,
) -> None:
    if not answer or not answer.strip():
        return
    ts = time.time() if now is None else now
    slot_hash = extract_slot_signature(query)
    vec = embed_text_384(query)
    row = {
        "id": f"sc_{uuid.uuid4().hex[:12]}",
        "team_id": team_id,
        "scope_hash": scope_hash,
        "slot_hash": slot_hash,
        "provider": provider,
        "model_alias": model_alias,
        "answer": answer,
        "vector": vec.tolist(),
        "prompt_revision": prompt_revision,
        "expires_at": ts + ttl_seconds,
        "created_at": str(ts),
    }
    store = select_store(db)
    store.insert(row)


async def store_cache_async(
    db: TomatoDB,
    *,
    team_id: str,
    scope_hash: str,
    query: str,
    provider: str,
    model_alias: str,
    answer: str,
    ttl_seconds: int,
    prompt_revision: int = 1,
    now: float | None = None,
) -> None:
    """Async wrapper so cache writes never stall the event loop."""
    await asyncio.to_thread(
        store_cache, db, team_id=team_id, scope_hash=scope_hash, query=query,
        provider=provider, model_alias=model_alias, answer=answer,
        ttl_seconds=ttl_seconds, prompt_revision=prompt_revision, now=now,
    )
