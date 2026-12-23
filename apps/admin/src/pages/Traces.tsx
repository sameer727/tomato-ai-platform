import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import type { DataBundle } from "../App";
import { AnimatedTomato } from "../components/AnimatedTomato";
import { legacyArt } from "../mascots";
import { Empty, Status } from "../components/ui";
import { ms, money, relative, shortId } from "../lib/format";
import type { TraceDetail, TraceRow } from "../lib/types";

function tone(t: TraceRow): "ok" | "err" | "warn" {
  if (t.status_code === 429) return "warn";
  if (t.status_code >= 200 && t.status_code < 400 && !t.error_code &&
      !/^(failed|error|aborted|cancelled|canceled|interrupted|incomplete|stream_error)$/i.test(t.outcome)) return "ok";
  return "err";
}

export function TraceDetailView({ trace }: { trace: TraceDetail }) {
  const redactions = Object.entries(trace.redactions || {}).filter(([, count]) => count > 0);
  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="mono">{trace.request_id}</span>
        <Status tone={tone(trace)}>{trace.status_code} {trace.outcome}</Status>
      </div>

      <div className="grid grid--2" style={{ gap: 10 }}>
        <div className="hero__stat"><div className="card__label">Provider</div><b>{trace.selected_provider || "—"}</b></div>
        <div className="hero__stat"><div className="card__label">Model</div><b className="mono">{trace.selected_model || "—"}</b></div>
        <div className="hero__stat"><div className="card__label">Latency</div><b>{ms(trace.total_latency_ms)}</b></div>
        <div className="hero__stat"><div className="card__label">First content</div><b>{ms(trace.first_content_ms)}</b></div>
        <div className="hero__stat"><div className="card__label">Tokens</div><b>{trace.total_tokens}</b></div>
        <div className="hero__stat"><div className="card__label">Cost</div><b>{money(trace.cost_inr)}</b></div>
        <div className="hero__stat"><div className="card__label">Cache</div><b>{trace.cache_status}</b></div>
        <div className="hero__stat"><div className="card__label">Gateway overhead</div><b>{ms(trace.overhead_ms)}</b></div>
      </div>

      <section>
        <div className="card__label" style={{ marginBottom: 6 }}>Routing decision</div>
        <div className="row" style={{ gap: 6 }}>
          <span className="badge">route {trace.route_name}</span>
          <span className="badge">policy {trace.policy} v{trace.policy_revision}</span>
          <span className="badge">requested {trace.requested_model}</span>
          {trace.fallback_used ? <Status tone="warn">fallback {trace.fallback_reason || ""}</Status> : <Status tone="ok">no fallback</Status>}
          {trace.prompt_slug && <span className="badge">{trace.prompt_slug}{trace.prompt_version != null ? ` v${trace.prompt_version}` : ""}</span>}
          {trace.error_code && <Status tone="err">{trace.error_code}</Status>}
          {trace.chaos_target && <Status tone="info">chaos {trace.chaos_target}</Status>}
        </div>
      </section>

      <section>
        <div className="card__label" style={{ marginBottom: 6 }}>Attempts</div>
        {trace.attempts.length === 0 ? (
          <Empty title="No upstream attempts" body="Cache hits and pre-dispatch denials produce no provider attempt." />
        ) : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>#</th><th>Provider</th><th>Model</th><th>Status</th><th>Latency</th><th>Tokens</th><th>Cost</th></tr></thead>
              <tbody>
                {trace.attempts.map((a) => (
                  <tr key={a.attempt_id}>
                    <td>{a.attempt_index}</td>
                    <td>{a.provider}{a.injected ? " (injected)" : ""}</td>
                    <td className="mono">{a.model_alias}</td>
                    <td><Status tone={a.status === "ok" ? "ok" : a.status === "injected_failure" ? "warn" : "err"}>{a.status}</Status></td>
                    <td className="num">{ms(a.latency_ms)}</td>
                    <td className="num">{a.prompt_tokens + a.completion_tokens}</td>
                    <td className="num">{money(a.cost_inr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section>
        <div className="card__label" style={{ marginBottom: 6 }}>Safety</div>
        {redactions.length === 0 ? (
          <Status tone="neutral">No redactions recorded</Status>
        ) : (
          <div className="row" style={{ gap: 6 }}>
            {redactions.map(([k, v]) => <span key={k} className="badge badge--warn">{k} × {v}</span>)}
          </div>
        )}
        <p className="card__hint" style={{ marginTop: 6 }}>
          This panel shows redaction counts by category.
        </p>
      </section>
    </div>
  );
}

export default function Traces({ data }: { data: DataBundle }) {
  const { traces, openTrace, meta, refresh } = data;
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState("");
  const [status, setStatus] = useState("");
  const [cache, setCache] = useState("");
  const [fallback, setFallback] = useState(false);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return traces.filter((t) => {
      if (needle && !t.request_id.toLowerCase().includes(needle)) return false;
      if (provider && t.selected_provider !== provider) return false;
      if (cache && t.cache_status !== cache) return false;
      if (fallback && !t.fallback_used) return false;
      if (status === "error" && tone(t) === "ok") return false;
      if (status === "ok" && tone(t) !== "ok") return false;
      return true;
    });
  }, [traces, query, provider, cache, fallback, status]);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Trace explorer</h1>
          <p className="page-sub">Inspect routing, provider attempts, cache use and cost. New traces may take a moment to appear.</p>
        </div>
        <div className="row">
          <button className="btn" onClick={refresh}>Refresh</button>
          <AnimatedTomato action="traces" size={84} className="page-head__art" fallback={legacyArt("traces")} />
        </div>
      </div>

      <section className="card">
        <div className="row">
          <div className="search" style={{ background: "var(--surface-2)", maxWidth: 320 }}>
            <Search size={16} color="#767676" />
            <input placeholder="Search request ID" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search request ID" />
          </div>
          <select className="select" style={{ width: 150 }} value={provider} onChange={(e) => setProvider(e.target.value)} aria-label="Provider filter">
            <option value="">All providers</option>
            {(meta?.providers || []).map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
          <select className="select" style={{ width: 130 }} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter">
            <option value="">All statuses</option>
            <option value="ok">Success</option>
            <option value="error">Failed</option>
          </select>
          <select className="select" style={{ width: 130 }} value={cache} onChange={(e) => setCache(e.target.value)} aria-label="Cache filter">
            <option value="">Any cache</option>
            <option value="hit">Hit</option>
            <option value="miss">Miss</option>
            <option value="bypass">Bypass</option>
          </select>
          <label className="row" style={{ gap: 6 }}>
            <input type="checkbox" checked={fallback} onChange={(e) => setFallback(e.target.checked)} /> Fallback only
          </label>
          <span className="spacer" />
          <span className="card__hint">{filtered.length} of {traces.length}</span>
        </div>
      </section>

      <div className="card card--flush">
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Request</th><th>Provider</th><th>Model</th><th>Status</th><th>Cache</th><th>Fallback</th><th>Latency</th><th>Cost ₹</th><th>When</th><th /></tr>
            </thead>
            <tbody>
              {filtered.map((t) => (
                <tr key={t.request_id}>
                  <td className="mono">{shortId(t.request_id, 18)}</td>
                  <td>{t.selected_provider || "—"}</td>
                  <td className="mono">{t.selected_model || "—"}</td>
                  <td><Status tone={tone(t)}>{t.status_code} {t.outcome}</Status></td>
                  <td><span className="badge">{t.cache_status}</span></td>
                  <td>{t.fallback_used ? <Status tone="warn">yes</Status> : <span className="card__hint">no</span>}</td>
                  <td className="num">{ms(t.total_latency_ms)}</td>
                  <td className="num">{money(t.cost_inr)}</td>
                  <td className="sub">{relative(t.created_at)}</td>
                  <td><button className="btn btn--sm" aria-label={`Inspect request ${t.request_id}`} onClick={() => openTrace(t.request_id)}>Inspect</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {filtered.length === 0 && <Empty title="No matching traces" body="Clear filters or send a request from the playground." />}
      </div>
    </>
  );
}
