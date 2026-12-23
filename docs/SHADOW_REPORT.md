# Shadow Traffic Comparison Report

Implementation: `services/gateway/app.py::_run_shadow_sample`, `services/control/app.py` (`GET /api/admin/shadow`).
Evidence: `artifacts/evidence/shadow_simulator.json`.

## Safety guarantees

- Disabled by default (`SHADOW_ENABLED=false`).
- Runs asynchronously via `asyncio.create_task()` after the primary response is ready; never blocks or replaces the primary answer.
- Skips eval runs, chaos requests, tool calls (cannot trigger side effects), PII-redacted inputs, and recursive shadow requests.
- Writes to `shadow_comparisons` separately from primary traces and marks `is_shadow=1`.
- Separate budget cap configured via `SHADOW_BUDGET_INR` (default `25`).

## Measured simulator sample (`artifacts/evidence/shadow_simulator.json`)

| Metric | Value |
| --- | --- |
| Primary / candidate | `openai` / `anthropic` (simulator mode) |
| Sample rate | `100%` (controlled test run) |
| Comparisons recorded | `5` |
| Exact agreement | `1 / 5` (`20%`) |
| Shadow failures | `0` |

## Recommendation

Shadow wiring is functional and safe for asynchronous candidate evaluation. Live-provider shadow comparison between `gpt-6-luna` and `claude-haiku-5-5` requires `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` before making any routing/migration recommendation.
