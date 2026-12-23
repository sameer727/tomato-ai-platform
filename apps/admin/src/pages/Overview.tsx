import { useMemo } from "react";
import { Activity, ArrowRight, Database, Gauge, Wallet } from "lucide-react";
import type { DataBundle } from "../App";
import { AnimatedTomato } from "../components/AnimatedTomato";
import { legacyArt } from "../mascots";
import { Empty, Skeleton, Status } from "../components/ui";
import { money, count, ms, pct, relative } from "../lib/format";
import { LineChart } from "../components/charts";
import { TomatoHero } from "../components/tomato-hero";

export default function Overview({ data, selectedTeam }: { data: DataBundle; selectedTeam: string }) {
  const { meta, metrics, teams, traces, evalRuns, prompts, loading, openTrace, navigate } = data;

  const team = teams.find((t) => t.id === selectedTeam);
  const budgetPct = team ? Math.min(1, (team.spent_inr || 0) / Math.max(team.budget_inr, 0.01)) : 0;
  const recent = traces.slice(0, 7);
  const errors = traces.filter((t) => t.status_code >= 400).length;
  const redactions = traces.reduce(
    (acc, t) => acc + Object.values(t.redactions || {}).reduce((a, b) => a + b, 0),
    0,
  );
  const breakers = Object.entries(metrics?.breakers || {});
  const spendRows = metrics?.spend_by_team || [];
  const maxSpend = Math.max(0.0001, ...spendRows.map((s) => Number(s.spend_inr || 0)));

  // Hourly request buckets from the loaded traces (real timestamps only).
  const hourly = useMemo(() => {
    const buckets = new Map<string, { requests: number; errors: number }>();
    const now = Date.now();
    for (let i = 6; i >= 0; i--) {
      const d = new Date(now - i * 3600_000);
      buckets.set(`${String(d.getHours()).padStart(2, "0")}:00`, { requests: 0, errors: 0 });
    }
    traces.forEach((t) => {
      const ts = Date.parse(t.created_at);
      if (Number.isNaN(ts)) return;
      if (now - ts > 7 * 3600_000) return;
      const d = new Date(ts);
      const key = `${String(d.getHours()).padStart(2, "0")}:00`;
      const b = buckets.get(key);
      if (b) {
        b.requests += 1;
        if (t.status_code >= 400) b.errors += 1;
      }
    });
    return [...buckets.entries()].map(([x, v]) => ({ x, y: v.requests }));
  }, [traces]);

  const latestEval = evalRuns[0] || null;
  const hitRate = metrics?.cache_hit_rate ?? null;

  return (
    <>
      <TomatoHero
        live={meta?.provider_mode === "live"}
        teamLabel={team?.name}
        onPlayground={() => navigate("playground")}
        onAnalytics={() => navigate("analytics")}
        onTeams={() => navigate("teams")}
      />

      <div className="kpi-row">
        <div
          className="kpi kpi--link"
          role="button"
          tabIndex={0}
          onClick={() => navigate("analytics")}
          onKeyDown={(e) => e.key === "Enter" && navigate("analytics")}
        >
          <div className="kpi__head">
            <span className="card__label">Total requests</span>
            <span className="kpi__icon" style={{ background: "#eaf5ff", color: "#1a78c2" }}><Activity size={17} /></span>
          </div>
          <div className="kpi__value">{count(metrics?.total_requests ?? 0)}</div>
          <div className="kpi__foot">{errors} failed · {count(metrics?.rpm_denials ?? 0)} RPM denials</div>
        </div>

        <div
          className="kpi kpi--link"
          role="button"
          tabIndex={0}
          onClick={() => navigate("teams")}
          onKeyDown={(e) => e.key === "Enter" && navigate("teams")}
        >
          <div className="kpi__head">
            <span className="card__label">Settled spend</span>
            <div className="row" style={{ gap: 10, flexWrap: "nowrap", alignItems: "center" }}>
              <span className="kpi__icon" style={{ background: "#fff4e0", color: "#b07000" }}><Wallet size={17} /></span>
              <AnimatedTomato action="budget" size={42} className="kpi__mascot" fallback={legacyArt("budget")} />
            </div>
          </div>
          <div className="kpi__value">{money(metrics?.total_spend_inr ?? 0, true)}</div>
          <div className="progress" aria-hidden>
            <span style={{ width: `${budgetPct * 100}%` }} />
          </div>
          <div className="kpi__foot">
            {team
              ? `${pct(budgetPct)} of ${team.name} budget`
              : `Active holds ${money(metrics?.total_held_inr ?? 0)}`}
          </div>
        </div>

        <div
          className="kpi kpi--link"
          role="button"
          tabIndex={0}
          onClick={() => navigate("analytics")}
          onKeyDown={(e) => e.key === "Enter" && navigate("analytics")}
        >
          <div className="kpi__head">
            <span className="card__label">Cache hit rate</span>
            <span className="kpi__icon" style={{ background: "#e9f8ee", color: "#1b8a4b" }}><Database size={17} /></span>
          </div>
          <div className="kpi__value">{hitRate != null ? pct(hitRate) : "—"}</div>
          <div className="progress" aria-hidden>
            <span style={{ width: `${Math.round(Math.max(0, Math.min(1, hitRate ?? 0)) * 100)}%`, background: "#2f9e5b" }} />
          </div>
          <div className="kpi__foot">{count(metrics?.cache_hits ?? 0)} hits · {count(metrics?.cache_misses ?? 0)} misses</div>
        </div>

        <div
          className="kpi kpi--link"
          role="button"
          tabIndex={0}
          onClick={() => navigate("traces")}
          onKeyDown={(e) => e.key === "Enter" && navigate("traces")}
        >
          <div className="kpi__head">
            <span className="card__label">Gateway p95</span>
            <span className="kpi__icon" style={{ background: "#f2edff", color: "#6b4bd8" }}><Gauge size={17} /></span>
          </div>
          <div className="kpi__value">{ms(metrics?.p95_latency_ms)}</div>
          <div className="kpi__foot">p50 {ms(metrics?.p50_latency_ms)} · TTFT p95 {ms(metrics?.p95_ttft_ms)}</div>
        </div>
      </div>

      <div className="dash-grid">
        <div className="card">
          <div className="card__head">
            <div>
              <span className="card__label">Request traffic</span>
              <div className="card__hint">Last 7 hours from loaded traces</div>
            </div>
            <span className="badge">{traces.length} samples</span>
          </div>
          {loading && !metrics ? (
            <Skeleton lines={4} />
          ) : (
            <LineChart data={hourly} height={196} format={(v) => String(Math.round(v))} color="#2a9fe6" />
          )}
        </div>

        <div className="card">
          <div className="card__head">
            <div>
              <span className="card__label">Platform status</span>
              <div className="card__hint">{team ? `${team.name} · ${team.default_policy} policy` : "Select a team to scope"}</div>
            </div>
            <Status tone={meta?.provider_mode === "live" ? "ok" : "warn"}>
              {meta?.provider_mode === "live" ? "Live" : "Simulator"}
            </Status>
          </div>
          <dl className="kv">
            <dt>Providers</dt>
            <dd>{(meta?.providers || []).join(" · ") || "None configured"}</dd>
            <dt>Models</dt>
            <dd>{(meta?.models || []).length}</dd>
            <dt>Circuit breakers</dt>
            <dd>{breakers.length === 0 ? "All closed" : `${breakers.length} tracked`}</dd>
            <dt>Routing policy</dt>
            <dd>{team?.default_policy ?? "—"} · rev {team?.active_policy_rev ?? 1}</dd>
            <dt>Fallback rate</dt>
            <dd>{pct(metrics?.fallback_rate ?? 0)}</dd>
            <dt>Active keys</dt>
            <dd>{team?.active_keys ?? 0}</dd>
          </dl>
          {breakers.length > 0 && (
            <div className="panel-list" style={{ marginTop: 12 }}>
              {breakers.slice(0, 4).map(([name, b]) => (
                <div key={name} className="row" style={{ justifyContent: "space-between" }}>
                  <span className="mono">{name}</span>
                  <Status tone={b.state === "closed" ? "ok" : b.state === "open" ? "err" : "warn"}>{b.state}</Status>
                </div>
              ))}
            </div>
          )}
          {team && (
            <div className="budget-row" style={{ marginTop: 12 }}>
              <div className="budget-row__top">
                <span>{team.name} budget</span>
                <span className="mono">{money(team.spent_inr || 0)} / {money(team.budget_inr)}</span>
              </div>
              <div className="progress"><span style={{ width: `${budgetPct * 100}%` }} /></div>
            </div>
          )}
        </div>
      </div>

      <div className="module-grid">
        <button className="module" onClick={() => navigate("analytics")}>
          <div className="module__top">
            <span className="module__title">Semantic cache</span>
            <AnimatedTomato action="cache" className="module__art" size={88} fallback={legacyArt("cache")} />
          </div>
          <div className="module__value">{hitRate != null ? pct(hitRate) : "—"}</div>
          <div className="module__foot">{count(metrics?.cache_hits ?? 0)} hits · {count(metrics?.cache_misses ?? 0)} misses</div>
        </button>

        <button className="module" onClick={() => navigate("traces")}>
          <div className="module__top">
            <span className="module__title">Guardrails</span>
            <AnimatedTomato action="guardrails" className="module__art" size={88} fallback={legacyArt("guardrails")} />
          </div>
          <div className="module__value">{redactions}</div>
          <div className="module__foot">PII spans redacted across loaded traces</div>
        </button>

        <button className="module" onClick={() => navigate("evals")}>
          <div className="module__top">
            <span className="module__title">Evaluations</span>
            <AnimatedTomato action="evals" className="module__art" size={88} fallback={legacyArt("evals")} />
          </div>
          <div className="module__value module__value--sm mono">
            {latestEval ? latestEval.id.slice(0, 14) : "No runs"}
          </div>
          <div className="module__foot">
            {latestEval
              ? `${latestEval.status} · ${latestEval.completed_cases}/${latestEval.total_cases} cases`
              : "Start a 2×2 evaluation"}
          </div>
        </button>

        <button className="module" onClick={() => navigate("prompts")}>
          <div className="module__top">
            <span className="module__title">Prompt registry</span>
            <AnimatedTomato action="prompts" className="module__art" size={88} fallback={legacyArt("prompts")} />
          </div>
          <div className="module__value">{prompts.length}</div>
          <div className="module__foot">
            {prompts.length ? `Active ${prompts[0].slug} v${prompts[0].active_version}` : "No prompts yet"}
          </div>
        </button>

        <button className="module" onClick={() => navigate("refund")}>
          <div className="module__top">
            <span className="module__title">Refund agent</span>
            <AnimatedTomato action="refund" className="module__art" size={88} fallback={legacyArt("refund")} />
          </div>
          <div className="module__value module__value--sm">Tool loop</div>
          <div className="module__foot">Server-authorized, idempotent refunds over the gateway</div>
        </button>

        <button className="module" onClick={() => navigate("routing")}>
          <div className="module__top">
            <span className="module__title">Routing</span>
            <AnimatedTomato action="routing" className="module__art" size={88} fallback={legacyArt("routing")} />
          </div>
          <div className="module__value module__value--sm">{team?.default_policy ?? "—"}</div>
          <div className="module__foot">Fallback rate {pct(metrics?.fallback_rate ?? 0)}</div>
        </button>

        <button className="module" onClick={() => navigate("teams")}>
          <div className="module__top">
            <span className="module__title">Teams &amp; keys</span>
            <AnimatedTomato action="teams" className="module__art" size={88} fallback={legacyArt("teams")} />
          </div>
          <div className="module__value">{teams.length}</div>
          <div className="module__foot">{teams.reduce((a, t) => a + t.active_keys, 0)} active keys</div>
        </button>

        <button className="module" onClick={() => navigate("playground")}>
          <div className="module__top">
            <span className="module__title">Gateway playground</span>
            <AnimatedTomato action="playground" className="module__art" size={88} fallback={legacyArt("playground")} />
          </div>
          <div className="module__value module__value--sm">OpenAI-compatible</div>
          <div className="module__foot">Streaming, tools and schema repair through the same controls</div>
        </button>
      </div>

      <div className="dash-grid">
        <div className="card">
          <div className="card__head">
            <div className="row" style={{ gap: 10 }}>
              <AnimatedTomato action="traces" size={68} fallback={legacyArt("traces")} />
              <span className="card__label">Recent activity</span>
            </div>
            <button className="btn btn--ghost btn--sm" onClick={() => navigate("traces")}>
              All traces <ArrowRight size={13} />
            </button>
          </div>
          {recent.length === 0 ? (
            <Empty title="No traffic yet" body="Send a request from the playground to populate the timeline." />
          ) : (
            <div className="panel-list">
              {recent.map((t) => (
                <button key={t.request_id} className="activity-row" onClick={() => openTrace(t.request_id)}>
                  <span className="mono">{t.request_id}</span>
                  <Status tone={t.status_code < 400 ? "ok" : "err"}>{t.status_code}</Status>
                  <small style={{ marginLeft: "auto", color: "var(--muted)", whiteSpace: "nowrap" }}>{relative(t.created_at)}</small>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card__head">
            <span className="card__label">Spend by team</span>
            <span className="badge">{spendRows.length} teams</span>
          </div>
          {spendRows.length === 0 ? (
            <Empty title="No settled spend" body="Spend appears here once requests settle against a team budget." />
          ) : (
            spendRows.slice(0, 8).map((row) => (
              <div key={row.team_id} className="budget-row">
                <div className="budget-row__top">
                  <span>{row.team_name || row.team_id}</span>
                  <span className="mono">{money(row.spend_inr)}</span>
                </div>
                <div className="bar-track">
                  <div className="bar-fill" style={{ width: `${Math.max(3, (row.spend_inr / maxSpend) * 100)}%` }} />
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </>
  );
}
