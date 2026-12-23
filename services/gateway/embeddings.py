"""M4: Pinned sentence-transformers/all-MiniLM-L6-v2 embedder behind a bounded executor.

Degrades to a deterministic 384-d feature-hash embedder when the ONNX model is
unavailable, and always reports which backend produced a vector so a simulated
vector can never be mistaken for a real semantic embedding.
"""
from __future__ import annotations

import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

import numpy as np

EMBEDDING_DIM = 384
_PINNED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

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
    "get": "receive",
}


def _hash_embed(text: str) -> np.ndarray:
    """Deterministic fallback embedder using unigrams, bigrams and char trigrams."""
    import re

    tokens = re.findall(r"[a-z0-9]+", text.lower())
    filtered = [_SYNONYMS.get(t, t) for t in tokens if t not in _STOPWORDS] or tokens or ["empty"]
    vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
    features: list[tuple[str, float]] = []
    for tok in filtered:
        features.append((f"w:{tok}", 2.0))
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append((f"c:{tok[i:i + 3]}", 0.35))
    for i in range(len(filtered) - 1):
        features.append((f"b:{filtered[i]}_{filtered[i + 1]}", 1.2))
    for feat, weight in features:
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % EMBEDDING_DIM
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


class EmbeddingService:
    """Pinned local MiniLM embedder. Inference runs off the event loop."""

    def __init__(self, requested_backend: str = "auto", timeout_ms: int = 250) -> None:
        self.requested_backend = requested_backend
        self.timeout_seconds = max(0.01, timeout_ms / 1000.0)
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embed")
        self._model: Any | None = None
        self._backend = "uninitialized"
        self._degraded_reason: str | None = None
        self._init_time_ms: float | None = None

    # ── init ────────────────────────────────────────────────────────────────
    def warm(self) -> dict[str, Any]:
        with self._lock:
            if self._backend != "uninitialized":
                return self.status()
            start = time.monotonic()
            if self.requested_backend in ("auto", "minilm", "sentence-transformers"):
                try:
                    from fastembed import TextEmbedding

                    self._model = TextEmbedding(model_name=_PINNED_MODEL, cache_dir=None)
                    self._model.embed(["warm up question"])
                    self._backend = _PINNED_MODEL
                except Exception as exc:  # pragma: no cover - depends on local model cache
                    self._model = None
                    self._degraded_reason = f"{exc.__class__.__name__}: {str(exc)[:160]}"
                    self._backend = "hash-384-fallback"
            else:
                self._backend = "hash-384-fallback"
                self._degraded_reason = "backend disabled by configuration"
            self._init_time_ms = round((time.monotonic() - start) * 1000.0, 2)
            return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "requested": self.requested_backend,
            "backend": self._backend,
            "model": _PINNED_MODEL if self._model is not None else None,
            "dim": EMBEDDING_DIM,
            "init_ms": self._init_time_ms,
            "degraded_reason": self._degraded_reason,
        }

    @property
    def backend_id(self) -> str:
        return f"{self._backend}:{_PINNED_MODEL}" if self._model is not None else self._backend

    @property
    def real_model_loaded(self) -> bool:
        return self._model is not None

    # ── inference ───────────────────────────────────────────────────────────
    def _embed_sync(self, texts: list[str]) -> list[np.ndarray]:
        if self._model is not None:
            return [np.asarray(v, dtype=np.float32) for v in self._model.embed(texts)]
        return [_hash_embed(t) for t in texts]

    def embed_many(self, texts: list[str]) -> list[np.ndarray] | None:
        """Bounded embed. Returns None when the caller must degrade (cold/overloaded)."""
        if not texts:
            return []
        if self._backend == "uninitialized":
            self.warm()
        try:
            fut = self._pool.submit(self._embed_sync, texts)
            return fut.result(timeout=self.timeout_seconds)
        except FutureTimeout:
            return None
        except Exception:
            return None

    def embed_one(self, text: str) -> np.ndarray | None:
        out = self.embed_many([text])
        return out[0] if out else None

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


_EMBEDDER: EmbeddingService | None = None


def get_embedder() -> EmbeddingService:
    global _EMBEDDER
    if _EMBEDDER is None:
        from packages.contracts.config import get_settings

        s = get_settings()
        _EMBEDDER = EmbeddingService(s.embedding_backend, s.embedding_timeout_ms)
    return _EMBEDDER
