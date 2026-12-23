import { useMemo, useState } from "react";
import { Route, ShieldCheck, FlaskConical } from "lucide-react";
import type { DataBundle } from "../App";
import { AnimatedTomato } from "../components/AnimatedTomato";
import { legacyArt } from "../mascots";
import { api } from "../lib/api";
import { Empty, Status } from "../components/ui";
import type { Team } from "../lib/types";

type SafetyForm = {
  blocked_topics: string;
  cache_enabled: boolean;
  cache_threshold: string;
  cache_ttl_seconds: string;
  rpm_limit: string;
};

export default function Routing({ data, selectedTeam }: { data: DataBundle; selectedTeam: string }) {
  const { teams, meta, metrics, ab, shadow, toast, refresh } = data;
  const team: Team | undefined = teams.find((t) => t.id === selectedTeam);

  const [routeTeam, setRouteTeam] = useState(selectedTeam || teams[0]?.id || "");
  const [policy, setPolicy] = useState(team?.default_policy || "cheapest");
  const [primary, setPrimary] = useState("openai");
  const [safety, setSafety] = useState<SafetyForm | null>(null);

  const current = teams.find((t) => t.id === (routeTeam || selectedTeam));
  const providers = meta?.providers || ["openai", "anthropic"];

  const breakerRows = useMemo(() => {
    const entries = Object.entries(metrics?.breakers || {});
    if (entries.length) return entries;
    return providers.map((p) => [`${p}:configured`, { state: "closed", recent_failures: 0 }] as const);
  }, [metrics, providers]);

  async function savePolicy() {
    const order = primary === "openai" ? ["openai", "anthropic"] : ["anthropic", "openai"];
    try {
      await api.put(`/api/admin/teams/${routeTeam}/routes/default`, { policy, provider_order: order });
      toast(`Default route updated · ${policy} · prefers ${primary}`);
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  async function saveSafety() {
    if (!safety || !current) return;
    try {
      await api.patch(`/api/admin/teams/${current.id}`, {
        blocked_topics: safety.blocked_topics.split(",").map((s) => s.trim()).filter(Boolean),
        cache_enabled: safety.cache_enabled,
        cache_threshold: Number(safety.cache_threshold),
        cache_ttl_seconds: Number(safety.cache_ttl_seconds),
        rpm_limit: Number(safety.rpm_limit),
      });
      toast("Safety and cache settings saved — policy revision bumped");
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  function loadSafety(t: Team) {
    setSafety({
      blocked_topics: (t.blocked_topics || []).join(", "),
      cache_enabled: Boolean(t.cache_enabled ?? 1),
      cache_threshold: "0.93",
      cache_ttl_seconds: "900",
      rpm_limit: String(t.rpm_limit),
    });
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Routing & providers</h1>
          <p className="page-sub">Policy ranking, provider order, circuit health and per-team safety controls.</p>
        </div>
        <div className="row">
          <Status tone={meta?.eval_hooks ? "warn" : "neutral"}>{meta?.eval_hooks ? "Eval hooks enabled" : "Eval hooks disabled"}</Status>
          <AnimatedTomato action="routing" size={84} className="page-head__art" fallback={legacyArt("routing")} />
        </div>
      </div>

      <div className="grid grid--2">
        <section className="card">
          <div className="card__head"><span className="card__label">Route policy</span><Route size={16} /></div>
          <div className="stack">
            <label>
              <span className="card__label">Team</span>
              <select className="select" value={routeTeam} onChange={(e) => setRouteTeam(e.target.value)}>
                {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </label>
            <div className="grid grid--2" style={{ gap: 10 }}>
              <label>
                <span className="card__label">Policy</span>
                <select className="select" value={policy} onChange={(e) => setPolicy(e.target.value)}>
                  <option value="cheapest">Cheapest (estimated ₹)</option>
                  <option value="fastest">Fastest (rolling p50)</option>
                  <option value="best_quality">Best quality (rank)</option>
                </select>
              </label>
              <label>
                <span className="card__label">Preferred provider</span>
                <select className="select" value={primary} onChange={(e) => setPrimary(e.target.value)}>
                  {providers.map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
              </label>
            </div>
            <div className="row">
              <button className="btn btn--primary" onClick={savePolicy}>Save new revision</button>
              <span className="card__hint">Creates an immutable revision; new requests pick it up without a deploy.</span>
            </div>
          </div>
        </section>

        <section className="card">
          <div className="card__head"><span className="card__label">Circuit breakers</span><ShieldCheck size={16} /></div>
          <div className="stack" style={{ gap: 6 }}>
            {breakerRows.map(([key, v]) => (
              <div key={key} className="row" style={{ justifyContent: "space-between" }}>
                <span className="mono">{key}</span>
                <div className="row" style={{ gap: 8 }}>
                  <span className="card__hint">{v.recent_failures} failures</span>
                  <Status tone={v.state === "closed" ? "ok" : v.state === "open" ? "err" : "warn"}>{v.state}</Status>
                </div>
              </div>
            ))}
          </div>
          <p className="card__hint" style={{ marginTop: 10 }}>Five real qualifying failures inside 30 s open a circuit; a single leased probe decides recovery.</p>
        </section>
      </div>

      <section className="card">
        <div className="card__head">
          <span className="card__label">Safety & cache controls</span>
          <div className="row">
            <AnimatedTomato action="guardrails" size={80} fallback={legacyArt("guardrails")} />
            <select
            className="select"
            style={{ width: 220 }}
            value={current?.id || ""}
            onChange={(e) => {
              const t = teams.find((x) => x.id === e.target.value);
              if (t) loadSafety(t);
            }}
            aria-label="Team for safety settings"
          >
              <option value="">Choose a team…</option>
              {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </div>
        </div>
        {safety ? (
          <div className="grid grid--2" style={{ gap: 12 }}>
            <label>
              <span className="card__label">Blocked topics (comma separated)</span>
              <input className="input" value={safety.blocked_topics} onChange={(e) => setSafety({ ...safety, blocked_topics: e.target.value })} placeholder="gambling, crypto-trading" />
            </label>
            <label>
              <span className="card__label">RPM limit for new keys</span>
              <input className="input" value={safety.rpm_limit} onChange={(e) => setSafety({ ...safety, rpm_limit: e.target.value })} inputMode="numeric" />
            </label>
            <label>
              <span className="card__label">Cache similarity threshold</span>
              <input className="input" value={safety.cache_threshold} onChange={(e) => setSafety({ ...safety, cache_threshold: e.target.value })} inputMode="decimal" />
            </label>
            <label>
              <span className="card__label">Cache TTL (seconds)</span>
              <input className="input" value={safety.cache_ttl_seconds} onChange={(e) => setSafety({ ...safety, cache_ttl_seconds: e.target.value })} inputMode="numeric" />
            </label>
            <label className="row" style={{ gap: 6 }}>
              <input type="checkbox" checked={safety.cache_enabled} onChange={(e) => setSafety({ ...safety, cache_enabled: e.target.checked })} />
              Semantic cache enabled for this team
            </label>
            <div className="row">
              <button className="btn btn--primary" onClick={saveSafety}>Save controls</button>
            </div>
          </div>
        ) : (
          <Empty title="Pick a team" body="Safety controls are scoped per team. Select one above to edit blocked topics and cache settings." />
        )}
      </section>

      <div className="grid grid--2">
        <section className="card">
          <div className="card__head"><span className="card__label">A/B experiment</span><FlaskConical size={16} /></div>
          {(ab.experiments || []).length === 0 ? (
            <Empty title="No experiment" body="A/B assignments are sticky per session so a session never flips variant." />
          ) : (
            ab.experiments.map((exp) => (
              <div key={exp.id} className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <div>
                  <strong>{exp.name}</strong>
                  <div className="card__hint">{exp.variant_a_provider} vs {exp.variant_b_provider} · split {(exp.split_ratio * 100).toFixed(0)}%</div>
                </div>
                <Status tone={exp.active ? "ok" : "neutral"}>{exp.active ? "running" : "stopped"}</Status>
              </div>
            ))
          )}
          {(ab.stats || []).length > 0 && (
            <table style={{ marginTop: 8 }}>
              <thead><tr><th>Variant</th><th>Requests</th><th>Avg latency</th><th>Cost</th></tr></thead>
              <tbody>
                {ab.stats.map((s: any) => (
                  <tr key={s.ab_variant}><td>{s.ab_variant}</td><td className="num">{s.requests}</td><td className="num">{Number(s.avg_latency_ms).toFixed(1)} ms</td><td className="num">₹{Number(s.total_cost_inr).toFixed(4)}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="card">
          <div className="card__head"><span className="card__label">Shadow traffic (G3)</span><span className="badge">{shadow.sample_count} samples</span></div>
          <p className="card__hint">
            Exact agreement compares the primary answer to the candidate answer and is not a measure of correctness.
          </p>
          <div className="hero__stat" style={{ marginTop: 10 }}>
            <div className="card__label">Agreement</div>
            <b>{shadow.agreement_rate != null ? `${(shadow.agreement_rate * 100).toFixed(1)}%` : "—"}</b>
          </div>
          {shadow.comparisons.slice(0, 5).map((c: any) => (
            <div key={c.id} className="row" style={{ justifyContent: "space-between", marginTop: 6 }}>
              <span className="mono">{String(c.request_id).slice(0, 16)}</span>
              <span className="card__hint">{c.primary_provider} → {c.shadow_provider}</span>
              <Status tone={c.exact_agreement ? "ok" : "warn"}>{c.exact_agreement ? "match" : "differs"}</Status>
            </div>
          ))}
        </section>
      </div>
    </>
  );
}
