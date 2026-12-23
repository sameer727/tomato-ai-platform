# Security & Secret Management

## Controls implemented

| Area | Control | Location |
| --- | --- | --- |
| Secret storage | `.env`, `*.pem`, `*.key`, `data/`, `*.db` excluded via `.gitignore`; `.env.example` holds empty credential slots only | `.gitignore`, `.env.example` |
| API key hashing | Cryptographically random keys hashed with server-side pepper (`KEY_HASH_PEPPER`); plaintext shown once with `Cache-Control: no-store`; instant revocation checked per request | `packages/contracts/security.py`, `services/gateway/app.py` |
| Admin auth | Signed session tokens verified with `ADMIN_SESSION_SECRET`; constant-time `hmac.compare_digest` password verification | `services/control/app.py` |
| Provider key isolation | Only `gateway` and `ops` receive provider env vars in `compose.yaml`; `control`, `refund_agent`, `trace_worker`, `eval_worker`, and `apps/admin` never hold provider keys | `compose.yaml` |
| Eval hooks safety | `TOMATO_EVAL_HOOKS` defaults to `false`; when false, `/api/eval/*` returns `404` and `X-Tomato-Chaos` is ignored; `eval_global_budget_inr` caps cumulative eval-team spend | `services/control/app.py`, `services/gateway/app.py` |
| CORS | Env-configured `CORS_ALLOW_ORIGINS`; defaults to explicit localhost origins in dev and `PUBLIC_BASE_URL` in production (no wildcard `*`) | `services/edge/app.py` |
| Input bounds | `MAX_BODY_BYTES=2 MiB` enforced in app and Caddy (`max_size 2MB`); `n=1`; remote JSON schema `$ref` rejected | `services/gateway/app.py`, `infra/Caddyfile` |
| Safe errors | OpenAI-style error envelopes with opaque policy IDs; no raw stack traces unless `TOMATO_DEBUG_TRACEBACK=true`; no PII or topic text echoed | `services/gateway/app.py`, `services/gateway/guardrails.py` |
| Tenant isolation | Every budget, reservation, cache lookup, prompt, and order lookup scopes strictly by authenticated `team_id` / `customer_id` | `services/gateway/`, `services/refund_agent/` |

## Secret scan verification

- Tracked-file and git-history scans confirmed zero `.env`, `.pem`, `.key`, `sk-proj-*`, `sk-ant-*`, `ghp_*`, or `gho_*` credentials committed.
- Before public production rollout: rotate `KEY_HASH_PEPPER`, `ADMIN_SESSION_SECRET`, `ADMIN_BOOTSTRAP_PASSWORD`, and `POSTGRES_PASSWORD`; terminate TLS in front of Caddy; set `TOMATO_EVAL_HOOKS=false` outside the grading window.
