import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

base = sys.argv[1].rstrip("/")
chat = "/v1/chat/completions"


def call(path, body=None, key=None, chaos=None, expect=200):
    data = None if body is None else json.dumps(body).encode()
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
        assert res.status == expect, (path, res.status, expect, res.read().decode("utf-8", errors="replace"))
        if res.headers.get_content_type() == "text/event-stream":
            rows = [line[5:].strip() for line in res if line.startswith(b"data:")]
            assert rows and rows[-1] == b"[DONE]" and rows.count(b"[DONE]") == 1
            return [json.loads(row) for row in rows[:-1]], res.headers
        return json.load(res), res.headers


def team(**opts):
    result, _ = call("/api/eval/team", opts)
    assert set(result) == {"api_key"} and result["api_key"]
    return result["api_key"]


def prompt(model="auto", message="Reply with OK."):
    return {"model": model, "messages": [{"role": "user", "content": message}]}


info, _ = call("/api/eval/providers")
names = info["providers"]
assert set(info) == {"providers"} and len(set(names)) >= 2
key = team()
call(chat, prompt(), expect=401)
result, headers = call(chat, prompt(), key)
assert result["object"] == "chat.completion"
assert result["choices"][0]["message"]["content"]
assert headers["X-Request-Id"] and headers["X-Tomato-Provider"] in names

for name in names:
    body = prompt("unrecognized-model-test")
    body.update(stream=True, stream_options={"include_usage": True})
    events, h = call(chat, body, key, chaos=name)
    assert h["X-Tomato-Provider"] in names and h["X-Tomato-Provider"] != name
    assert h["X-Tomato-Cache"] == "bypass"
    assert all(e["object"] == "chat.completion.chunk" for e in events)
    choices = [c for e in events for c in e["choices"]]
    assert any(c["delta"].get("content") for c in choices)
    assert choices[-1]["finish_reason"] == "stop"
    assert events[-1]["choices"] == [] and events[-1]["usage"]["total_tokens"] > 0

limited = team(rpm=1)
call(chat, prompt(), limited)
error, _ = call(chat, prompt(), limited, expect=429)
assert error["error"]["code"] == "rpm_exceeded"
error, _ = call(chat, prompt(), team(budget_inr=0), expect=429)
assert error["error"]["code"] == "budget_exceeded"
blocked = team(blocked_topics=["gambling"])
error, _ = call(chat, prompt(message="Explain gambling."), blocked, expect=400)
assert error["error"]["code"] == "topic_blocked"
print("Public contract smoke checks passed for", ", ".join(names))
