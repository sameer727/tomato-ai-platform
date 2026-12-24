# Evaluation Report — Tomato AI Platform

All evidence artifacts below are preserved separately. Unrelated runs are never merged into the 2×2 matrix.

## 1. Live 2×2 Matrix (in progress / quota-paused): `eval_gem_80820d33`

- **Artifact:** [`artifacts/evals/live_gemini_eval.json`](../artifacts/evals/live_gemini_eval.json)
- **Provider / mode:** Single live provider `gemini` (`ALLOW_SINGLE_PROVIDER_LIVE=true`, `config/models.gemini_only.json`), two genuinely distinct models (`gemini-3.1-flash-lite`, `gemini-3-flash-preview`), `chat_reasoning_effort="none"`, `EVAL_RPM=5`, `EVAL_CONCURRENCY=1`, per-model daily-quota pause.
- **Cost billed:** `₹0.00` (Google AI Studio unpaid free tier).
- **Exact reconciliation (`accounting_balanced: true`):**
  - Planned: `80`
  - Attempted: `49`
  - Completed: **`48` (`60.0%` completion rate)**
  - Correct: **`48` (`100.0%` accuracy on completed responses)**
  - Incorrect: `0`
  - Quota-blocked: **`1`** (`prompt_version=1`, `model_alias="gemini-flash"`, `case_key="c03"`, `error_kind="daily_quota"`, `trace_id="req_b09382bec4c04913"`, Google `[free_tier_requests] retry_after=6342s` until `08:00 UTC` / midnight PT). **Excluded from `accuracy_on_completed`.**
  - Non-quota rate-limit failures: `0` · Transport failures: `0`
  - Unattempted: `31` · Remaining resumable: **`32`** (`gemini-flash` only)

| Prompt | Model | Completed / Planned | Accuracy (completed) | Quota-blocked | Unattempted | p50 / p95 ms | Tokens | Billed ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | `gemini-lite` (`gemini-3.1-flash-lite`) | **20 / 20 (100%)** | **20 / 20 (100.0%)** | 0 | 0 | 1,106.0 / 4,843.4 | **645** | ₹0.00 |
| v2 | `gemini-lite` (`gemini-3.1-flash-lite`) | **20 / 20 (100%)** | **20 / 20 (100.0%)** | 0 | 0 | 1,155.7 / 6,756.2 | 1,325 | ₹0.00 |
| v1 | `gemini-flash` (`gemini-3-flash-preview`) | 6 / 20 (30%) | 6 / 6 (100.0%) | 1 (`c03`) | 13 | 1,179.2 / 1,781.7 | 186 | ₹0.00 |
| v2 | `gemini-flash` (`gemini-3-flash-preview`) | 2 / 20 (10%) | 2 / 2 (100.0%) | 0 | 18 | 1,512.1 / 1,815.0 | 141 | ₹0.00 |

- **Resume command after `08:00 UTC` (skips all 48 completed calls):**
  ```bash
  python scripts/run_paced_gemini_eval.py --resume eval_gem_80820d33 --rpm 5 --concurrency 1 --max-retries 4 --retry-base 5.0
  ```
  *(Note: `gemini-3-flash-preview` free tier allows `5 RPM / 20 RPD`, so completing the remaining 32 calls requires two daily windows on unpaid tier.)*

## 2. Separate Completed Single-Model Comparison (`gemini-3.1-flash-lite`, 1×2)

- **Artifact:** [`artifacts/evals/live_gemini_lite_prompt_eval.json`](../artifacts/evals/live_gemini_lite_prompt_eval.json) (`10 RPM`, 40/40 completed, `0` failures, `₹0.00`).
- **Prompt v1:** `20/20` (`100.0%`), `p50=862.0 ms`, `p95=6,582.0 ms`, **`612` tokens**.
- **Prompt v2:** `20/20` (`100.0%`), `p50=920.3 ms`, `p95=10,971.5 ms`, `1,325` tokens.

## 3. Provisional Prompt Recommendation

**Prompt V1 is the current provisional preferred candidate** based on both completed `gemini-lite` runs (`eval_gem_80820d33` and the separate 1×2 run): tied accuracy (`20/20 = 100.0%`), **51–54% fewer tokens** (`612–645` vs `1,325`), and lower measured `p50` and `p95` latency. Keep this provisional until `gemini-flash` completes all 40 cases in `eval_gem_80820d33`.

## 4. Historical Unthrottled Live Run (preserved)

- **Artifact:** [`artifacts/evals/live_gemini_eval_v1_unthrottled.json`](../artifacts/evals/live_gemini_eval_v1_unthrottled.json)
- `18/80` completed (`18/18 = 100%` accuracy on non-429 responses), `62` HTTP 429 failures caused by unthrottled dispatch opening the circuit breaker.

## 5. Deterministic Simulator 2×2 Matrix (baseline)

- **Artifact:** [`artifacts/evals/latest_simulator_eval.json`](../artifacts/evals/latest_simulator_eval.json)
- v1 / `sim-openai`: `16/20` (80.0%, `₹0.1972`) · v2 / `sim-openai`: `17/20` (85.0%, `₹0.3484`)
- v1 / `sim-anthropic`: `15/20` (75.0%, `₹0.2465`) · v2 / `sim-anthropic`: `17/20` (85.0%, `₹0.4355`)
