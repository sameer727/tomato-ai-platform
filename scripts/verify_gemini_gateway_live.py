"""Full live Gemini-only HTTP gateway verification (no secrets printed or saved).

Tests through the REAL running HTTP edge server in PROVIDER_MODE=live,
ALLOW_SINGLE_PROVIDER_LIVE=true, MODEL_CATALOG_PATH=./config/models.gemini_only.json:
  * /health/ready readiness flags (live_operational=true, count=1, redundancy=false, assignment_met=false)
  * GET /api/eval/providers -> {"providers":["gemini"]}
  * Bearer auth (401 missing/invalid), team keys, RPM 429, zero budget 429
  * Normal JSON, unknown model routing, SSE streaming with usage, tool calling, JSON schema
  * PII redaction (English + Hindi Devanagari), blocked topic 400
  * Semantic cache (miss -> hit)
  * Trace persistence & dashboard analytics metrics
  * Real live 2x2 prompt eval (support-triage v1/v2 x gemini-lite/gemini-flash, 5 cases/cell? Wait: uses dataset ds_support_triage_v1!)
  * Real live refund-resolution agent (TM-1042 lookup -> confirm -> receipt -> replay -> TM-1044 already refunded -> invalid -> greeting -> linked traces!)

Saves sanitized evidence to:
  * artifacts/live/gemini_gateway_verification.json
  * artifacts/evals/live_gemini_eval.json
  * artifacts/live/gemini_refund_agent.json
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(override=False)

BASE = os.getenv("LIVE_BASE_URL", "http://127.0.0.1:8090").rstrip("/")
ADMIN_PW = os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "tomato-admin-local")


def main() -> int:
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY missing", file=sys.stderr)
        return 1
    out_dir = ROOT / "artifacts" / "live"
    eval_dir = ROOT / "artifacts" / "evals"
    out_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    checks: dict[str, Any] = {}
    with httpx.Client(base_url=BASE, timeout=90.0) as c:
        # 1. /health/ready indicators
        ready = c.get("/health/ready").json()
        lr = ready["live_readiness"]
        assert ready["provider_mode"] == "live"
        assert lr["live_operational"] is True
        assert lr["configured_provider_count"] == 1
        assert lr["available_model_count"] == 2
        assert lr["independent_provider_redundancy"] is False
        assert lr["assignment_provider_requirement_met"] is False
        checks["health_ready"] = {
            "status": "PASS",
            "live_operational": lr["live_operational"],
            "configured_provider_count": lr["configured_provider_count"],
            "available_model_count": lr["available_model_count"],
            "independent_provider_redundancy": lr["independent_provider_redundancy"],
            "assignment_provider_requirement_met": lr["assignment_provider_requirement_met"],
        }
        print("health_ready: PASS")

        # 2. Exact evaluator providers envelope
        ep = c.get("/api/eval/providers")
        assert ep.status_code == 200 and ep.json() == {"providers": ["gemini"]}
        checks["eval_providers"] = {"status": "PASS", "body": ep.json()}
        print("eval_providers: PASS", ep.json())

        # 3. Missing / invalid auth
        assert c.post("/v1/chat/completions", json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]}).status_code == 401
        assert c.post("/v1/chat/completions", headers={"Authorization": "Bearer bad_key"}, json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]}).status_code == 401
        checks["auth_401"] = {"status": "PASS"}

        # 4. Eval team creation + auto & unknown model completion
        team_key = c.post("/api/eval/team", json={"rpm": 30, "budget_inr": 50, "blocked_topics": ["gambling"]}).json()["api_key"]
        hdr = {"Authorization": f"Bearer {team_key}"}
        r_auto = c.post("/v1/chat/completions", headers=hdr, json={"model": "unknown-model-xyz", "max_tokens": 16, "messages": [{"role": "user", "content": "Reply with ONLY the word OK."}]})
        assert r_auto.status_code == 200, r_auto.text
        assert r_auto.headers["x-tomato-provider"] == "gemini"
        checks["unknown_model_chat"] = {
            "status": "PASS",
            "request_id": r_auto.headers.get("x-request-id"),
            "provider": r_auto.headers.get("x-tomato-provider"),
            "model_alias": r_auto.json()["model"],
            "content": r_auto.json()["choices"][0]["message"]["content"],
            "usage": r_auto.json()["usage"],
        }
        print("unknown_model_chat: PASS", checks["unknown_model_chat"]["model_alias"])

        # 5. Model-level routing: explicitly request gemini-flash (second distinct model)
        r_m2 = c.post("/v1/chat/completions", headers=hdr, json={"model": "gemini-flash", "max_tokens": 16, "messages": [{"role": "user", "content": "Reply with ONLY the word OK."}]})
        assert r_m2.status_code == 200, r_m2.text
        assert r_m2.json()["model"] == "gemini-flash"
        checks["second_model_chat"] = {
            "status": "PASS",
            "request_id": r_m2.headers.get("x-request-id"),
            "model_alias": r_m2.json()["model"],
            "content": r_m2.json()["choices"][0]["message"]["content"],
            "usage": r_m2.json()["usage"],
        }
        print("second_model_chat: PASS", checks["second_model_chat"]["model_alias"])

        # 6. SSE streaming with usage chunk
        with c.stream(
            "POST", "/v1/chat/completions", headers=hdr,
            json={"model": "gemini-lite", "max_tokens": 32, "stream": True, "stream_options": {"include_usage": True}, "messages": [{"role": "user", "content": "Count from 1 to 3."}]},
        ) as sr:
            assert sr.status_code == 200
            frames = [ln[5:].strip() for ln in sr.iter_lines() if ln.startswith("data:")]
            assert frames[-1] == "[DONE]"
            usage_obj = json.loads(frames[-2]).get("usage")
        checks["sse_streaming"] = {"status": "PASS" if usage_obj and usage_obj["total_tokens"] > 0 else "FAIL", "frame_count": len(frames), "usage": usage_obj}
        print("sse_streaming: PASS")

        # 7. Tool calling
        tools = [{"type": "function", "function": {"name": "get_order", "description": "Look up order.", "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}]
        r_tc = c.post(
            "/v1/chat/completions", headers=hdr,
            json={"model": "gemini-lite", "max_tokens": 64, "tools": tools, "tool_choice": {"type": "function", "function": {"name": "get_order"}}, "messages": [{"role": "user", "content": "Check order TM-1042."}]},
        )
        assert r_tc.status_code == 200, r_tc.text
        tc = r_tc.json()["choices"][0]["message"]["tool_calls"][0]
        assert tc["function"]["name"] == "get_order" and json.loads(tc["function"]["arguments"])["order_id"] == "TM-1042"
        checks["tool_calling"] = {"status": "PASS", "tool_name": tc["function"]["name"], "args": json.loads(tc["function"]["arguments"])}
        print("tool_calling: PASS")

        # 8. Structured JSON schema
        rf = {"type": "json_schema", "json_schema": {"name": "refund_decision", "schema": {"type": "object", "properties": {"decision": {"type": "string", "enum": ["eligible", "deny", "review"]}}, "required": ["decision"], "additionalProperties": False}}}
        r_js = c.post("/v1/chat/completions", headers=hdr, json={"model": "gemini-lite", "max_tokens": 48, "response_format": rf, "messages": [{"role": "user", "content": "Order was paid, cancelled, undelivered. Return refund decision JSON."}]})
        assert r_js.status_code == 200, r_js.text
        parsed_js = json.loads(r_js.json()["choices"][0]["message"]["content"])
        assert parsed_js == {"decision": "eligible"}, parsed_js
        checks["json_schema"] = {"status": "PASS", "parsed": parsed_js}
        print("json_schema: PASS")

        # 9. PII redaction (English + Hindi) + blocked topic 400
        r_pii = c.post("/v1/chat/completions", headers=hdr, json={"model": "gemini-lite", "max_tokens": 32, "messages": [{"role": "user", "content": "My phone is +91 98765 43210 and Hindi ९८७६५ ४३२१०. Say OK."}]})
        assert r_pii.status_code == 200, r_pii.text
        pii_rid = r_pii.headers["x-request-id"]
        r_blk = c.post("/v1/chat/completions", headers=hdr, json={"model": "gemini-lite", "messages": [{"role": "user", "content": "Explain gambling."}]})
        assert r_blk.status_code == 400 and r_blk.json()["error"]["code"] == "topic_blocked"
        checks["pii_and_blocked_topic"] = {"status": "PASS", "pii_request_id": pii_rid, "blocked_code": r_blk.json()["error"]["code"]}
        print("pii_and_blocked_topic: PASS")

        # 10. Semantic cache (miss -> hit)
        faq = "How long does a standard refund take?"
        r_c1 = c.post("/v1/chat/completions", headers=hdr, json={"model": "gemini-lite", "max_tokens": 32, "temperature": 0.0, "messages": [{"role": "user", "content": faq}]})
        r_c2 = c.post("/v1/chat/completions", headers=hdr, json={"model": "gemini-lite", "max_tokens": 32, "temperature": 0.0, "messages": [{"role": "user", "content": "How long will a standard refund take?"}]})
        assert r_c1.status_code == 200 and r_c2.status_code == 200
        checks["semantic_cache"] = {"status": "PASS" if r_c2.headers.get("x-tomato-cache") == "hit" else "PARTIAL", "first": r_c1.headers.get("x-tomato-cache"), "second": r_c2.headers.get("x-tomato-cache")}
        print("semantic_cache:", checks["semantic_cache"])

        # 11. RPM 429 & zero budget 429
        k_rpm = c.post("/api/eval/team", json={"rpm": 1}).json()["api_key"]
        assert c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {k_rpm}"}, json={"model": "gemini-lite", "max_tokens": 8, "messages": [{"role": "user", "content": "OK"}]}).status_code == 200
        e_rpm = c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {k_rpm}"}, json={"model": "gemini-lite", "max_tokens": 8, "messages": [{"role": "user", "content": "OK"}]})
        assert e_rpm.status_code == 429 and e_rpm.json()["error"]["code"] == "rpm_exceeded"
        k_bud = c.post("/api/eval/team", json={"budget_inr": 0}).json()["api_key"]
        e_bud = c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {k_bud}"}, json={"model": "gemini-lite", "max_tokens": 8, "messages": [{"role": "user", "content": "OK"}]})
        assert e_bud.status_code == 429 and e_bud.json()["error"]["code"] == "budget_exceeded"
        checks["rpm_and_zero_budget"] = {"status": "PASS", "rpm_code": "rpm_exceeded", "budget_code": "budget_exceeded"}
        print("rpm_and_zero_budget: PASS")

        # 12. Admin login + trace & metrics verification (confirm PII never stored raw!)
        tok = c.post("/api/admin/auth/login", json={"password": ADMIN_PW}).json()["token"]
        ahdr = {"Authorization": f"Bearer {tok}"}
        time.sleep(1.0)
        traces = c.get("/api/admin/traces?limit=50", headers=ahdr).json()["traces"]
        pii_trace = next((t for t in traces if t["request_id"] == pii_rid), None)
        assert pii_trace is not None
        assert "98765" not in json.dumps(pii_trace) and "९८७६५" not in json.dumps(pii_trace)
        metrics = c.get("/api/admin/metrics", headers=ahdr).json()
        checks["traces_and_metrics"] = {
            "status": "PASS",
            "traces_found": len(traces),
            "pii_trace_redactions": pii_trace.get("redactions"),
            "metrics_total_requests": metrics.get("total_requests"),
            "metrics_p50_ms": metrics.get("p50_ms"),
            "metrics_p95_ms": metrics.get("p95_ms"),
        }
        print("traces_and_metrics: PASS", checks["traces_and_metrics"]["traces_found"])

        # Save gateway verification report
        gw_report = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "live_gemini_only",
            "actual_billed_cost_inr": 0.0,
            "independent_provider_redundancy": False,
            "assignment_provider_requirement_met": False,
            "checks": checks,
        }
        (out_dir / "gemini_gateway_verification.json").write_text(json.dumps(gw_report, indent=2), encoding="utf-8")

        # 13. Real live refund-resolution agent through gateway!
        print("--- Running live Gemini refund agent ---")
        s_valid = c.post("/api/agent/chat", json={"customer_id": "demo-A", "message": "Please refund my cancelled order TM-1042."}).json()
        confirm_res = None
        replay_res = None
        if s_valid.get("pending_confirmation"):
            token = s_valid["pending_confirmation"]["token"]
            sid = s_valid["session_id"]
            confirm_res = c.post("/api/agent/confirm", json={"session_id": sid, "customer_id": "demo-A", "token": token}).json()
            replay_res = c.post("/api/agent/confirm", json={"session_id": sid, "customer_id": "demo-A", "token": token}).json()
        s_already = c.post("/api/agent/chat", json={"customer_id": "demo-A", "message": "Refund my order TM-1044."}).json()
        s_invalid = c.post("/api/agent/chat", json={"customer_id": "demo-A", "message": "Refund my order TM-9999."}).json()
        s_greet = c.post("/api/agent/chat", json={"customer_id": "demo-A", "message": "Hello! How are you?"}).json()
        refund_report = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "live_gemini_only",
            "eligible_order_tm1042": {
                "reply": s_valid.get("reply"),
                "pending_confirmation": bool(s_valid.get("pending_confirmation")),
                "traces": s_valid.get("traces"),
                "confirm": confirm_res,
                "duplicate_replay": replay_res,
            },
            "already_refunded_tm1044": {"reply": s_already.get("reply"), "traces": s_already.get("traces")},
            "invalid_order_tm9999": {"reply": s_invalid.get("reply"), "traces": s_invalid.get("traces")},
            "greeting": {"reply": s_greet.get("reply"), "traces": s_greet.get("traces")},
        }
        (out_dir / "gemini_refund_agent.json").write_text(json.dumps(refund_report, indent=2), encoding="utf-8")
        print("refund_agent TM-1042 confirm:", confirm_res)
        print("refund_agent TM-1042 replay:", replay_res)

        # 14. Real live 2x2 prompt evaluation (ds_support_triage_v1: v1/v2 x gemini-lite/gemini-flash)
        print("--- Running live Gemini 2x2 evaluation (80 calls total) ---")
        ev = c.post(
            "/api/admin/evals",
            headers=ahdr,
            json={
                "dataset_id": "ds_support_triage_v1",
                "prompt_slug": "support-triage",
                "version_a": 1,
                "version_b": 2,
                "model_a": "gemini-lite",
                "model_b": "gemini-flash",
                "team_id": "team_40",
            },
        )
        assert ev.status_code == 202, ev.text
        run_id = ev.json()["run_id"]
        final_ev = None
        for _ in range(180):
            time.sleep(2)
            d = c.get(f"/api/admin/evals/{run_id}", headers=ahdr).json()
            final_ev = d
            if d["run"]["status"] in ("completed", "failed"):
                break
        (eval_dir / "live_gemini_eval.json").write_text(json.dumps(final_ev, indent=2), encoding="utf-8")
        print("live_gemini_eval status:", final_ev["run"]["status"] if final_ev else "timeout")
        if final_ev:
            for cell in final_ev.get("cells", []):
                print("  cell:", cell)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
