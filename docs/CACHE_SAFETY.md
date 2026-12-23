# Semantic Cache Safety Design

Implementation: `services/gateway/cache.py`, `services/gateway/embeddings.py`, `packages/storage/vector_store.py`.
Evidence: `artifacts/evidence/semantic_cache.json` (slot/safety suite), `artifacts/evidence/minilm_cache.json` (real MiniLM 384-d verification).

## Defense-in-depth layers

1. **Strict eligibility gate (`is_cache_eligible`)**: bypasses streaming, tool calls, structured output (`response_format`), any PII redaction hit, chaos requests, eval runs, shadow traffic, high temperature (`> 0.2`), multi-turn history, long queries (`> 400` chars), and order/invoice/transaction IDs (`TM-*`, `ORD-*`, `INV-*`, `TXN-*`).
2. **Scope binding (`build_scope_hash`)**: SHA-256 over `team_id`, `route_name`, `policy_revision`, `prompt_slug`, `prompt_version`, `model_alias`, `system` prompt hash, `embedding_backend`, `generation_settings`, `knowledge_revision`, `safety_revision`, and `locale`. Tenant isolation and prompt-promotion invalidation are enforced at the SQL `WHERE` clause.
3. **Critical slot signature (`extract_slot_signature`)**: hashes:
   - Numbers and decimals (`100` vs `1000`, `7` vs `30`)
   - Currency symbols/words (`₹`, `$`, `inr`, `usd`, `rs`)
   - Expanded negations (`not`, `no`, `never`, `without`, `cant`, `cannot`, `dont`, `doesnt`, `didnt`, `isnt`, `arent`, `wont`, `shouldnt`, `wouldnt`)
   - Outcome/polarity states (`delivered`/`undelivered`, `paid`/`unpaid`, `approved`/`rejected`/`denied`, `eligible`/`ineligible`, `cancelled`/`keep`, `open`/`closed`, `pending`/`failed`/`succeeded`)
   - Proper nouns / possessives (`Rahul's` vs `Priya's` and mid-sentence capitalized tokens)
   - Question intent bucket (`timing`, `eligibility`, `general`)
4. **Disagreement guard (`lookup_cache`)**: fetches `LIMIT 2` nearest matches; if two neighbors above threshold disagree on the cached answer, returns miss.
5. **Output safety (`response_is_cache_safe`)**: refuses to cache refusals, empty strings, long outputs (`> 4000` chars), or any text triggering PII redaction.
6. **Vector backend & CI proof**: SQLite uses exact float32 cosine similarity locally; PostgreSQL uses `pgvector` `<=>` cosine distance (verified in GitHub Actions CI `tests/test_postgres_redis_integration.py::test_postgres_pgvector_semantic_cache_isolation`).

## Configuration & limitations

- Default model: `sentence-transformers/all-MiniLM-L6-v2` (384 dims, bounded executor with `EMBEDDING_TIMEOUT_MS=250`).
- Default threshold: `CACHE_SIMILARITY_THRESHOLD=0.93`; default TTL: `CACHE_TTL_SECONDS=900`.
- When MiniLM is unavailable or times out, embeddings degrade transparently to `hash-384-fallback` and `/health/ready` surfaces the active backend.
- **Honest limitation**: curated positive/negative test cases (`artifacts/evidence/semantic_cache.json`) demonstrate slot guards and tenant isolation, **not** universal zero false positives. Lowercase proper nouns or subtle paraphrases beyond lexical markers depend on embedding geometry and scope isolation.
