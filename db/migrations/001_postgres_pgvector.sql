-- Tomato AI Platform PostgreSQL + pgvector schema.
-- Kept type-compatible with the SQLite repository layer (TEXT timestamps/JSON,
-- DOUBLE PRECISION money, INTEGER booleans) plus a pgvector embedding column.
-- Safe to rerun: every statement is idempotent (IF NOT EXISTS).

CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    rpm_limit INTEGER NOT NULL DEFAULT 60,
    token_budget INTEGER NOT NULL DEFAULT 250000,
    budget_inr DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    blocked_topics_json TEXT NOT NULL DEFAULT '[]',
    allowed_providers_json TEXT NOT NULL DEFAULT '["openai","anthropic"]',
    default_policy TEXT NOT NULL DEFAULT 'cheapest',
    cache_enabled INTEGER NOT NULL DEFAULT 1,
    cache_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.93,
    cache_ttl_seconds INTEGER NOT NULL DEFAULT 900,
    is_eval_team INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NULL,
    active_policy_rev INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    lookup_id TEXT NOT NULL UNIQUE,
    key_digest TEXT NOT NULL UNIQUE,
    masked_prefix TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT 'default',
    rpm_limit INTEGER NOT NULL DEFAULT 60,
    scopes_json TEXT NOT NULL DEFAULT '["chat"]',
    revoked_at TEXT NULL,
    expires_at TEXT NULL,
    last_used_at TEXT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS route_policies (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    route_name TEXT NOT NULL,
    revision INTEGER NOT NULL,
    policy TEXT NOT NULL DEFAULT 'cheapest',
    provider_order_json TEXT NOT NULL DEFAULT '["openai","anthropic"]',
    prompt_slug TEXT NULL,
    expected_output_tokens INTEGER NOT NULL DEFAULT 256,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (team_id, route_name, revision)
);
CREATE TABLE IF NOT EXISTS budget_periods (
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    period TEXT NOT NULL,
    budget_inr DOUBLE PRECISION NOT NULL,
    token_budget INTEGER NOT NULL,
    spent_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    held_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    spent_tokens INTEGER NOT NULL DEFAULT 0,
    held_tokens INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (team_id, period)
);
CREATE TABLE IF NOT EXISTS reservations (
    attempt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    period TEXT NOT NULL,
    held_inr DOUBLE PRECISION NOT NULL,
    held_tokens INTEGER NOT NULL,
    status TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    created_at TEXT NOT NULL,
    settled_at TEXT NULL
);
CREATE TABLE IF NOT EXISTS usage_ledger (
    attempt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    key_id TEXT NULL,
    period TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    upstream_model TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL,
    completion_tokens INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL,
    cached_prompt_tokens INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr DOUBLE PRECISION NOT NULL,
    usd_inr DOUBLE PRECISION NOT NULL,
    catalog_version TEXT NOT NULL,
    charge_status TEXT NOT NULL,
    injected INTEGER NOT NULL DEFAULT 0,
    is_shadow INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS semantic_cache (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    scope_hash TEXT NOT NULL,
    slot_hash TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    answer TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    prompt_revision INTEGER NOT NULL DEFAULT 1,
    expires_at DOUBLE PRECISION NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sem_cache_lookup ON semantic_cache (team_id, scope_hash, slot_hash, expires_at);
CREATE TABLE IF NOT EXISTS prompts (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    active_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (team_id, slug)
);
CREATE TABLE IF NOT EXISTS prompt_versions (
    id TEXT PRIMARY KEY,
    prompt_id TEXT NOT NULL REFERENCES prompts(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    system_template TEXT NOT NULL,
    user_template TEXT NOT NULL DEFAULT '',
    variables_schema_json TEXT NOT NULL DEFAULT '{}',
    author TEXT NOT NULL DEFAULT 'admin',
    change_note TEXT NOT NULL DEFAULT '',
    checksum TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (prompt_id, version)
);
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    checksum TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dataset_cases (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    case_key TEXT NOT NULL,
    input_text TEXT NOT NULL,
    variables_json TEXT NOT NULL DEFAULT '{}',
    gold_label TEXT NOT NULL,
    split TEXT NOT NULL DEFAULT 'eval',
    UNIQUE (dataset_id, case_key)
);
CREATE TABLE IF NOT EXISTS eval_runs (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    dataset_id TEXT NOT NULL REFERENCES datasets(id),
    prompt_slug TEXT NOT NULL,
    version_a INTEGER NOT NULL,
    version_b INTEGER NOT NULL,
    model_a TEXT NOT NULL,
    model_b TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    seed INTEGER NOT NULL DEFAULT 42,
    total_cases INTEGER NOT NULL DEFAULT 0,
    completed_cases INTEGER NOT NULL DEFAULT 0,
    estimated_cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    error_message TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS eval_results (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    prompt_version INTEGER NOT NULL,
    model_alias TEXT NOT NULL,
    case_key TEXT NOT NULL,
    gold_label TEXT NOT NULL,
    predicted_label TEXT NULL,
    is_correct INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    trace_id TEXT NULL,
    error_kind TEXT NULL,
    UNIQUE (run_id, prompt_version, model_alias, case_key)
);
ALTER TABLE eval_results ADD COLUMN IF NOT EXISTS error_kind TEXT NULL;
CREATE TABLE IF NOT EXISTS traces (
    request_id TEXT PRIMARY KEY,
    team_id TEXT NULL,
    key_id TEXT NULL,
    route_name TEXT NOT NULL DEFAULT 'default',
    policy TEXT NOT NULL DEFAULT 'cheapest',
    policy_revision INTEGER NOT NULL DEFAULT 1,
    prompt_slug TEXT NULL,
    prompt_version INTEGER NULL,
    requested_model TEXT NOT NULL DEFAULT 'auto',
    selected_provider TEXT NULL,
    selected_model TEXT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    fallback_reason TEXT NULL,
    chaos_target TEXT NULL,
    cache_status TEXT NOT NULL DEFAULT 'bypass',
    cache_similarity DOUBLE PRECISION NULL,
    cache_bypass_reason TEXT NULL,
    redactions_json TEXT NOT NULL DEFAULT '{}',
    blocked_policy_id TEXT NULL,
    schema_result TEXT NULL,
    repair_count INTEGER NOT NULL DEFAULT 0,
    streaming INTEGER NOT NULL DEFAULT 0,
    status_code INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    error_code TEXT NULL,
    total_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    first_content_ms DOUBLE PRECISION NULL,
    overhead_ms DOUBLE PRECISION NULL,
    full_overhead_ms DOUBLE PRECISION NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    session_id TEXT NULL,
    eval_run_id TEXT NULL,
    ab_variant TEXT NULL,
    ab_served_variant TEXT NULL,
    is_shadow INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_traces_team_time ON traces (team_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_traces_session ON traces (session_id);
CREATE TABLE IF NOT EXISTS trace_attempts (
    attempt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES traces(request_id) ON DELETE CASCADE,
    attempt_index INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    upstream_model TEXT NOT NULL,
    injected INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_code TEXT NULL,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    payment_status TEXT NOT NULL,
    order_status TEXT NOT NULL,
    delivery_status TEXT NOT NULL,
    item_summary TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS refunds (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
    customer_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    receipt_code TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS confirmations (
    token TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    amount_paise INTEGER NOT NULL,
    order_version INTEGER NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    consumed_at TEXT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS support_tickets (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    UNIQUE (order_id, reason)
);
CREATE TABLE IF NOT EXISTS ab_experiments (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    variant_a_provider TEXT NOT NULL,
    variant_b_provider TEXT NOT NULL,
    split_ratio DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shadow_comparisons (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    team_id TEXT NOT NULL,
    primary_provider TEXT NOT NULL,
    shadow_provider TEXT NOT NULL,
    primary_latency_ms DOUBLE PRECISION NOT NULL,
    shadow_latency_ms DOUBLE PRECISION NOT NULL,
    primary_cost_inr DOUBLE PRECISION NOT NULL,
    shadow_cost_inr DOUBLE PRECISION NOT NULL,
    exact_agreement INTEGER NOT NULL DEFAULT 0,
    shadow_failed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    before_json TEXT NULL,
    after_json TEXT NULL,
    created_at TEXT NOT NULL
);
