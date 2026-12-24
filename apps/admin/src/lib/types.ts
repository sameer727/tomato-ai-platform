/** Shapes returned by the control API. Kept narrow so screens cannot render
 * fields the backend does not actually send. */

export interface Meta {
  provider_mode: "simulator" | "live";
  providers: string[];
  eval_hooks: boolean;
  usd_inr: number;
  embedding_backend: string;
  shadow_enabled: boolean;
  live_readiness: { live_ready: boolean; missing_credentials: string[] };
  models: { alias: string; provider: string; upstream_id: string; mode: string }[];
  demo_admin_password?: string;
}

export interface Metrics {
  total_requests: number;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  p95_ttft_ms: number | null;
  error_rate: number;
  fallback_rate: number;
  cache_hit_rate: number | null;
  cache_hits: number;
  cache_misses: number;
  rpm_denials: number;
  total_spend_inr: number;
  total_held_inr: number;
  spend_by_team: { team_id: string; team_name: string | null; spend_inr: number; total_tokens: number; attempts: number }[];
  telemetry: { backlog: number; persisted: number; dropped: number; paused: boolean };
  breakers: Record<string, { state: string; recent_failures: number }>;
}

export interface Team {
  id: string;
  name: string;
  slug: string;
  rpm_limit: number;
  budget_inr: number;
  token_budget: number;
  spent_inr: number;
  held_inr: number;
  spent_tokens: number;
  active_keys: number;
  default_policy: string;
  cache_enabled: number;
  cache_threshold: number;
  cache_ttl_seconds: number;
  blocked_topics: string[];
  allowed_providers: string[];
  is_eval_team: number;
  active_policy_rev: number;
}

export interface ApiKey {
  id: string;
  team_id: string;
  masked_prefix: string;
  name: string;
  rpm_limit: number;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface TraceRow {
  request_id: string;
  team_id: string | null;
  selected_provider: string | null;
  selected_model: string | null;
  status_code: number;
  outcome: string;
  cache_status: string;
  fallback_used: number;
  total_latency_ms: number;
  first_content_ms: number | null;
  cost_inr: number;
  total_tokens: number;
  created_at: string;
  redactions: Record<string, number>;
  error_code: string | null;
}

export interface TraceDetail extends TraceRow {
  route_name: string;
  policy: string;
  policy_revision: number;
  requested_model: string;
  fallback_reason: string | null;
  chaos_target: string | null;
  prompt_slug: string | null;
  prompt_version: number | null;
  overhead_ms: number | null;
  attempts: {
    attempt_id: string;
    attempt_index: number;
    provider: string;
    model_alias: string;
    injected: number;
    status: string;
    error_code: string | null;
    latency_ms: number;
    prompt_tokens: number;
    completion_tokens: number;
    cost_inr: number;
  }[];
}

export interface PromptVersion {
  id: string;
  version: number;
  system_template: string;
  variables_schema: Record<string, { type?: string; required?: boolean; max_length?: number }>;
  change_note: string;
  checksum: string;
  created_at: string;
  author: string;
}

export interface Prompt {
  id: string;
  team_id: string;
  slug: string;
  description: string;
  active_version: number;
  versions: PromptVersion[];
}

export interface EvalCell {
  prompt_version: number;
  model_alias: string;
  correct: number;
  total: number;
  accuracy: number | null;
  failures: number;
  p50_ms: number | null;
  p95_ms: number | null;
  total_tokens: number;
  total_cost_inr: number;
  cost_per_correct_inr: number | null;
}

export interface EvalRun {
  id: string;
  dataset_id: string;
  prompt_slug: string;
  status: string;
  completed_cases: number;
  total_cases: number;
  created_at: string;
}

export interface EvalDetail {
  run: EvalRun & { version_a: number; version_b: number; model_a: string; model_b: string; seed: number };
  cells: EvalCell[];
  diffs: { model_alias: string; case_key: string; gold_label: string; v_a_pred: string; v_b_pred: string; direction: string }[];
}

export interface AgentOrder {
  order_id: string;
  customer_id: string;
  amount_inr: number;
  payment_status: string;
  order_status: string;
  delivery_status: string;
  item_summary: string;
  version: number;
  refund: { receipt_code: string; amount_paise: number } | null;
}
