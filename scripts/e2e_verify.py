"""End-to-end verification script capturing real artifacts for M4, M5, M6, and M8."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8080"


async def main() -> None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. Admin login
        login = await client.post(f"{BASE}/api/admin/auth/login", json={"password": "tomato-admin-local"})
        login.raise_for_status()
        tok = login.json()["token"]
        ah = {"Authorization": f"Bearer {tok}"}

        # 2. Mint disposable team for M4 & M5 HTTP verification
        t = await client.post(f"{BASE}/api/eval/team", json={"rpm": 120, "budget_inr": 500, "blocked_topics": ["gambling"]})
        t.raise_for_status()
        key = t.json()["api_key"]
        kh = {"Authorization": f"Bearer {key}"}

        # M4 Semantic cache HTTP proof
        r1 = await client.post(f"{BASE}/v1/chat/completions", headers=kh, json={"model": "auto", "messages": [{"role": "user", "content": "How long does a refund take?"}]})
        r2 = await client.post(f"{BASE}/v1/chat/completions", headers=kh, json={"model": "auto", "messages": [{"role": "user", "content": "How long will a refund take?"}]})
        r3 = await client.post(f"{BASE}/v1/chat/completions", headers=kh, json={"model": "auto", "messages": [{"role": "user", "content": "Is the refund window 7 days?"}]})
        r4 = await client.post(f"{BASE}/v1/chat/completions", headers=kh, json={"model": "auto", "messages": [{"role": "user", "content": "Is the refund window 30 days?"}]})
        cache_proof = {
            "seed_cache_header": r1.headers.get("X-Tomato-Cache"),
            "paraphrase_cache_header": r2.headers.get("X-Tomato-Cache"),
            "slot_7days_header": r3.headers.get("X-Tomato-Cache"),
            "slot_30days_header": r4.headers.get("X-Tomato-Cache"),
        }
        assert cache_proof["paraphrase_cache_header"] == "hit", cache_proof
        assert cache_proof["slot_30days_header"] == "miss", cache_proof

        # M5 Schema repair HTTP proof
        rf = {
            "type": "json_schema",
            "json_schema": {
                "name": "refund_decision",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"decision": {"type": "string", "enum": ["review", "deny", "eligible"]}},
                    "required": ["decision"],
                    "additionalProperties": False,
                },
            },
        }
        sr_ok = await client.post(f"{BASE}/v1/chat/completions", headers=kh, json={"model": "auto", "response_format": rf, "messages": [{"role": "user", "content": "sim_invalid_once cancelled order"}]})
        sr_fail = await client.post(f"{BASE}/v1/chat/completions", headers=kh, json={"model": "auto", "response_format": rf, "messages": [{"role": "user", "content": "sim_invalid_always cancelled order"}]})
        assert sr_ok.status_code == 200 and json.loads(sr_ok.json()["choices"][0]["message"]["content"])["decision"] == "eligible"
        assert sr_fail.status_code == 502 and sr_fail.json()["error"]["code"] == "schema_validation_failed"

        # M6 2x2 Eval run (4 x 20 = 80 calls through gateway)
        er = await client.post(f"{BASE}/api/admin/evals", headers=ah, json={"dataset_id": "ds_support_triage_v1", "prompt_slug": "support-triage", "version_a": 1, "version_b": 2})
        assert er.status_code == 202
        run_id = er.json()["run_id"]
        eval_detail = None
        for _ in range(60):
            await asyncio.sleep(0.5)
            d = await client.get(f"{BASE}/api/admin/evals/{run_id}", headers=ah)
            eval_detail = d.json()
            if eval_detail["run"]["status"] == "completed":
                break
        assert eval_detail and eval_detail["run"]["status"] == "completed"
        Path("artifacts/evals").mkdir(parents=True, exist_ok=True)
        Path("artifacts/evals/latest_simulator_eval.json").write_text(json.dumps(eval_detail, indent=2), encoding="utf-8")

        # M8 Signature Refund Demo (TM-1042 + chaos failover + phone redaction + confirm + replay)
        sess = await client.post(f"{BASE}/api/agent/sessions", json={"customer_id": "demo-A"})
        sid = sess.json()["session_id"]
        msg_resp = await client.post(
            f"{BASE}/api/agent/sessions/{sid}/messages",
            json={
                "content": "My cancelled order TM-1042 was charged. Please refund it. My phone is +91 98765 43210.",
                "chaos_fail_provider": "openai",
            },
        )
        msg_data = msg_resp.json()
        assert msg_data["pending_confirmation"] is not None, msg_data
        assert msg_data["traces"][0]["fallback"] is True
        tok_cfm = msg_data["pending_confirmation"]["confirmation_token"]
        cfm1 = (await client.post(f"{BASE}/api/agent/sessions/{sid}/confirm", json={"confirmation_token": tok_cfm})).json()
        cfm2 = (await client.post(f"{BASE}/api/agent/sessions/{sid}/confirm", json={"confirmation_token": tok_cfm})).json()
        assert cfm1["receipt"]["idempotent_replay"] is False
        assert cfm2["receipt"]["idempotent_replay"] is True
        assert cfm1["receipt"]["receipt_code"] == cfm2["receipt"]["receipt_code"]

        Path("artifacts/live").mkdir(parents=True, exist_ok=True)
        Path("artifacts/live/simulator_refund_demo.json").write_text(
            json.dumps(
                {
                    "mode": "simulator",
                    "session_id": sid,
                    "cache_proof": cache_proof,
                    "schema_repair": {"invalid_once_status": sr_ok.status_code, "invalid_always_status": sr_fail.status_code},
                    "refund_turn_traces": msg_data["traces"],
                    "confirm_first": cfm1["receipt"],
                    "confirm_replay": cfm2["receipt"],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print("E2E_VERIFICATION_OK")
        print(json.dumps({"cache_proof": cache_proof, "eval_cells": eval_detail["cells"], "refund_receipt": cfm1["receipt"]}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
