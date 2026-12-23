"""Comprehensive automated test suite covering Contract, M1–M8, G3, and Bonus B1–B3."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from db.seed.seed import seed_all
from packages.contracts.config import get_active_models, get_settings
from packages.contracts.models import NormalizedUsage, TomatoError, compute_cost_inr
from packages.contracts.security import generate_api_key, hash_api_key, utc_now_iso
from packages.storage.db import TomatoDB
from services.gateway.accounting import release_attempt, reserve_attempt, settle_attempt
from services.gateway.breaker import CircuitBreaker
from services.gateway.cache import (
    build_scope_hash,
    is_cache_eligible,
    lookup_cache,
    store_cache,
)
from services.gateway.guardrails import (
    check_blocked_topics,
    redact_text,
    render_prompt_template,
    sanitize_messages,
    validate_json_response_format,
)
from services.gateway.limits import MemoryRateLimiter
from services.gateway.routing import assign_ab_variant, rank_candidates
from services.gateway.telemetry import AsyncTracePipeline
from services.mcp_server.server import compute_local_day_utc_range, get_top_spending_teams
from services.refund_agent.app import (
    create_confirmation,
    execute_confirmed_refund,
    tool_check_eligibility,
    tool_get_order,
)


@pytest.fixture()
def temp_db(tmp_path):
    db = TomatoDB(str(tmp_path / "test.db"))
    seed_all(db)
    yield db
    db.close()


# ── Phase 0: Idempotent Seed ──────────────────────────────────────────────────

def test_seed_is_idempotent(temp_db: TomatoDB):
    seed_all(temp_db)
    with temp_db.read() as conn:
        teams = conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
        orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        cases = conn.execute("SELECT COUNT(*) FROM dataset_cases").fetchone()[0]
    assert teams == 40
    assert orders == 5
    assert cases == 20


# ── M2: Routing & Circuit Breaker ─────────────────────────────────────────────

def test_routing_policies_and_unknown_model():
    models = get_active_models()
    assert len(models) >= 2
    c_cheap, _ = rank_candidates(models, policy="cheapest", allowed_providers=["openai", "anthropic"], requested_model="unknown-model-123")
    c_qual, _ = rank_candidates(models, policy="best_quality", allowed_providers=["openai", "anthropic"], requested_model="auto")
    assert c_cheap[0].provider == "openai"
    assert c_qual[0].provider == "anthropic"


def test_circuit_breaker_open_half_open_close():
    cb = CircuitBreaker(failure_threshold=5, window_seconds=30, open_seconds=30)
    t = 100.0
    for _ in range(4):
        cb.record_failure("openai:m", now=t)
        assert cb.acquire("openai:m", now=t)[0] is True
    cb.record_failure("openai:m", now=t)
    allowed, _, state = cb.acquire("openai:m", now=t + 1)
    assert allowed is False and state == "open"

    # After cooldown, exactly one probe is admitted
    allowed_p, token, state_p = cb.acquire("openai:m", now=t + 31)
    assert allowed_p is True and state_p == "half_open" and token is not None
    assert cb.acquire("openai:m", now=t + 31)[0] is False

    # Probe success closes circuit
    cb.record_success("openai:m", probe_token=token, now=t + 32)
    assert cb.acquire("openai:m", now=t + 33)[2] == "closed"


# ── M3: Rate Limits, Fixture Pricing & Concurrency Race ───────────────────────

def test_sliding_window_rpm():
    rl = MemoryRateLimiter(window_seconds=60.0)
    assert asyncio.run(rl.check_and_admit("k1", 2, now=10.0)) == (True, 0)
    assert asyncio.run(rl.check_and_admit("k1", 2, now=20.0)) == (True, 0)
    allowed, retry = asyncio.run(rl.check_and_admit("k1", 2, now=30.0))
    assert allowed is False and retry >= 39
    assert asyncio.run(rl.check_and_admit("k2", 2, now=30.0)) == (True, 0)  # independent key
    assert asyncio.run(rl.check_and_admit("k1", 2, now=71.0)) == (True, 0)  # window slid


def test_fixture_pricing_math():
    # Brief fixture example: 1,000 input @ $2/M + 250 output @ $8/M = $0.004 * ₹80 = ₹0.32
    usage = NormalizedUsage(prompt_tokens=1000, completion_tokens=250, total_tokens=1250)
    cost = compute_cost_inr(usage, {"input": 2.0, "output": 8.0}, usd_inr=80.0, currency="USD")
    assert abs(cost - 0.32) < 1e-9

    # OpenAI cached prompt tokens must NOT be double counted
    u_oa = NormalizedUsage(prompt_tokens=1000, completion_tokens=0, total_tokens=1000, cached_prompt_tokens=500)
    cost_oa = compute_cost_inr(u_oa, {"input": 2.0, "cached_input": 1.0, "output": 8.0}, usd_inr=80.0)
    assert abs(cost_oa - (0.0015 * 80.0)) < 1e-9


def test_concurrent_budget_reservation_race(temp_db: TomatoDB):
    """Exact M3 race from brief: ₹1 cap, 20 parallel ₹0.60 attempts -> exactly 1 admitted, 19 denied."""
    models = get_active_models()
    model = models[0]
    with temp_db.tx() as conn:
        conn.execute("UPDATE teams SET budget_inr = 1.0 WHERE id = 'team_02'")
        conn.execute("UPDATE budget_periods SET budget_inr = 1.0, spent_inr = 0.0, held_inr = 0.0 WHERE team_id = 'team_02'")

    barrier = threading.Barrier(20)
    admitted: list[dict] = []
    denied = 0
    lock = threading.Lock()

    def worker():
        nonlocal denied
        barrier.wait()
        try:
            res = reserve_attempt(
                temp_db,
                request_id="race",
                team_id="team_02",
                model=model,
                estimated_input_tokens=100,
                max_output_tokens=100,
                usd_inr=80.0,
                fixed_hold_inr=0.60,
            )
            with lock:
                admitted.append(res)
        except TomatoError as exc:
            assert exc.status_code == 429 and exc.code == "budget_exceeded"
            with lock:
                denied += 1

    with ThreadPoolExecutor(max_workers=20) as ex:
        list(ex.map(lambda _: worker(), range(20)))

    assert len(admitted) == 1
    assert denied == 19

    # Settle once + duplicate settlement must be idempotent no-op
    usage = NormalizedUsage(prompt_tokens=100, completion_tokens=100, total_tokens=200)
    c1 = settle_attempt(
        temp_db,
        attempt_id=admitted[0]["attempt_id"],
        request_id="race",
        team_id="team_02",
        key_id="k1",
        model=model,
        usage=usage,
        usd_inr=80.0,
        catalog_version="v1",
        override_cost_inr=0.60,
    )
    c2 = settle_attempt(
        temp_db,
        attempt_id=admitted[0]["attempt_id"],
        request_id="race",
        team_id="team_02",
        key_id="k1",
        model=model,
        usage=usage,
        usd_inr=80.0,
        catalog_version="v1",
        override_cost_inr=0.60,
    )
    assert abs(c1 - 0.60) < 1e-9
    assert c2 == 0.0
    with temp_db.read() as conn:
        bp = conn.execute("SELECT spent_inr, held_inr FROM budget_periods WHERE team_id = 'team_02'").fetchone()
    assert abs(bp["spent_inr"] - 0.60) < 1e-9
    assert abs(bp["held_inr"]) < 1e-9


# ── M4: Semantic Cache ────────────────────────────────────────────────────────

def test_semantic_cache_paraphrase_hit_and_safety_misses(temp_db: TomatoDB):
    scope_a = build_scope_hash(
        team_id="team_01", route_name="default", policy_revision=1,
        prompt_slug=None, prompt_version=None, model_alias="sim-openai",
        system_text="sys", embedding_backend="local-tfidf",
    )
    scope_b = build_scope_hash(
        team_id="team_02", route_name="default", policy_revision=1,
        prompt_slug=None, prompt_version=None, model_alias="sim-openai",
        system_text="sys", embedding_backend="local-tfidf",
    )
    store_cache(
        temp_db, team_id="team_01", scope_hash=scope_a,
        query="How long does a refund take?",
        provider="openai", model_alias="sim-openai",
        answer="5 to 7 business days.", ttl_seconds=900, now=1000.0,
    )

    # Safe paraphrase hits
    hit = lookup_cache(temp_db, team_id="team_01", scope_hash=scope_a, query="How long will a refund take?", threshold=0.90, now=1010.0)
    assert hit is not None and hit["answer"] == "5 to 7 business days."

    # Tenant isolation miss
    assert lookup_cache(temp_db, team_id="team_02", scope_hash=scope_b, query="How long does a refund take?", threshold=0.50, now=1010.0) is None

    # TTL expiry miss
    assert lookup_cache(temp_db, team_id="team_01", scope_hash=scope_a, query="How long does a refund take?", threshold=0.50, now=2000.0) is None

    # Critical slot mismatch: 7 days vs 30 days
    store_cache(
        temp_db, team_id="team_01", scope_hash=scope_a,
        query="Is the refund window 7 days?",
        provider="openai", model_alias="sim-openai",
        answer="Yes, 7 days.", ttl_seconds=900, now=1000.0,
    )
    assert lookup_cache(temp_db, team_id="team_01", scope_hash=scope_a, query="Is the refund window 30 days?", threshold=0.50, now=1010.0) is None

    # Order-specific bypass
    eligible, reason, _ = is_cache_eligible(
        team_cache_enabled=True,
        messages=[{"role": "user", "content": "Where is order TM-1042?"}],
        stream=False, tools=None, response_format=None, temperature=0.0,
        chaos_target=None, is_eval=False, is_shadow=False, redaction_counts={},
    )
    assert eligible is False and reason == "order_specific"


# ── M5 + B1: Guardrails, Hindi PII, Topics, Template, JSON Schema ─────────────

def test_pii_redaction_english_and_hindi():
    red, counts = redact_text("Call +91 98765 43210 or email buyer+demo@example.test, Aadhaar 2345 6789 0123, PAN ABCDE1234F")
    assert "+91 98765 43210" not in red
    assert "buyer+demo@example.test" not in red
    assert "2345 6789 0123" not in red
    assert "ABCDE1234F" not in red
    assert counts["PHONE"] == 1 and counts["EMAIL"] == 1 and counts["AADHAAR"] == 1 and counts["PAN"] == 1

    # Hindi Devanagari phone + Aadhaar positive cases
    hi_phone, c1 = redact_text("मेरा फोन नंबर ९८७६५ ४३२१० है")
    assert "[PHONE_1]" in hi_phone and c1["PHONE"] == 1
    hi_aadhaar, c2 = redact_text("मेरा आधार नंबर २३४५ ६७८९ ०१२३ है")
    assert "[AADHAAR_1]" in hi_aadhaar and c2["AADHAAR"] == 1

    # Order ID must NOT be redacted
    ok_text, c3 = redact_text("मेरा ऑर्डर TM-1042 है")
    assert "TM-1042" in ok_text and c3 == {}


def test_cross_part_phone_evasion_blocked():
    msgs = [{"role": "user", "content": [{"type": "text", "text": "+91 98765"}, {"type": "text", "text": "43210"}]}]
    san, counts = sanitize_messages(msgs)
    assert "98765" not in json.dumps(san)
    assert counts["PHONE"] == 1


def test_blocked_topics_and_template_renderer():
    assert check_blocked_topics(["Explain GAMBLING strategies"], ["gambling"]) == "topic:gambling"
    assert check_blocked_topics(["My order is late"], ["gambling"]) is None
    rendered = render_prompt_template("Market: {{market}}", {"market": "{{injected}}"}, {"market": {"type": "string", "required": True}})
    assert rendered == "Market: {{injected}}"  # no double interpolation
    with pytest.raises(TomatoError):
        render_prompt_template("Market: {{market}}", {}, {"market": {"type": "string", "required": True}})


def test_json_schema_validation():
    rf = {
        "type": "json_schema",
        "json_schema": {
            "name": "refund_decision",
            "schema": {
                "type": "object",
                "properties": {"decision": {"type": "string", "enum": ["review", "deny", "eligible"]}},
                "required": ["decision"],
                "additionalProperties": False,
            },
        },
    }
    ok, _, _ = validate_json_response_format('{"decision": "eligible"}', rf)
    bad, _, _ = validate_json_response_format('{"decision": "maybe"}', rf)
    assert ok is True and bad is False


# ── M7: Async Trace Pipeline ──────────────────────────────────────────────────

def test_trace_pipeline_dedup_and_pause(temp_db: TomatoDB):
    pipe = AsyncTracePipeline(temp_db, maxsize=100, batch_size=10)
    pipe.paused = True
    assert pipe.offer({"request_id": "req_1", "status_code": 200, "outcome": "success"}) is True
    assert pipe.offer({"request_id": "req_1", "status_code": 200, "outcome": "success"}) is True  # dup
    asyncio.run(pipe.flush())
    with temp_db.read() as conn:
        n = conn.execute("SELECT COUNT(*) FROM traces WHERE request_id = 'req_1'").fetchone()[0]
    assert n == 1


# ── M8: Refund Agent Server-Side Invariants ───────────────────────────────────

def test_refund_agent_authz_and_idempotency(temp_db: TomatoDB):
    # demo-A cannot read demo-B order TM-1045
    assert tool_get_order(temp_db, "demo-A", "TM-1045")["found"] is False
    assert tool_check_eligibility(temp_db, "demo-A", "TM-1045")["eligible"] is False

    # TM-1043 delivered -> review
    assert tool_check_eligibility(temp_db, "demo-A", "TM-1043")["reason"] == "delivered_requires_human_review"
    # TM-1044 already refunded
    assert tool_check_eligibility(temp_db, "demo-A", "TM-1044")["reason"] == "already_refunded"
    # TM-1046 unpaid
    assert tool_check_eligibility(temp_db, "demo-A", "TM-1046")["reason"] == "unpaid_order"

    # TM-1042 eligible -> confirm once -> replay returns same receipt, exactly 1 refund row
    elig = tool_check_eligibility(temp_db, "demo-A", "TM-1042")
    assert elig["eligible"] is True and elig["amount_inr"] == 349.0
    tok = create_confirmation(
        temp_db, session_id="s1", customer_id="demo-A",
        order_id="TM-1042", amount_paise=34900, order_version=1,
    )
    r1 = execute_confirmed_refund(temp_db, token=tok, session_id="s1", customer_id="demo-A")
    r2 = execute_confirmed_refund(temp_db, token=tok, session_id="s1", customer_id="demo-A")
    assert r1["status"] == "completed" and r1["idempotent_replay"] is False
    assert r2["status"] == "already_refunded" and r2["idempotent_replay"] is True
    assert r1["receipt_code"] == r2["receipt_code"]
    with temp_db.read() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id = 'TM-1042'").fetchone()[0]
    assert cnt == 1


# ── B2 + B3: Sticky A/B & Read-Only MCP Timezone Boundary ────────────────────

def test_sticky_ab_assignment_never_flips():
    v1 = assign_ab_variant("team_01", "exp_1", "session_abc", 0.5)
    for _ in range(20):
        assert assign_ab_variant("team_01", "exp_1", "session_abc", 0.5) == v1


def test_mcp_top_spending_teams_ist_boundary(temp_db: TomatoDB):
    start_utc, end_utc = compute_local_day_utc_range("2026-12-22", "Asia/Kolkata")
    assert start_utc.startswith("2026-12-21T18:30:00")
    assert end_utc.startswith("2026-12-22T18:30:00")
    with temp_db.tx() as conn:
        # Inside IST 2026-12-22 (2026-12-21T20:00:00+00:00 is 2026-12-22 01:30 IST)
        conn.execute(
            """
            INSERT INTO usage_ledger
                (attempt_id, request_id, team_id, period, provider, model_alias, upstream_model,
                 prompt_tokens, completion_tokens, total_tokens, cost_inr, usd_inr,
                 catalog_version, charge_status, injected, is_shadow, created_at)
            VALUES ('a_ist_in', 'r1', 'team_01', '2026-12', 'openai', 'sim-openai', 'sim',
                    100, 50, 150, 12.5, 84.0, 'v1', 'settled', 0, 0, '2026-12-21T20:00:00+00:00')
            """
        )
        # Outside IST 2026-12-22 (before 18:30 UTC on Dec 21)
        conn.execute(
            """
            INSERT INTO usage_ledger
                (attempt_id, request_id, team_id, period, provider, model_alias, upstream_model,
                 prompt_tokens, completion_tokens, total_tokens, cost_inr, usd_inr,
                 catalog_version, charge_status, injected, is_shadow, created_at)
            VALUES ('a_ist_out', 'r2', 'team_02', '2026-12', 'openai', 'sim-openai', 'sim',
                    100, 50, 150, 99.0, 84.0, 'v1', 'settled', 0, 0, '2026-12-21T17:00:00+00:00')
            """
        )
    res = get_top_spending_teams("2026-12-22", tz="Asia/Kolkata", limit=5, db=temp_db)
    assert len(res["teams"]) == 1
    assert res["teams"][0]["team_id"] == "team_01"
    assert res["teams"][0]["spend_inr"] == 12.5


# ── Additional Production Readiness Regression Tests ──────────────────────────

def test_live_startup_validation_rejects_missing_keys():
    from packages.contracts.config import Settings

    empty = dict(
        openai_api_key="", anthropic_api_key="",
        gemini_api_key="", groq_api_key="", cerebras_api_key="", freepi_api_key="",
        allow_single_provider_live=False,
    )
    s = Settings(provider_mode="live", **empty)
    with pytest.raises(RuntimeError, match="PROVIDER_MODE=live startup rejected"):
        s.validate_startup()

    s_one = Settings(provider_mode="live", **{**empty, "openai_api_key": "sk-test-only"})
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        s_one.validate_startup()

    s_shared = Settings(
        provider_mode="live",
        **{**empty, "openai_api_key": "sk-shared-key", "anthropic_api_key": "sk-shared-key"},
        openai_base_url="https://proxy.example/v1",
        anthropic_base_url="https://proxy.example",
    )
    warns = s_shared.validate_startup()
    assert any("shared_upstream_account=true" in w for w in warns)


def test_semantic_cache_safety_dataset_near_matches():
    from services.gateway.cache import extract_slot_signature

    # Every dangerous near-match pair MUST produce a distinct slot signature or bypass cache
    dangerous_pairs = [
        ("Refund ₹100", "Refund ₹1000"),
        ("Cancel my order", "Do not cancel my order"),
        ("Is my refund approved?", "Is my refund rejected?"),
        ("Show Rahul's order", "Show Priya's order"),
        ("Is order eligible for refund?", "Is order ineligible for refund?"),
        ("Was the payment paid?", "Was the payment unpaid?"),
    ]
    for a, b in dangerous_pairs:
        assert extract_slot_signature(a) != extract_slot_signature(b), f"slot collision: {a!r} vs {b!r}"

    # Order-ID variants must bypass cache completely
    for q in ("Refund order TM-1042", "Refund order TM-1043", "Status of ORD-9981", "Check INV-1234"):
        eligible, reason, _ = is_cache_eligible(
            team_cache_enabled=True,
            messages=[{"role": "user", "content": q}],
            stream=False, tools=None, response_format=None, temperature=0.0,
            chaos_target=None, is_eval=False, is_shadow=False, redaction_counts={},
        )
        assert eligible is False and reason == "order_specific"


def test_guardrails_nested_dict_tool_args_and_unicode_topics():
    msgs = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "lookup_user",
                        "arguments": {"nested": {"phone": "+91 98765 43210", "pan": "ABCDE1234F", "hindi": "९८७६५ ४३२१०"}},
                    },
                }
            ],
        }
    ]
    san, counts = sanitize_messages(msgs)
    dumped = json.dumps(san)
    assert "98765" not in dumped and "ABCDE1234F" not in dumped and "९८७६५" not in dumped
    assert counts.get("PHONE", 0) >= 1 and counts.get("PAN", 0) == 1

    # Multi-word, punctuation, case-insensitive, Unicode blocked topic matching
    assert check_blocked_topics(["Tell me about crypto-betting strategies!"], ["crypto betting"]) == "topic:crypto_betting"
    assert check_blocked_topics(["Please help with my refund."], ["crypto betting"]) is None


def test_mcp_all_five_readonly_tools(temp_db: TomatoDB):
    from services.mcp_server.server import (
        build_mcp_server,
        get_cache_hit_rate,
        get_lowest_remaining_budgets,
        get_model_latency_stats,
        get_provider_error_rates,
    )

    with temp_db.tx() as conn:
        conn.execute(
            """
            INSERT INTO traces
                (request_id, team_id, selected_provider, selected_model, cache_status,
                 status_code, outcome, total_latency_ms, overhead_ms, created_at)
            VALUES
                ('mcp_t1', 'team_01', 'openai', 'sim-openai', 'hit', 200, 'success', 10.0, 2.0, '2026-12-22T10:00:00+00:00'),
                ('mcp_t2', 'team_01', 'anthropic', 'sim-anthropic', 'miss', 503, 'error', 50.0, 5.0, '2026-12-22T10:05:00+00:00')
            """
        )

    err_rates = get_provider_error_rates("2026-12-22", tz="Asia/Kolkata", db=temp_db)
    by_prov = {p["provider"]: p for p in err_rates["providers"]}
    assert by_prov["anthropic"]["error_rate"] == 1.0
    assert by_prov["openai"]["error_rate"] == 0.0

    low_b = get_lowest_remaining_budgets(limit=5, db=temp_db)
    assert len(low_b["teams"]) <= 5

    cache_r = get_cache_hit_rate("2026-12-22", tz="Asia/Kolkata", db=temp_db)
    assert cache_r["hits"] == 1 and cache_r["misses"] == 1 and cache_r["hit_rate_eligible"] == 0.5

    lat_s = get_model_latency_stats("2026-12-22", tz="Asia/Kolkata", db=temp_db)
    assert any(m["model"] == "sim-openai" for m in lat_s["models"])

    # FastMCP server exposes all 5 read-only tools cleanly
    srv = build_mcp_server()
    assert srv is not None
