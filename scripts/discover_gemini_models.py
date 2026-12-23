"""Discover distinct accessible text models on GEMINI_API_KEY (never prints the key)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(override=True)


def main() -> int:
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY missing", file=sys.stderr)
        return 1
    base = os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/").rstrip("/")
    ml = httpx.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"}, timeout=15)
    ml.raise_for_status()
    all_ids = sorted(m["id"].replace("models/", "") for m in ml.json()["data"])
    skip_words = ("embed", "imagen", "veo", "tts", "audio", "image", "aqa", "live", "banana", "lyria", "robotics", "computer-use")
    text_ids = [m for m in all_ids if not any(x in m.lower() for x in skip_words)]
    print(f"Found {len(text_ids)} text-like models out of {len(all_ids)} total:")
    print(json.dumps(text_ids, indent=2))

    # Minimal candidate set prioritizing distinct families/sizes, small token usage
    probe_list = [
        m for m in text_ids
        if m in (
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash-lite",
            "gemini-3-flash-preview",
            "gemini-3.6-flash",
            "gemini-3.7-flash",
            "gemma-3-27b-it",
            "gemma-3-12b-it",
            "gemma-3-4b-it",
            "gemma-4-31b-it",
            "gemma-4-26b-a4b-it",
            "gemini-flash-lite-latest",
            "gemini-flash-latest",
            "gemini-2.5-pro",
            "gemini-3.1-pro-preview",
        )
    ]
    print(f"\nProbing {len(probe_list)} distinct candidates (max_tokens=16):")
    working = []
    for mid in probe_list:
        t0 = time.monotonic()
        # Try with reasoning_effort='none' first; if 400 on gemma, retry without it
        for extra in ({"reasoning_effort": "none"}, {}):
            try:
                body = {"model": mid, "messages": [{"role": "user", "content": "Reply with OK."}], "max_tokens": 16, **extra}
                r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=18)
                dt = round((time.monotonic() - t0) * 1000, 1)
                if r.status_code == 200:
                    data = r.json()
                    c = (data["choices"][0]["message"].get("content") or "").strip()
                    u = data.get("usage", {})
                    print(f"OK   {mid:28s} {dt:7.1f}ms extra={extra} content={c!r} usage={u}")
                    working.append({"model_id": mid, "latency_ms": dt, "extra": extra, "content": c, "usage": u})
                    break
                if r.status_code == 400 and extra:
                    continue
                msg = r.text.replace(key, "[REDACTED]")[:140].replace("\n", " ")
                print(f"HTTP {mid:28s} {r.status_code} {dt:7.1f}ms {msg}")
                break
            except Exception as exc:
                dt = round((time.monotonic() - t0) * 1000, 1)
                print(f"ERR  {mid:28s} {type(exc).__name__} {dt:7.1f}ms")
                break
    print(f"\nWorking models ({len(working)}):", [w["model_id"] for w in working])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
