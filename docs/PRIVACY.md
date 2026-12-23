# Privacy & Guardrails

Implementation: `services/gateway/guardrails.py`, `services/gateway/app.py`.
Evidence: `artifacts/evidence/guardrails.json`, `artifacts/evidence/hindi_pii.json`.

## Redaction coverage

All redaction runs **before** outbound provider calls, cache lookups/writes, and trace emission:

| Pattern | Example synthetic input | Replacement |
| --- | --- | --- |
| Aadhaar (12 digits) | `2345 6789 0123` | `[AADHAAR_1]` |
| Indian / international phone | `+91 98765 43210` | `[PHONE_1]` |
| Email | `buyer+demo@example.test` | `[EMAIL_1]` |
| PAN | `ABCDE1234F` | `[PAN_1]` |
| Hindi / Devanagari digits | `९८७६५ ४३२१०`, `२३४५ ६७८९ ०१२३` | `[PHONE_1]`, `[AADHAAR_1]` |

- Priority ordering prevents partial clobbering (`AADHAAR` before `PHONE`).
- Cross-part phone splitting across multipart `content: [{type: "text"}, ...]` arrays is neutralized by joining text parts prior to span matching.
- Sanitization covers: user/system/assistant/tool message text, tool function descriptions and schemas (`sanitize_tools`), JSON string `tool_calls[].function.arguments`, and nested dict/list tool arguments.
- Order IDs (`TM-1042`) are intentionally preserved so refund workflows stay functional.
- Only aggregate counts by type (e.g. `{"PHONE": 1}`) are stored in traces — never raw values.

## Blocked topics & structured output repair

- `check_blocked_topics()` applies Unicode `NFKC` normalization, punctuation stripping, case folding, multi-word matching, and word-boundary checks. Errors return HTTP `400` (`topic_blocked`) with an opaque SHA-256-derived policy ID (`tp_<hex>`) and **never** echo the offending topic or text.
- JSON schema validation rejects remote `$ref` / `$dynamicRef` URLs and validates responses offline with `jsonschema` (`Draft202012Validator` / `validator_for`).
- Invalid outputs trigger **at most one metered, redacted repair attempt** respecting team budget and routing policies. A second failure returns HTTP `502` (`schema_validation_failed`) with no invalid content exposed.

## Known limitations

- Lexical/regex PII and topic matching cannot catch arbitrary semantic obfuscation (e.g. spelled-out phone numbers or euphemisms).
- Synthetic test data is used across all repository tests and artifacts.
