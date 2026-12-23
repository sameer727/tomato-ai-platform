import { useMemo, useState } from "react";
import type { DataBundle } from "../App";
import { AnimatedTomato } from "../components/AnimatedTomato";
import { legacyArt } from "../mascots";
import { BarChart, LineChart } from "../components/charts";
import { Empty, Metric, Sparkline } from "../components/ui";
import { money, count, ms, pct } from "../lib/format";

type Range = "24h" | "7d" | "all";

export default function Analytics({ data }: { data: DataBundle }) {
  const { metrics, traces, teams, meta } = data;
  const [range, setRange] = useState<Range>("all");
  const [teamId, setTeamId] = useState("");
  const [provider, setProvider] = useState("");

  const filtered = useMemo(() => {
    const cutoff = range === "24h" ? Date.now() - 864e5 : range === "7d" ? Date.now() - 7 * 864e5 : 0;
    return traces.filter((t) => {
      if (cutoff && Date.parse(t.created_at) < cutoff) return false;
      if (teamId && t.team_id !== teamId) return false;
      if (provider && t.selected_provider !== provider) return false;
      return true;
    });
  }, [traces, range, teamId, provider]);

  const byHour = useMemo(() => {
    const buckets = new Map<string, { requests: number; errors: number; spend: number; lat: number[] }>();
    filtered.forEach((t) => {
      const d = new Date(t.created_at);
      if (Number.isNaN(d.getTime())) return;
      const key = `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}h`;
      const b = buckets.get(key) || { requests: 0, errors: 0, spend: 0, lat: [] };
      b.requests += 1;
      if (t.status_code >= 400) b.errors += 1;
      b.spend += Number(t.cost_inr || 0);
      if (t.outcome === "success") b.lat.push(Number(t.total_latency_ms));
      buckets.set(key, b);
    });
    return [...buckets.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [filtered]);

  const requestsSeries = byHour.map(([x, v]) => ({ x, y: v.requests }));
  const spendSeries = byHour.map(([x, v]) => ({ x, y: Number(v.spend.toFixed(4)) }));
  const teamSeries = (metrics?.spend_by_team || []).map((s) => ({ x: s.team_name || s.team_id, y: Number(s.spend_inr) }));

  const p50 = useMemo(() => {
    const vals = filtered.filter((t) => t.outcome === "success").map((t) => Number(t.total_latency_ms)).sort((a, b) => a - b);
    return vals.length ? vals[Math.floor(vals.length * 0.5)] : null;
  }, [filtered]);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Analytics</h1>
          <p className="page-sub">Every chart below is drawn from the loaded trace window and the settled ledger — no synthetic series.</p>
        </div>
        <div className="row">
          <select className="select" style={{ width: 140 }} value={range} onChange={(e) => setRange(e.target.value as Range)} aria-label="Range">
            <option value="24h">Last 24h</option>
            <option value="7d">Last 7 days</option>
            <option value="all">All loaded</option>
          </select>
          <select className="select" style={{ width: 170 }} value={teamId} onChange={(e) => setTeamId(e.target.value)} aria-label="Team filter">
            <option value="">All teams</option>
            {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
          <select className="select" style={{ width: 150 }} value={provider} onChange={(e) => setProvider(e.target.value)} aria-label="Provider filter">
            <option value="">All providers</option>
            {(meta?.providers || []).map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
          <AnimatedTomato action="traces" size={84} className="page-head__art" fallback={legacyArt("traces")} />
        </div>
      </div>

      <div className="grid grid--4">
        <div className="card"><Metric label="Requests in window" value={count(filtered.length)} hint={`${filtered.filter((t) => t.status_code >= 400).length} failed`} /></div>
        <div className="card"><Metric label="p50 latency" value={ms(p50)} hint={`p95 ${ms(metrics?.p95_latency_ms)}`} /></div>
        <div className="card"><Metric label="Settled spend" value={money(metrics?.total_spend_inr ?? 0)} hint={`Holds ${money(metrics?.total_held_inr ?? 0)}`} /></div>
        <div className="card"><Metric label="Cache hit rate" value={metrics?.cache_hit_rate != null ? pct(metrics.cache_hit_rate) : "—"} hint={`${count(metrics?.cache_hits ?? 0)} hits · ${count(metrics?.cache_misses ?? 0)} misses`} /></div>
      </div>

      <div className="grid grid--2">
        <section className="card">
          <div className="card__head"><span className="card__label">Requests over time</span><span className="badge">{filtered.length} samples</span></div>
          {requestsSeries.length ? <LineChart data={requestsSeries} format={(v) => String(Math.round(v))} /> : <Empty title="No requests in range" body="Widen the range or send a request from the playground." />}
        </section>
        <section className="card">
          <div className="card__head"><span className="card__label">Spend over time (₹)</span><span className="badge">Trace costs</span></div>
          {spendSeries.length ? <LineChart data={spendSeries} color="var(--blue-ocean)" format={(v) => `₹${v.toFixed(2)}`} /> : <Empty title="No spend in range" body="Spend appears once requests settle." />}
        </section>
      </div>

      <div className="grid grid--2">
        <section className="card">
          <div className="card__head"><span className="card__label">Spend by team</span></div>
          {teamSeries.length ? <BarChart data={teamSeries} color="var(--tomato)" format={(v) => `₹${Number(v).toFixed(1)}`} /> : <Empty title="No settled spend" body="Team-level spend comes from usage_ledger rows." />}
        </section>
        <section className="card">
          <div className="card__head"><span className="card__label">Latency distribution</span></div>
          {filtered.length ? (
            <div className="stack">
              <Sparkline values={filtered.slice(-40).map((t) => Number(t.total_latency_ms))} />
              <div className="row" style={{ justifyContent: "space-between" }}>
                <span className="card__hint">min {ms(Math.min(...filtered.map((t) => Number(t.total_latency_ms))))}</span>
                <span className="card__hint">max {ms(Math.max(...filtered.map((t) => Number(t.total_latency_ms))))}</span>
              </div>
              <table>
                <thead><tr><th>Outcome</th><th>Count</th><th>Share</th></tr></thead>
                <tbody>
                  {Object.entries(filtered.reduce((acc: Record<string, number>, t) => { acc[t.outcome] = (acc[t.outcome] || 0) + 1; return acc; }, {})).map(([k, v]) => (
                    <tr key={k}><td>{k}</td><td className="num">{v}</td><td className="num">{pct(v / filtered.length)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Empty title="No latency samples" body="Successful requests are required to compute latency percentiles." />}
        </section>
      </div>

      <section className="card">
        <div className="card__head"><span className="card__label">Routing and cache quality</span><AnimatedTomato action="routing" size={72} fallback={legacyArt("routing")} /></div>
        <div className="grid grid--3" style={{ gap: 12 }}>
          <div className="hero__stat"><div className="card__label">Fallback rate</div><b>{pct(metrics?.fallback_rate ?? 0)}</b></div>
          <div className="hero__stat"><div className="card__label">Error rate</div><b>{pct(metrics?.error_rate ?? 0)}</b></div>
          <div className="hero__stat"><div className="card__label">RPM denials</div><b>{count(metrics?.rpm_denials ?? 0)}</b></div>
        </div>
      </section>
    </>
  );
}
