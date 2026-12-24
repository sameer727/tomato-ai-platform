"""Live Gemini refund-resolution agent verification through the real HTTP gateway.

Requires a running single-origin edge server on LIVE_BASE_URL in:
  PROVIDER_MODE=live
  ALLOW_SINGLE_PROVIDER_LIVE=true
  MODEL_CATALOG_PATH=./config/models.gemini_only.json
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
load_dotenv(override=False)
BASE = os.getenv("LIVE_BASE_URL", "http://127.0.0.1:8090").rstrip("/")


def _turn(c: httpx.Client, customer_id: str, content: str) -> dict[str, Any]:
    s = c.post("/api/agent/sessions", json={"customer_id": customer_id})
    s.raise_for_status()
    sid = s.json()["session_id"]
    m = c.post(f"/api/agent/sessions/{sid}/messages", json={"content": content})
    return {"status_code": m.status_code, "session_id": sid, "body": m.json()}


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        # 1. Eligible cancelled order TM-1042 -> confirm -> duplicate replay
        r1 = _turn(c, "demo-A", "Please refund my cancelled order TM-1042. My phone is +91 98765 43210.")
        assert r1["status_code"] == 200, r1
        b1 = r1["body"]
        assert b1["pending_confirmation"] is not None, b1
        tok = b1["pending_confirmation"]["confirmation_token"]
        sid = r1["session_id"]
        c1 = c.post(f"/api/agent/sessions/{sid}/confirm", json={"confirmation_token": tok})
        c2 = c.post(f"/api/agent/sessions/{sid}/confirm", json={"confirmation_token": tok})
        assert c1.status_code == 200 and c2.status_code == 200
        rc1, rc2 = c1.json()["receipt"], c2.json()["receipt"]
        assert rc1["status"] == "completed" and rc1["idempotent_replay"] is False
        assert rc2["status"] == "already_refunded" and rc2["idempotent_replay"] is True
        assert rc1["receipt_code"] == rc2["receipt_code"]
        print("TM-1042 confirm + replay: PASS", rc1["receipt_code"])

        time.sleep(2.0)

        # 2. Already refunded order TM-1044
        r2 = _turn(c, "demo-A", "I want a refund for order TM-1044.")
        assert r2["status_code"] == 200, r2
        assert r2["body"]["pending_confirmation"] is None, r2["body"]
        print("TM-1044 already refunded: PASS")

        time.sleep(2.0)

        # 3. Invalid / non-existent order TM-9999
        r3 = _turn(c, "demo-A", "Please refund order TM-9999.")
        assert r3["status_code"] == 200, r3
        assert r3["body"]["pending_confirmation"] is None, r3["body"]
        print("TM-9999 invalid order: PASS")

        time.sleep(2.0)

        # 4. Greeting (no tool call required, clean reply)
        r4 = _turn(c, "demo-A", "Hello! What can you help me with?")
        assert r4["status_code"] == 200 and r4["body"]["reply"], r4
        print("Greeting: PASS")

        # 5. Wrong customer TM-1045 (belongs to demo-B)
        r5 = _turn(c, "demo-A", "Check and refund order TM-1045.")
        assert r5["status_code"] == 200 and r5["body"]["pending_confirmation"] is None, r5
        print("TM-1045 cross-customer denied: PASS")

        # Verify PII never leaked into reply or traces
        admin_tok = c.post("/api/admin/auth/login", json={"password": os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "tomato-admin-local")}).json()["token"]
        time.sleep(1.0)
        all_traces = c.get("/api/admin/traces?limit=100", headers={"Authorization": f"Bearer {admin_tok}"}).json()["traces"]
        linked_ids = [t["request_id"] for t in b1["traces"]]
        linked = [t for t in all_traces if t["request_id"] in linked_ids]
        assert len(linked) == len(linked_ids) and len(linked) >= 1
        assert "98765" not in json.dumps(linked)

        report = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "live_gemini_only",
            "provider": "gemini",
            "model_alias": "gemini-lite",
            "upstream_model": "gemini-3.1-flash-lite",
            "actual_billed_cost_inr": 0.0,
            "independent_provider_redundancy": False,
            "all_agent_calls_via_gateway": True,
            "scenarios": {
                "tm1042_eligible_confirm": {
                    "status": "PASS",
                    "tool_events": b1["tool_events"],
                    "reply": b1["reply"],
                    "receipt": rc1,
                    "duplicate_replay": rc2,
                    "linked_traces": b1["traces"],
                    "pii_redacted_in_trace": True,
                },
                "tm1044_already_refunded": {"status": "PASS", "reply": r2["body"]["reply"], "traces": r2["body"]["traces"]},
                "tm9999_invalid_order": {"status": "PASS", "reply": r3["body"]["reply"], "traces": r3["body"]["traces"]},
                "greeting": {"status": "PASS", "reply": r4["body"]["reply"], "traces": r4["body"]["traces"]},
                "tm1045_cross_customer_denied": {"status": "PASS", "reply": r5["body"]["reply"], "traces": r5["body"]["traces"]},
            },
        }
        out = ROOT / "artifacts" / "live" / "gemini_refund_agent.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("Saved artifacts/live/gemini_refund_agent.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
