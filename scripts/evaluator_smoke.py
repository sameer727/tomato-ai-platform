"""Automated evaluator public-contract smoke test.

Usage:
    python scripts/evaluator_smoke.py http://127.0.0.1:8080
    python scripts/evaluator_smoke.py https://your-deploy.example --json-out artifacts/smoke.json

Never prints API keys. Produces human-readable output and optional JSON evidence.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Tomato AI Platform evaluator contract.")
    parser.add_argument("base_url", help="Gateway/edge base URL (local or deployed).")
    parser.add_argument("--json-out", default="", help="Optional path to write machine-readable JSON report.")
    parser.add_argument("--allow-single-provider", action="store_true", help="Allow single-provider live verification (honestly reports no failover redundancy).")
    args = parser.parse_args(argv)

    base = args.base_url.rstrip("/")
    chat = "/v1/chat/completions"
    checks: list[dict[str, Any]] = []

    def call(
        path: str,
        body: Any = None,
        key: str | None = None,
        chaos: str | None = None,
        expect: int = 200,
        raw_body: bytes | None = None,
    ) -> tuple[Any, Any]:
        data = raw_body if raw_body is not None else (None if body is None else json.dumps(body).encode())
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = "Bearer " + key
        if chaos:
            headers["X-Tomato-Chaos"] = "fail-provider=" + chaos
        req = Request(base + path, data=data, headers=headers)
        try:
            res = urlopen(req, timeout=60)
        except HTTPError as err:
            res = err
        with res:
            if res.status != expect:
                detail = res.read().decode("utf-8", errors="replace")[:400]
                raise AssertionError((path, res.status, expect, detail))
            if res.headers.get_content_type() == "text/event-stream":
                rows = [line[5:].strip() for line in res if line.startswith(b"data:")]
                assert rows and rows[-1] == b"[DONE]" and rows.count(b"[DONE]") == 1
                return [json.loads(row) for row in rows[:-1]], res.headers
            return json.load(res), res.headers

    def record(name: str, fn) -> Any:
        t0 = time.monotonic()
        try:
            val = fn()
            checks.append({"check": name, "status": "PASS", "latency_ms": round((time.monotonic() - t0) * 1000.0, 2)})
            return val
        except Exception as exc:
            checks.append({"check": name, "status": "FAIL", "latency_ms": round((time.monotonic() - t0) * 1000.0, 2), "error": str(exc)[:300]})
            raise

    def team(**opts: Any) -> str:
        result, _ = call("/api/eval/team", opts)
        assert set(result) == {"api_key"} and result["api_key"]
        return str(result["api_key"])

    def prompt(model: str = "auto", message: str = "Reply with OK.") -> dict[str, Any]:
        return {"model": model, "messages": [{"role": "user", "content": message}]}

    info = record("eval_providers_envelope", lambda: call("/api/eval/providers")[0])
    names: list[str] = info["providers"]
    assert set(info) == {"providers"} and len(set(names)) >= (1 if args.allow_single_provider else 2)

    key = record("eval_team_empty_body", lambda: team())
    record("missing_auth_401", lambda: call(chat, prompt(), expect=401))
    record("invalid_auth_401", lambda: call(chat, prompt(), key="tmt_bad_invalid", expect=401))
    record("malformed_json_400", lambda: call(chat, key=key, raw_body=b"{not-json", expect=400))
    record("invalid_eval_team_rpm_400", lambda: call("/api/eval/team", {"rpm": -1}, expect=400))
    record("invalid_eval_team_budget_400", lambda: call("/api/eval/team", {"budget_inr": "ten"}, expect=400))
    record("invalid_eval_team_topics_400", lambda: call("/api/eval/team", {"blocked_topics": "gambling"}, expect=400))

    def _chat_auto() -> dict[str, Any]:
        result, headers = call(chat, prompt(), key)
        assert result["object"] == "chat.completion"
        assert result["choices"][0]["message"]["content"]
        assert headers["X-Request-Id"] and headers["X-Tomato-Provider"] in names
        return {"provider": headers["X-Tomato-Provider"], "cache": headers["X-Tomato-Cache"]}

    auto_meta = record("chat_auto_json", _chat_auto)

    chaos_results: dict[str, str] = {}
    if len(set(names)) >= 2:
        for name in names:
            def _chaos(target: str = name) -> str:
                body = prompt("unrecognized-model-test")
                body.update(stream=True, stream_options={"include_usage": True})
                events, h = call(chat, body, key, chaos=target)
                assert h["X-Tomato-Provider"] in names and h["X-Tomato-Provider"] != target
                assert h["X-Tomato-Cache"] == "bypass"
                assert all(e["object"] == "chat.completion.chunk" for e in events)
                choices = [c for e in events for c in e["choices"]]
                assert any(c["delta"].get("content") for c in choices)
                assert choices[-1]["finish_reason"] == "stop"
                assert events[-1]["choices"] == [] and events[-1]["usage"]["total_tokens"] > 0
                return str(h["X-Tomato-Provider"])

            chaos_results[name] = record(f"chaos_stream_fail_{name}", _chaos)
    else:
        def _single_stream() -> str:
            body = prompt("unrecognized-model-test")
            body.update(stream=True, stream_options={"include_usage": True})
            events, h = call(chat, body, key)
            assert h["X-Tomato-Provider"] in names
            assert all(e["object"] == "chat.completion.chunk" for e in events)
            choices = [c for e in events for c in e["choices"]]
            assert any(c["delta"].get("content") for c in choices)
            assert choices[-1]["finish_reason"] == "stop"
            assert events[-1]["choices"] == [] and events[-1]["usage"]["total_tokens"] > 0
            return str(h["X-Tomato-Provider"])

        def _single_chaos_503() -> str:
            target = names[0]
            err, _ = call(chat, prompt("auto"), key, chaos=target, expect=503)
            assert err["error"]["code"] == "providers_unavailable"
            return "honest_503_no_backup_provider"

        record("stream_unknown_model_single_provider", _single_stream)
        chaos_results[names[0]] = record(f"chaos_single_provider_503_{names[0]}", _single_chaos_503)

    def _rpm() -> None:
        limited = team(rpm=1)
        call(chat, prompt(), limited)
        error, _ = call(chat, prompt(), limited, expect=429)
        assert error["error"]["code"] == "rpm_exceeded"

    def _zero_budget() -> None:
        error, _ = call(chat, prompt(), team(budget_inr=0), expect=429)
        assert error["error"]["code"] == "budget_exceeded"

    def _blocked_topic() -> None:
        blocked = team(blocked_topics=["gambling"])
        error, _ = call(chat, prompt(message="Explain gambling."), blocked, expect=400)
        assert error["error"]["code"] == "topic_blocked"

    record("rpm_exceeded_429", _rpm)
    record("zero_budget_429", _zero_budget)
    record("blocked_topic_400", _blocked_topic)

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "base_url": base,
        "providers": names,
        "independent_provider_redundancy": len(set(names)) >= 2,
        "auto_chat": auto_meta,
        "chaos_failover": chaos_results,
        "checks_passed": sum(1 for c in checks if c["status"] == "PASS"),
        "checks_failed": sum(1 for c in checks if c["status"] == "FAIL"),
        "checks": checks,
    }
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("Public contract smoke checks passed for", ", ".join(names))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
