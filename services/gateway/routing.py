"""M2 + B2: Routing policies (cheapest, fastest, best_quality), unknown model handling, and sticky A/B assignment."""
from __future__ import annotations

import hashlib
from typing import Any

from packages.contracts.config import ModelCatalogEntry
from packages.contracts.models import NormalizedUsage, compute_cost_inr


def assign_ab_variant(team_id: str, experiment_id: str, session_id: str, split_ratio: float = 0.5) -> str:
    """Deterministic keyed assignment ensuring a session never flips variants."""
    digest = hashlib.sha256(f"{team_id}:{experiment_id}:{session_id}".encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:4], "big") / float(2**32)
    return "A" if bucket < split_ratio else "B"


def rank_candidates(
    models: list[ModelCatalogEntry],
    *,
    policy: str,
    allowed_providers: list[str],
    provider_order: list[str] | None = None,
    requested_model: str = "auto",
    estimated_input_tokens: int = 100,
    expected_output_tokens: int = 256,
    usd_inr: float = 84.0,
    require_tools: bool = False,
    require_streaming: bool = False,
    strict_model_pin: bool = False,
    latency_stats: dict[str, float] | None = None,
) -> tuple[list[ModelCatalogEntry], list[dict[str, str]]]:
    """Filter and rank model candidates according to policy.

    Every unrecognized model name (e.g. 'auto', 'unknown-model-123') routes via the
    team's policy and is never sent upstream.
    """
    allowed_set = set(allowed_providers)
    exclusions: list[dict[str, str]] = []
    eligible: list[ModelCatalogEntry] = []

    known_match = next(
        (m for m in models if requested_model in (m.alias, m.upstream_id)),
        None,
    )

    for m in models:
        if m.provider not in allowed_set:
            exclusions.append({"model": m.alias, "reason": "provider_not_allowed"})
            continue
        if require_tools and not m.supports_tools:
            exclusions.append({"model": m.alias, "reason": "tools_unsupported"})
            continue
        if require_streaming and not m.supports_streaming:
            exclusions.append({"model": m.alias, "reason": "streaming_unsupported"})
            continue
        if strict_model_pin and known_match and m.alias != known_match.alias:
            exclusions.append({"model": m.alias, "reason": "strict_pin"})
            continue
        eligible.append(m)

    if not eligible:
        return [], exclusions

    order_map = {p: i for i, p in enumerate(provider_order or [])}
    latency_stats = latency_stats or {}

    def _cost_key(m: ModelCatalogEntry) -> tuple[float, int]:
        u = NormalizedUsage(
            prompt_tokens=estimated_input_tokens,
            completion_tokens=expected_output_tokens,
            total_tokens=estimated_input_tokens + expected_output_tokens,
            estimated=True,
        )
        return (compute_cost_inr(u, m.pricing_per_million.model_dump(), usd_inr, m.currency), m.priority)

    def _latency_key(m: ModelCatalogEntry) -> tuple[float, int]:
        return (latency_stats.get(m.alias, float(m.latency_seed_ms)), m.priority)

    def _quality_key(m: ModelCatalogEntry) -> tuple[int, int]:
        return (-m.quality_rank, m.priority)

    if policy == "fastest":
        eligible.sort(key=_latency_key)
    elif policy == "best_quality":
        eligible.sort(key=_quality_key)
    else:
        eligible.sort(key=_cost_key)

    # If a team configured an explicit preferred provider order, honor it as a tie-breaker/boost
    if provider_order and not strict_model_pin:
        eligible.sort(key=lambda m: order_map.get(m.provider, 99))

    # If caller explicitly named a known, allowed model, put it first while keeping fallback behind it
    if known_match and not strict_model_pin and known_match in eligible:
        eligible.remove(known_match)
        eligible.insert(0, known_match)

    return eligible, exclusions
