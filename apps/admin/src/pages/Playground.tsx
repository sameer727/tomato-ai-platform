import { useEffect, useRef, useState } from "react";
import { Play, Square } from "lucide-react";
import type { DataBundle } from "../App";
import { PlaygroundTomato, type PlaygroundState } from "../components/TomatoScenes";
import { legacyArt } from "../mascots";
import { api, streamChat } from "../lib/api";
import { consumeSse, type ChatUsage } from "../lib/sse";
import { CopyButton, Empty, Skeleton, Status } from "../components/ui";
import { money, ms, pct } from "../lib/format";

interface ToolCallBuffer {
  [index: number]: { id?: string; name?: string; arguments: string };
}

export default function Playground({ data, selectedTeam, apiKey, onApiKey }: { data: DataBundle; selectedTeam: string; apiKey: string; onApiKey: (v: string) => void }) {
  const { meta, toast, openTrace, refresh } = data;
  const [model, setModel] = useState("auto");
  const [policy, setPolicy] = useState("cheapest");
  const [message, setMessage] = useState(
    "Reply with OK.\n\nSystem prompt aside, keep the answer to a single short sentence so the demo stays fast.",
  );
  const [temperature, setTemperature] = useState("0.2");
  const [maxTokens, setMaxTokens] = useState("160");
  const [stream, setStream] = useState(true);
  const [toolsOn, setToolsOn] = useState(false);
  const [schemaOn, setSchemaOn] = useState(false);
  const [chaos, setChaos] = useState("");
  const [tab, setTab] = useState<"response" | "json" | "usage" | "routing" | "trace">("response");

  const [running, setRunning] = useState(false);
  const [playgroundState, setPlaygroundState] = useState<PlaygroundState>("empty");
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [headers, setHeaders] = useState<Record<string, string>>({});
  const [usage, setUsage] = useState<ChatUsage | null>(null);
  const [toolCalls, setToolCalls] = useState<ToolCallBuffer>({});
  const [jsonBody, setJsonBody] = useState<string>("");
  const [latency, setLatency] = useState<{ total: number; ttft: number | null } | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const [keyInput, setKeyInput] = useState(apiKey);
  useEffect(() => { setKeyInput(apiKey); }, [apiKey]);
  function saveKey(value: string) {
    setKeyInput(value);
    onApiKey(value);
  }

  function buildBody(withStream: boolean) {
    const body: Record<string, unknown> = {
      model: model || "auto",
      messages: [{ role: "user", content: message }],
      temperature: Number(temperature) || 0,
      max_tokens: Math.max(1, Number(maxTokens) || 128),
      stream: withStream,
    };
    if (withStream) body.stream_options = { include_usage: true };
    if (toolsOn) {
      body.tools = [{
        type: "function",
        function: {
          name: "get_order",
          description: "Look up a mock order belonging to the signed-in customer.",
          parameters: {
            type: "object",
            properties: { order_id: { type: "string" } },
            required: ["order_id"],
            additionalProperties: false,
          },
        },
      }];
      body.tool_choice = { type: "function", function: { name: "get_order" } };
    }
    if (schemaOn) {
      body.response_format = {
        type: "json_schema",
        json_schema: {
          name: "refund_decision",
          strict: true,
          schema: {
            type: "object",
            properties: { decision: { type: "string", enum: ["review", "deny", "eligible"] } },
            required: ["decision"],
            additionalProperties: false,
          },
        },
      };
    }
    return body;
  }

  async function run() {
    if (!keyInput) {
      setError("Paste a team API key to send gateway requests.");
      return;
    }
    setRunning(true);
    setPlaygroundState("waiting");
    setError(null);
    setContent("");
    setUsage(null);
    setToolCalls({});
    setHeaders({});
    setJsonBody("");
    const started = performance.now();
    let ttft: number | null = null;
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      if (stream) {
        const { headers: h, reader, decoder } = await streamChat({ ...buildBody(true), model, messages: [{ role: "user", content: message }] }, keyInput, controller.signal);
        const hdrs: Record<string, string> = {};
        h.forEach((v, k) => { if (k.toLowerCase().startsWith("x-")) hdrs[k.toLowerCase()] = v; });
        setHeaders(hdrs);
        const buffer: ToolCallBuffer = {};
        let gotContent = false;
        const result = await consumeSse(reader, decoder, {
          onDelta: (d) => {
            if ((d.content || d.toolCalls.length) && !gotContent) {
              gotContent = true;
              setPlaygroundState("streaming");
            }
            if (d.content && ttft === null) ttft = performance.now() - started;
            if (d.content) setContent((prev) => prev + d.content);
            d.toolCalls.forEach((tc) => {
              buffer[tc.index] = {
                id: buffer[tc.index]?.id || tc.id,
                name: buffer[tc.index]?.name || tc.name,
                arguments: (buffer[tc.index]?.arguments || "") + tc.arguments,
              };
            });
            if (d.toolCalls.length) setToolCalls({ ...buffer });
          },
          onUsage: (u) => setUsage(u),
          onError: (code, msg) => { setPlaygroundState("error"); setError(`${code}: ${msg}`); },
        });
        setJsonBody(JSON.stringify({ events: result.raw.map((r) => { try { return JSON.parse(r); } catch { return r; } }) }, null, 2));
        if (!result.done) {
          setPlaygroundState("error");
          setError("Stream closed before [DONE].");
        } else {
          setPlaygroundState((prev) => (prev === "error" ? "error" : "complete"));
        }
      } else {
        const res = await fetch("/v1/chat/completions", {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${keyInput}` },
          body: JSON.stringify({ ...buildBody(false), model }),
        });
        const hdrs: Record<string, string> = {};
        res.headers.forEach((v, k) => { if (k.toLowerCase().startsWith("x-")) hdrs[k.toLowerCase()] = v; });
        setHeaders(hdrs);
        const payload = await res.json();
        if (!res.ok) throw new Error(payload?.error?.message || `HTTP ${res.status}`);
        ttft = performance.now() - started;
        setContent(payload.choices?.[0]?.message?.content || "");
        setUsage(payload.usage || null);
        setJsonBody(JSON.stringify(payload, null, 2));
        setPlaygroundState("complete");
      }
    } catch (err: any) {
      if (err?.name !== "AbortError") {
        setPlaygroundState("error");
        setError(err?.message || "Request failed");
      }
    } finally {
      setLatency({ total: performance.now() - started, ttft });
      setRunning(false);
      abortRef.current = null;
      refresh();
    }
  }

  function cancel() {
    abortRef.current?.abort();
    setRunning(false);
    setPlaygroundState(content ? "complete" : "empty");
  }

  const toolList = Object.values(toolCalls).filter((t) => t.name);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Gateway playground</h1>
          <p className="page-sub">Send a real request through <code className="mono">/v1/chat/completions</code> and inspect routing, cache and usage exactly as the gateway reported them.</p>
        </div>
        <Status tone={meta?.provider_mode === "live" ? "ok" : "warn"}>{meta?.provider_mode === "live" ? "Live providers" : "Simulated upstreams"}</Status>
      </div>

      <div className="split">
        <section className="card stack">
          <div className="grid grid--2" style={{ gap: 10 }}>
            <label>
              <span className="card__label">Model</span>
              <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
                <option value="auto">auto (policy)</option>
                {(meta?.models || []).map((m) => (
                  <option key={m.alias} value={m.alias}>{m.alias} · {m.provider}</option>
                ))}
              </select>
            </label>
            <label>
              <span className="card__label">Policy</span>
              <select className="select" value={policy} onChange={(e) => setPolicy(e.target.value)}>
                <option value="cheapest">Cheapest</option>
                <option value="fastest">Fastest</option>
                <option value="best_quality">Best quality</option>
              </select>
            </label>
            <label>
              <span className="card__label">Temperature</span>
              <input className="input" value={temperature} onChange={(e) => setTemperature(e.target.value)} inputMode="decimal" />
            </label>
            <label>
              <span className="card__label">Max tokens</span>
              <input className="input" value={maxTokens} onChange={(e) => setMaxTokens(e.target.value)} inputMode="numeric" />
            </label>
          </div>

          <label>
            <span className="card__label">Team API key {selectedTeam ? `· ${selectedTeam}` : ""}</span>
            <input className="input mono" placeholder="tmt_…" value={keyInput} onChange={(e) => saveKey(e.target.value.trim())} />
          </label>

          <label>
            <span className="card__label">User message</span>
            <textarea className="textarea" style={{ fontFamily: "var(--font-body)", fontSize: 13.5 }} value={message} onChange={(e) => setMessage(e.target.value)} rows={5} />
          </label>

          <div className="row">
            <label className="row" style={{ gap: 6 }}>
              <input type="checkbox" checked={stream} onChange={(e) => setStream(e.target.checked)} /> Stream
            </label>
            <label className="row" style={{ gap: 6 }}>
              <input type="checkbox" checked={toolsOn} onChange={(e) => setToolsOn(e.target.checked)} /> Force get_order tool
            </label>
            <label className="row" style={{ gap: 6 }}>
              <input type="checkbox" checked={schemaOn} onChange={(e) => setSchemaOn(e.target.checked)} /> JSON schema
            </label>
            {(meta?.eval_hooks || meta?.provider_mode === "simulator") && (
              <select className="select" style={{ width: 190 }} value={chaos} onChange={(e) => setChaos(e.target.value)} aria-label="Chaos injection">
                <option value="">No chaos</option>
                {(meta?.providers || []).map((p) => <option key={p} value={p}>Fail {p}</option>)}
              </select>
            )}
          </div>

          <div className="row">
            <button className="btn btn--primary" disabled={running || !keyInput} onClick={run}>
              <Play size={15} /> {running ? "Streaming…" : "Send request"}
            </button>
            {running && <button className="btn" onClick={cancel}><Square size={14} /> Cancel</button>}
          </div>
          <p className="card__hint">The playground cannot bypass auth, budgets or guardrails — it uses the same public contract as any SDK client.</p>
        </section>

        <section className="card" style={{ minHeight: 420 }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div className="seg" role="tablist" aria-label="Response views">
              {(["response", "json", "usage", "routing", "trace"] as const).map((t) => (
                <button key={t} role="tab" aria-selected={tab === t} aria-pressed={tab === t} onClick={() => setTab(t)}>{t}</button>
              ))}
            </div>
            {headers["x-tomato-provider"] && <Status tone="ok">{headers["x-tomato-provider"]}</Status>}
          </div>

          <div className="playground-status" role="status" aria-live="polite" data-playground-state={playgroundState}>
            {playgroundState !== "empty" ? (
              <PlaygroundTomato
                state={playgroundState}
                size={60}
                fallback={legacyArt(playgroundState === "complete" ? "success" : playgroundState === "error" ? "error" : "loading")}
              />
            ) : (
              <span className="playground-status__dot" aria-hidden="true" />
            )}
            <div>
              <div className="card__label">Request state</div>
              <div className="playground-status__label">
                {playgroundState === "empty" && "Ready — nothing sent yet"}
                {playgroundState === "waiting" && "Waiting for the first response…"}
                {playgroundState === "streaming" && "Streaming response…"}
                {playgroundState === "complete" && "Request complete"}
                {playgroundState === "error" && "Request failed — check the message below"}
              </div>
            </div>
          </div>

          {error && <div className="alert alert--err" role="alert" style={{ marginTop: 12 }}>{error}</div>}

          {tab === "response" && (
            <div style={{ marginTop: 14 }}>
              {!content && !running && !error && (
                <Empty title="Nothing sent yet" body="Pick a team key, tweak the prompt and send a request to watch the stream arrive." action={<PlaygroundTomato state="empty" fallback={legacyArt("empty")} />} />
              )}
              {running && !content && <Skeleton lines={3} />}
              {content && <div className="bubble bubble--agent" style={{ maxWidth: "100%" }}>{content}</div>}
              {toolList.length > 0 && (
                <div className="card" style={{ marginTop: 12, background: "var(--surface-2)", borderColor: "transparent" }}>
                  <div className="card__label">Tool calls</div>
                  {toolList.map((tc, i) => (
                    <div key={i} className="tool-step">
                      <code>{tc.name}</code>
                      <span className="mono">{tc.arguments || "…"}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "json" && (
            <div style={{ marginTop: 14 }}>
              {jsonBody ? (
                <>
                  <div className="row" style={{ justifyContent: "flex-end", marginBottom: 6 }}><CopyButton text={jsonBody} label="Copy JSON" /></div>
                  <pre className="code">{jsonBody}</pre>
                </>
              ) : <Empty title="No payload" body="Run a request to inspect the raw stream frames." />}
            </div>
          )}

          {tab === "usage" && (
            <div style={{ marginTop: 14 }} className="stack">
              {usage ? (
                <div className="grid grid--2" style={{ gap: 10 }}>
                  <div className="hero__stat"><div className="card__label">Prompt</div><b>{usage.prompt_tokens}</b></div>
                  <div className="hero__stat"><div className="card__label">Completion</div><b>{usage.completion_tokens}</b></div>
                  <div className="hero__stat"><div className="card__label">Total</div><b>{usage.total_tokens}</b></div>
                  <div className="hero__stat"><div className="card__label">Cost</div><b>{money((usage.total_tokens || 0) * 0.0001)}</b></div>
                </div>
              ) : <Empty title="No usage" body="The final usage chunk is only emitted for streamed requests with include_usage or JSON responses." />}
              <p className="card__hint">Cost shown here is an indicative token estimate; authoritative charges come from the settled ledger.</p>
            </div>
          )}

          {tab === "routing" && (
            <div style={{ marginTop: 14 }} className="stack">
              {Object.keys(headers).length === 0 ? <Empty title="No routing headers" body="Send a request to see X-Tomato-Provider, cache and fallback decisions." /> : (
                <>
                  {["x-tomato-provider", "x-tomato-cache", "x-tomato-fallback", "x-request-id"].map((k) => (
                    headers[k] ? (
                      <div key={k} className="row" style={{ justifyContent: "space-between" }}>
                        <span className="mono">{k}</span>
                        <span className="badge">{headers[k]}</span>
                      </div>
                    ) : null
                  ))}
                  {latency && (
                    <p className="card__hint">Client-observed total {ms(latency.total)} · TTFB {latency.ttft !== null ? ms(latency.ttft) : "—"}</p>
                  )}
                </>
              )}
            </div>
          )}

          {tab === "trace" && (
            <div style={{ marginTop: 14 }} className="stack">
              {headers["x-request-id"] ? (
                <>
                  <p className="card__hint">Open the trace for request <code className="mono">{headers["x-request-id"]}</code> to inspect attempts, redactions and settlement.</p>
                  <button className="btn btn--primary" onClick={() => openTrace(headers["x-request-id"])}>Open trace detail</button>
                  <button className="btn" onClick={() => api.post("/api/admin/evals", { dataset_id: "ds_support_triage_v1", prompt_slug: "support-triage", version_a: 1, version_b: 2 }).then(() => { toast("Evaluation queued"); data.navigate("evals"); }).catch((e) => toast(e.message, "err"))}>
                    Queue a 2×2 evaluation
                  </button>
                </>
              ) : <Empty title="No trace yet" body="Each gateway request produces a trace keyed by X-Request-Id." />}
            </div>
          )}

          {pct(0) && null}
        </section>
      </div>
    </>
  );
}
