from __future__ import annotations

import json
from typing import Any

from packages.contracts.config import get_settings
from packages.contracts.security import (
    current_period,
    generate_api_key,
    hash_api_key,
    sha256_text,
    utc_now_iso,
)
from packages.storage.db import TomatoDB, get_db

# 20 reviewed synthetic classification cases for M6 2x2 evaluation
SUPPORT_TRIAGE_CASES: list[dict[str, str]] = [
    {"key": "c01", "text": "Please give me my money back for the cancelled order.", "gold": "refund", "split": "eval"},
    {"key": "c02", "text": "When will my lunch arrive?", "gold": "delivery", "split": "eval"},
    {"key": "c03", "text": "My food is late. I want my money back.", "gold": "refund", "split": "eval"},
    {"key": "c04", "text": "My order was late, but I do not want a refund. Where is it?", "gold": "delivery", "split": "eval"},
    {"key": "c05", "text": "How do I update my saved address?", "gold": "other", "split": "eval"},
    {"key": "c06", "text": "Cancel failed and I was charged twice. Refund please.", "gold": "refund", "split": "eval"},
    {"key": "c07", "text": "Is the rider near my building?", "gold": "delivery", "split": "eval"},
    {"key": "c08", "text": "How do I apply a promo code to my account?", "gold": "other", "split": "eval"},
    {"key": "c09", "text": "I never received my order. Reverse the payment.", "gold": "refund", "split": "eval"},
    {"key": "c10", "text": "Tracking link says preparing for 40 minutes.", "gold": "delivery", "split": "eval"},
    {"key": "c11", "text": "Can you resend my GST invoice?", "gold": "other", "split": "eval"},
    {"key": "c12", "text": "The order was cancelled by the restaurant. Return my ₹349.", "gold": "refund", "split": "eval"},
    {"key": "c13", "text": "Where is order TM-1099 right now?", "gold": "delivery", "split": "eval"},
    {"key": "c14", "text": "Change my email notification preferences.", "gold": "other", "split": "eval"},
    {"key": "c15", "text": "Not asking for money back, just ETA please.", "gold": "delivery", "split": "eval"},
    {"key": "c16", "text": "Missing two items, please issue a refund.", "gold": "refund", "split": "eval"},
    {"key": "c17", "text": "Do you support dark mode in the mobile app?", "gold": "other", "split": "holdout"},
    {"key": "c18", "text": "My payment went through after cancellation. Credit my card.", "gold": "refund", "split": "holdout"},
    {"key": "c19", "text": "Driver has not moved on the map for 15 minutes.", "gold": "delivery", "split": "holdout"},
    {"key": "c20", "text": "I want to delete my saved payment card.", "gold": "other", "split": "holdout"},
]

MOCK_ORDERS: list[dict[str, Any]] = [
    {
        "order_id": "TM-1042",
        "customer_id": "demo-A",
        "amount_paise": 34900,
        "payment_status": "paid",
        "order_status": "cancelled",
        "delivery_status": "undelivered",
        "item_summary": "Paneer Tikka Bowl + Garlic Naan",
    },
    {
        "order_id": "TM-1043",
        "customer_id": "demo-A",
        "amount_paise": 49900,
        "payment_status": "paid",
        "order_status": "completed",
        "delivery_status": "delivered",
        "item_summary": "Family Biryani Combo",
    },
    {
        "order_id": "TM-1044",
        "customer_id": "demo-A",
        "amount_paise": 19900,
        "payment_status": "refunded",
        "order_status": "cancelled",
        "delivery_status": "undelivered",
        "item_summary": "Masala Dosa + Filter Coffee",
    },
    {
        "order_id": "TM-1045",
        "customer_id": "demo-B",
        "amount_paise": 79900,
        "payment_status": "paid",
        "order_status": "cancelled",
        "delivery_status": "undelivered",
        "item_summary": "Sushi Platter Deluxe",
    },
    {
        "order_id": "TM-1046",
        "customer_id": "demo-A",
        "amount_paise": 24900,
        "payment_status": "unpaid",
        "order_status": "cancelled",
        "delivery_status": "undelivered",
        "item_summary": "Veg Hakka Noodles",
    },
]

SYNTHETIC_TEAM_NAMES = [
    "Checkout", "Search", "Support-Bot", "Logistics", "Fraud-Ops",
    "Payments", "Growth", "Retention", "Merchant-Help", "Catalog",
    "Discovery", "Notifications", "Loyalty", "Subscriptions", "Ads-Platform",
    "Partner-API", "Analytics", "Rider-Ops", "Menu-AI", "Voice-Support",
    "Claims", "Disputes", "Safety", "Onboarding", "Billing",
    "Pricing", "Promotions", "Reviews", "Chat-Core", "Feed-Rank",
    "Maps", "ETA-Engine", "Inventory", "Compliance", "Legal-Ops",
    "HR-Assist", "IT-Desk", "DevEx", "Refund-Agent-Team", "Eval-Runner-Team",
]


