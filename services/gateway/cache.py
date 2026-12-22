"""M4: Semantic cache with 384-d cosine similarity, scope binding, and critical-slot guards."""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from typing import Any

import numpy as np
from packages.contracts.security import sha256_text
from packages.storage.db import TomatoDB

# Lightweight stopwords and synonyms for strong offline paraphrase matching
_STOPWORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "will", "would", "can", "could",
    "do", "does", "did", "to", "for", "of", "in", "on", "at", "by", "it", "my",
    "your", "please", "me", "i", "we", "you", "be", "have", "has", "had",
})

_SYNONYMS = {
    "take": "duration",
    "takes": "duration",
    "long": "duration",
    "days": "day",
    "refunds": "refund",
    "refunding": "refund",
    "orders": "order",
    "cancelled": "cancel",
    "canceled": "cancel",
    "cancelling": "cancel",
    "window": "period",
    "period": "period",
    "get": "receive",
    "receive": "receive",
}

_NEGATION_WORDS = frozenset({"not", "no", "never", "without", "undelivered", "unpaid", "non", "cant", "cannot"})
_INTENT_WORDS = frozenset({"when", "where", "how", "can", "why", "who", "what"})
_ORDER_ID_RE = re.compile(r"\bTM-\d{3,}\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")


def embed_text_384(text: str) -> np.ndarray:
    """Deterministic 384-dimensional normalized feature-hashed vector embedding.

    In Docker/prod with sentence-transformers installed, `all-MiniLM-L6-v2` produces
    384-d vectors through the exact same interface and cosine similarity math.
    """
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    filtered = [_SYNONYMS.get(t, t) for t in tokens if t not in _STOPWORDS]
    if not filtered:
        filtered = tokens or ["empty"]

    vec = np.zeros(384, dtype=np.float32)
    # Unigrams + bigrams + character trigrams for robust paraphrase similarity
    features: list[tuple[str, float]] = []
    for tok in filtered:
        features.append((f"w:{tok}", 2.0))
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append((f"c:{tok[i:i+3]}", 0.35))
    for i in range(len(filtered) - 1):
        features.append((f"b:{filtered[i]}_{filtered[i+1]}", 1.2))

    for feat, weight in features:
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % 384
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def extract_slot_signature(text: str) -> str:
    """Protect meaning: numbers, units, negation/polarity, state words, and question intent."""
    low = text.lower()
    tokens = re.findall(r"[a-z0-9]+", low)
    numbers = sorted(_NUMBER_RE.findall(low))
    negations = sorted(t for t in tokens if t in _NEGATION_WORDS)
    state_flags = sorted(t for t in tokens if t in {"delivered", "undelivered", "paid", "unpaid", "refunded", "cancelled"})
    intents = sorted(t for t in tokens[:3] if t in _INTENT_WORDS)
    # Distinguish "how long" (timing) vs "can i" (eligibility) vs "when" (timing)
    if "how long" in low or "when" in low:
        intent_bucket = "timing"
    elif "can i" in low or "eligible" in low:
        intent_bucket = "eligibility"
    else:
        intent_bucket = "general"
    sig = {
        "numbers": numbers,
        "negations": negations,
        "state": state_flags,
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
    }
    return sha256_text(json.dumps(payload, sort_keys=True))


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

    with db.read() as conn:
        rows = conn.execute(
            """
            SELECT id, provider, model_alias, answer, embedding_json
            FROM semantic_cache
            WHERE team_id = ? AND scope_hash = ? AND slot_hash = ? AND expires_at > ?
            """,
            (team_id, scope_hash, slot_hash, ts),
        ).fetchall()

    if not rows:
        return None

    scored: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        vec = np.array(json.loads(r["embedding_json"]), dtype=np.float32)
        sim = cosine_similarity(qvec, vec)
        scored.append((sim, dict(r)))
    scored.sort(key=lambda item: item[0], reverse=True)

    best_sim, best = scored[0]
    if best_sim < threshold:
        return None
    # Ambiguity check: if top 2 neighbors agree on similarity but disagree on answer, miss safely
    if len(scored) >= 2 and scored[1][0] >= threshold and scored[1][1]["answer"] != best["answer"]:
        return None
    return {
        "id": best["id"],
        "provider": best["provider"],
        "model_alias": best["model_alias"],
        "answer": best["answer"],
        "similarity": round(float(best_sim), 4),
    }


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
    with db.tx() as conn:
        conn.execute(
            """
            INSERT INTO semantic_cache
                (id, team_id, scope_hash, slot_hash, provider, model_alias,
                 answer, embedding_json, prompt_revision, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"sc_{uuid.uuid4().hex[:12]}",
                team_id,
                scope_hash,
                slot_hash,
                provider,
                model_alias,
                answer,
                json.dumps([round(float(x), 6) for x in vec.tolist()]),
                prompt_revision,
                ts + ttl_seconds,
                str(ts),
            ),
        )