def seed_all(db: TomatoDB | None = None, reset_orders: bool = False) -> dict[str, Any]:
    """Idempotent seed: safe to run repeatedly without duplicate teams, orders, or datasets."""
    target = db or get_db()
    settings = get_settings()
    now = utc_now_iso()
    period = current_period()

    created_keys: dict[str, str] = {}

    with target.tx() as conn:
        active_providers = settings.configured_providers() or ["openai", "anthropic"]
        active_providers_json = json.dumps(active_providers)

        # 1. Seed 40 synthetic product teams
        for idx, name in enumerate(SYNTHETIC_TEAM_NAMES, start=1):
            team_id = f"team_{idx:02d}"
            slug = name.lower().replace(" ", "-")
            conn.execute(
                """
                INSERT OR IGNORE INTO teams
                    (id, name, slug, rpm_limit, token_budget, budget_inr,
                     blocked_topics_json, allowed_providers_json, default_policy,
                     cache_enabled, cache_threshold, cache_ttl_seconds,
                     is_eval_team, active_policy_rev, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'cheapest', 1, ?, ?, 0, 1, ?)
                """,
                (
                    team_id,
                    name,
                    slug,
                    settings.default_rpm,
                    settings.default_token_budget,
                    settings.default_budget_inr if idx <= 38 else 5000.0,
                    json.dumps(["gambling"] if slug == "support-bot" else []),
                    active_providers_json,
                    settings.cache_similarity_threshold,
                    settings.cache_ttl_seconds,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO budget_periods
                    (team_id, period, budget_inr, token_budget, spent_inr, held_inr, spent_tokens, held_tokens)
                VALUES (?, ?, ?, ?, 0.0, 0.0, 0, 0)
                """,
                (team_id, period, settings.default_budget_inr if idx <= 38 else 5000.0, settings.default_token_budget),
            )
            for route_name, policy in (("default", "cheapest"), ("support", "fastest"), ("classification", "best_quality")):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO route_policies
                        (id, team_id, route_name, revision, policy, provider_order_json,
                         prompt_slug, expected_output_tokens, is_active, created_at)
                    VALUES (?, ?, ?, 1, ?, ?, ?, 256, 1, ?)
                    """,
                    (
                        f"rp_{team_id}_{route_name}_v1",
                        team_id,
                        route_name,
                        policy,
                        active_providers_json,
                        "support-triage" if route_name == "classification" else None,
                        now,
                    ),
                )

        # 2. Seed prompts (support-triage v1 & v2, refund-assistant v1) on team_01 and team_39
        prompts_spec = [
            (
                "prm_support_triage_01",
                "team_01",
                "support-triage",
                "Classify customer messages for Indian market support.",
                [
                    (
                        1,
                        "Classify the customer message for market {{market}}. Return one label from refund, delivery or other.",
                        "",
                        {"market": {"type": "string", "required": True, "max_length": 16}},
                        "Initial baseline triage prompt",
                    ),
                    (
                        2,
                        "Classify the customer message for market {{market}}. A request to return money or reverse a charge is refund. A question about arrival or tracking is delivery. When both occur, an explicit request for money back takes priority. Otherwise use other. Return only the lowercase label.",
                        "",
                        {"market": {"type": "string", "required": True, "max_length": 16}},
                        "Priority rule for mixed refund + delivery intent",
                    ),
                ],
            ),
            (
                "prm_refund_agent_39",
                "team_39",
                "refund-assistant",
                "Grounded refund support agent prompt.",
                [
                    (
                        1,
                        "You are a Tomato AI support assistant for market {{market}}. Always check order status with get_order and eligibility with check_refund_eligibility before discussing refunds. Never claim a refund was issued without an authoritative receipt.",
                        "",
                        {"market": {"type": "string", "required": True, "max_length": 16}},
                        "Initial grounded refund assistant prompt",
                    ),
                ],
            ),
        ]
        for prm_id, team_id, slug, desc, versions in prompts_spec:
            conn.execute(
                """
                INSERT OR IGNORE INTO prompts (id, team_id, slug, description, active_version, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (prm_id, team_id, slug, desc, now),
            )
            for ver, sys_tpl, usr_tpl, schema, note in versions:
                checksum = sha256_text(f"{sys_tpl}|{usr_tpl}|{json.dumps(schema, sort_keys=True)}")
                conn.execute(
                    """
                    INSERT OR IGNORE INTO prompt_versions
                        (id, prompt_id, version, system_template, user_template,
                         variables_schema_json, author, change_note, checksum, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'seed', ?, ?, ?)
                    """,
                    (
                        f"{prm_id}_v{ver}",
                        prm_id,
                        ver,
                        sys_tpl,
                        usr_tpl,
                        json.dumps(schema),
                        note,
                        checksum,
                        now,
                    ),
                )

        # 3. Seed immutable 20-case support-triage dataset
        ds_id = "ds_support_triage_v1"
        ds_checksum = sha256_text(json.dumps(SUPPORT_TRIAGE_CASES, sort_keys=True))
        conn.execute(
            """
            INSERT OR IGNORE INTO datasets (id, name, description, checksum, created_at)
            VALUES (?, 'support-triage-v1', '20 reviewed synthetic classification cases (16 eval, 4 holdout)', ?, ?)
            """,
            (ds_id, ds_checksum, now),
        )
        for c in SUPPORT_TRIAGE_CASES:
            conn.execute(
                """
                INSERT OR IGNORE INTO dataset_cases
                    (id, dataset_id, case_key, input_text, variables_json, gold_label, split)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{ds_id}_{c['key']}",
                    ds_id,
                    c["key"],
                    c["text"],
                    json.dumps({"market": "IN"}),
                    c["gold"],
                    c["split"],
                ),
            )

        # 4. Seed mock orders (+ pre-existing refund for TM-1044)
        if reset_orders:
            conn.execute("DELETE FROM confirmations")
            conn.execute("DELETE FROM support_tickets")
            conn.execute("DELETE FROM refunds")
            conn.execute("DELETE FROM orders")

        for o in MOCK_ORDERS:
            conn.execute(
                """
                INSERT OR IGNORE INTO orders
                    (order_id, customer_id, amount_paise, payment_status, order_status,
                     delivery_status, item_summary, version, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    o["order_id"],
                    o["customer_id"],
                    o["amount_paise"],
                    o["payment_status"],
                    o["order_status"],
                    o["delivery_status"],
                    o["item_summary"],
                    now,
                ),
            )
        conn.execute(
            """
            INSERT OR IGNORE INTO refunds
                (id, order_id, customer_id, amount_paise, idempotency_key, status, receipt_code, created_at)
            VALUES ('ref_seed_1044', 'TM-1044', 'demo-A', 19900, 'idem_seed_TM-1044', 'completed', 'RCPT-1044-SEED', ?)
            """,
            (now,),
        )

        # 5. Provision deterministic demo/agent/eval keys if none exist for those teams
        for team_id, key_name, preset in (
            ("team_39", "refund-agent-key", settings.agent_gateway_key),
            ("team_40", "eval-runner-key", settings.eval_gateway_key),
        ):
            existing = conn.execute(
                "SELECT id FROM api_keys WHERE team_id = ? AND name = ? AND revoked_at IS NULL",
                (team_id, key_name),
            ).fetchone()
            if existing is None:
                if preset:
                    parts = preset.split("_", 2)
                    lookup = parts[1] if len(parts) >= 2 else sha256_text(preset)[:12]
                    plaintext = preset
                    masked = f"tmt_{lookup}_****"
                else:
                    plaintext, lookup, masked = generate_api_key("tmt")
                digest = hash_api_key(plaintext, settings.key_hash_pepper)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO api_keys
                        (id, team_id, lookup_id, key_digest, masked_prefix, name, rpm_limit, scopes_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 600, '["chat"]', ?)
                    """,
                    (f"key_{key_name}", team_id, lookup, digest, masked, key_name, now),
                )
                created_keys[key_name] = plaintext

        # 6. Seed one A/B experiment on team_01
        conn.execute(
            """
            INSERT OR IGNORE INTO ab_experiments
                (id, team_id, name, variant_a_provider, variant_b_provider, split_ratio, active, created_at)
            VALUES ('ab_default_01', 'team_01', 'OpenAI vs Anthropic Support Split', 'openai', 'anthropic', 0.5, 1, ?)
            """,
            (now,),
        )

    return {
        "teams_seeded": len(SYNTHETIC_TEAM_NAMES),
        "dataset_cases": len(SUPPORT_TRIAGE_CASES),
        "orders_seeded": len(MOCK_ORDERS),
        "keys_provisioned": list(created_keys.keys()),
    }


if __name__ == "__main__":
    import sys

    reset = "--reset-orders" in sys.argv
    result = seed_all(reset_orders=reset)
    print(json.dumps(result, indent=2))
