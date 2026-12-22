import React, { useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  FileCode2,
  FlaskConical,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  RefreshCw,
  ShieldCheck,
  ShoppingBag,
  X,
} from "lucide-react";

type Tab = "overview" | "teams" | "routing" | "prompts" | "evals" | "traces" | "refund";

interface Meta {
  provider_mode: "simulator" | "live";
  providers: string[];
  eval_hooks: boolean;
  usd_inr: number;
  shadow_enabled: boolean;
  models: { alias: string; provider: string; upstream_id: string }[];
}

export default function App() {
  const [token, setToken] = useState<string>(() => localStorage.getItem("tomato_admin_token") || "");
  const [password, setPassword] = useState("");
  const [loginErr, setLoginErr] = useState("");
  const [meta, setMeta] = useState<Meta | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [menuOpen, setMenuOpen] = useState(false);

  // Shared data
  const [metrics, setMetrics] = useState<any>(null);
  const [teams, setTeams] = useState<any[]>([]);
  const [prompts, setPrompts] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [evalRuns, setEvalRuns] = useState<any[]>([]);
  const [selectedEval, setSelectedEval] = useState<any>(null);
  const [traces, setTraces] = useState<any[]>([]);
  const [traceDetail, setTraceDetail] = useState<any>(null);
  const [traceSearch, setTraceSearch] = useState("");
  const [abData, setAbData] = useState<any>({ experiments: [], stats: [] });
  const [shadowData, setShadowData] = useState<any>({ comparisons: [], sample_count: 0, agreement_rate: null });

  // Team & key creation
  const [newTeamName, setNewTeamName] = useState("");
  const [newTeamBudget, setNewTeamBudget] = useState("100");
  const [revealedKey, setRevealedKey] = useState<string>("");
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [errMsg, setErrMsg] = useState<string>("");

  // Prompt creation
  const [newPromptVer, setNewPromptVer] = useState("");
  const [newPromptNote, setNewPromptNote] = useState("");

  // Routing update
  const [routeTeam, setRouteTeam] = useState("team_01");
  const [routePolicy, setRoutePolicy] = useState("cheapest");
  const [routePrimary, setRoutePrimary] = useState("openai");

  // Refund lab
  const [customerId, setCustomerId] = useState("demo-A");
  const [orders, setOrders] = useState<any[]>([]);
  const [agentSessionId, setAgentSessionId] = useState("");
  const [agentInput, setAgentInput] = useState(
    "My cancelled order TM-1042 was charged. Please refund it. My phone is +91 98765 43210."
  );
  const [agentChaos, setAgentChaos] = useState("");
  const [agentLog, setAgentLog] = useState<any[]>([]);
  const [pendingConfirm, setPendingConfirm] = useState<any>(null);
  const [receipt, setReceipt] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  const authHeaders = () => ({
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  });

  async function api(path: string, opts: RequestInit = {}) {
    const res = await fetch(path, { ...opts, headers: { ...authHeaders(), ...(opts.headers || {}) } });
    if (res.status === 401 && path.startsWith("/api/admin/")) {
      setToken("");
      localStorage.removeItem("tomato_admin_token");
      throw new Error("Session expired");
    }
    const data = await res.json();
    if (!res.ok) throw new Error(data?.error?.message || `HTTP ${res.status}`);
    return data;
  }

  useEffect(() => {
    fetch("/api/admin/meta")
      .then((r) => r.json())
      .then(setMeta)
      .catch(() => {});
  }, []);

  async function refreshAll() {
    if (!token) return;
    setErrMsg("");
    try {
      const [m, t, p, d, e, tr, ab, sh] = await Promise.all([
        api("/api/admin/metrics"),
        api("/api/admin/teams"),
        api("/api/admin/prompts"),
        api("/api/admin/datasets"),
        api("/api/admin/evals"),
        api(`/api/admin/traces${traceSearch ? `?request_id=${encodeURIComponent(traceSearch)}` : ""}`),
        api("/api/admin/ab"),
        api("/api/admin/shadow"),
      ]);
      setMetrics(m);
      setTeams(t.teams || []);
      setPrompts(p.prompts || []);
      setDatasets(d.datasets || []);
      setEvalRuns(e.runs || []);
      setTraces(tr.traces || []);
      setAbData(ab);
      setShadowData(sh);
      if ((e.runs || []).length > 0 && !selectedEval) {
        const detail = await api(`/api/admin/evals/${e.runs[0].id}`);
        setSelectedEval(detail);
      }
    } catch (err: any) {
      setErrMsg(err.message || "Failed to load data");
    }
  }

  async function loadOrders(cid: string) {
    try {
      const res = await fetch(`/api/agent/orders?customer_id=${encodeURIComponent(cid)}`);
      const d = await res.json();
      setOrders(d.orders || []);
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    if (token) {
      refreshAll();
      loadOrders(customerId);
    }
  }, [token]);

  useEffect(() => {
    if (token) loadOrders(customerId);
  }, [customerId]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoginErr("");
    try {
      const res = await fetch("/api/admin/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.error?.message || "Invalid password");
      setToken(data.token);
      localStorage.setItem("tomato_admin_token", data.token);
    } catch (err: any) {
      setLoginErr(err.message);
    }
  }

  async function createTeam() {
    if (!newTeamName.trim()) return;
    setErrMsg("");
    setStatusMsg("");
    try {
      await api("/api/admin/teams", {
        method: "POST",
        body: JSON.stringify({ name: newTeamName.trim(), budget_inr: Number(newTeamBudget) || 100 }),
      });
      setNewTeamName("");
      setStatusMsg("Team created.");
      refreshAll();
    } catch (err: any) {
      setErrMsg(err.message);
    }
  }

  async function issueKey(teamId: string) {
    setErrMsg("");
    try {
      const res = await api(`/api/admin/teams/${teamId}/keys`, {
        method: "POST",
        body: JSON.stringify({ name: "console-key" }),
      });
      setRevealedKey(res.api_key);
      setStatusMsg(`Issued new key for ${teamId} (shown once).`);
      refreshAll();
    } catch (err: any) {
      setErrMsg(err.message);
    }
  }

  async function saveRoutePolicy() {
    setErrMsg("");
    try {
      const order = routePrimary === "openai" ? ["openai", "anthropic"] : ["anthropic", "openai"];
      await api(`/api/admin/teams/${routeTeam}/routes/default`, {
        method: "PUT",
        body: JSON.stringify({ policy: routePolicy, provider_order: order }),
      });
      setStatusMsg(`Updated default route for ${routeTeam} to ${routePolicy} (preferred: ${routePrimary}).`);
      refreshAll();
    } catch (err: any) {
      setErrMsg(err.message);
    }
  }

  async function promotePrompt(promptId: string, version: number) {
    if (!window.confirm(`Promote version v${version} to active? This invalidates semantic cache for this team.`)) return;
    setErrMsg("");
    try {
      await api(`/api/admin/prompts/${promptId}/promote`, {
        method: "POST",
        body: JSON.stringify({ version }),
      });
      setStatusMsg(`Promoted prompt to v${version}.`);
      refreshAll();
    } catch (err: any) {
      setErrMsg(err.message);
    }
  }

  async function addPromptVersion(promptId: string) {
    if (!newPromptVer.trim()) return;
    try {
      await api(`/api/admin/prompts/${promptId}/versions`, {
        method: "POST",
        body: JSON.stringify({
          system_template: newPromptVer.trim(),
          variables_schema: { market: { type: "string", required: true, max_length: 16 } },
          change_note: newPromptNote || "Added from console",
        }),
      });
      setNewPromptVer("");
      setNewPromptNote("");
      setStatusMsg("Created new immutable prompt version.");
      refreshAll();
    } catch (err: any) {
      setErrMsg(err.message);
    }
  }

  async function startEvalRun() {
    setLoading(true);
    setErrMsg("");
    try {
      const ds = datasets[0]?.id || "ds_support_triage_v1";
      const res = await api("/api/admin/evals", {
        method: "POST",
        body: JSON.stringify({ dataset_id: ds, prompt_slug: "support-triage", version_a: 1, version_b: 2 }),
      });
      setStatusMsg(`Started 2×2 eval run ${res.run_id} (${res.total_calls} calls).`);
      setTimeout(async () => {
        const detail = await api(`/api/admin/evals/${res.run_id}`);
        setSelectedEval(detail);
        refreshAll();
        setLoading(false);
      }, 2500);
    } catch (err: any) {
      setErrMsg(err.message);
      setLoading(false);
    }
  }

  async function openTrace(reqId: string) {
    try {
      const d = await api(`/api/admin/traces/${reqId}`);
      setTraceDetail(d);
    } catch (err: any) {
      setErrMsg(err.message);
    }
  }

  async function runRefundMessage() {
    setLoading(true);
    setErrMsg("");
    setReceipt(null);
    try {
      let sid = agentSessionId;
      if (!sid) {
        const s = await fetch("/api/agent/sessions", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ customer_id: customerId }),
        }).then((r) => r.json());
        sid = s.session_id;
        setAgentSessionId(sid);
      }
      const res = await fetch(`/api/agent/sessions/${sid}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content: agentInput,
          chaos_fail_provider: agentChaos || undefined,
        }),
      }).then((r) => r.json());
      setAgentLog((prev) => [...prev, { role: "user", text: agentInput }, { role: "agent", ...res }]);
      if (res.pending_confirmation) setPendingConfirm(res.pending_confirmation);
      loadOrders(customerId);
      setTimeout(refreshAll, 500);
    } catch (err: any) {
      setErrMsg(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function confirmRefundAction() {
    if (!agentSessionId || !pendingConfirm) return;
    setLoading(true);
    try {
      const res = await fetch(`/api/agent/sessions/${agentSessionId}/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation_token: pendingConfirm.confirmation_token }),
      }).then((r) => r.json());
      setReceipt(res.receipt);
      loadOrders(customerId);
    } catch (err: any) {
      setErrMsg(err.message);
    } finally {
      setLoading(false);
    }
  }

  if (!token) {
    return (
      <div className="login-wrap">
        <form className="login-card" onSubmit={handleLogin}>
          <div className="brand" style={{ paddingLeft: 0 }}>
            <div className="brand-dot">T</div>
            <span>Tomato AI Platform</span>
          </div>
          <p className="page-sub" style={{ marginBottom: 16 }}>
            Internal LLM Gateway Control Plane. Sign in to manage 40 teams, policies, evals, traces, and the refund lab.
          </p>
          {loginErr && <div className="alert alert-err">{loginErr}</div>}
          <label className="stat-label">Admin password</label>
          <input
            className="input"
            type="password"
            placeholder="Default local: tomato-admin-local"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            style={{ margin: "6px 0 14px" }}
            required
          />
          <button className="btn btn-primary" style={{ width: "100%" }} type="submit">
            Sign in to Console
          </button>
          <p className="stat-hint" style={{ marginTop: 12 }}>
            Mode: {meta?.provider_mode === "live" ? "Live Providers" : "Simulated Upstreams"}
          </p>
        </form>
      </div>
    );
  }

  const navItems: { id: Tab; label: string; icon: React.ReactNode }[] = [
    { id: "overview", label: "Overview", icon: <LayoutDashboard size={16} /> },
    { id: "teams", label: "Teams & Keys", icon: <KeyRound size={16} /> },
    { id: "routing", label: "Routing & Safety", icon: <ShieldCheck size={16} /> },
    { id: "prompts", label: "Prompts", icon: <FileCode2 size={16} /> },
    { id: "evals", label: "Evaluations", icon: <FlaskConical size={16} /> },
    { id: "traces", label: "Traces", icon: <Activity size={16} /> },
    { id: "refund", label: "Refund Lab", icon: <ShoppingBag size={16} /> },
  ];

  const maxSpend = Math.max(0.01, ...(metrics?.spend_by_team || []).map((x: any) => Number(x.spend_inr || 0)));

  return (
    <div className="app-shell">
      <aside className={`sidebar ${menuOpen ? "open" : ""}`} aria-label="Primary navigation">
        <div className="brand">
          <div className="brand-dot">T</div>
          <span>Tomato AI</span>
        </div>
        <nav style={{ display: "flex", flexDirection: "column", gap: 4, flex: 1 }}>
          {navItems.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${tab === item.id ? "active" : ""}`}
              onClick={() => {
                setTab(item.id);
                setMenuOpen(false);
              }}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
        <button
          className="nav-item"
          onClick={() => {
            setToken("");
            localStorage.removeItem("tomato_admin_token");
          }}
        >
          <LogOut size={16} />
          <span>Sign out</span>
        </button>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="topbar-left">
            <button
              className="mobile-menu-btn"
              aria-label="Toggle navigation"
              onClick={() => setMenuOpen((o) => !o)}
            >
              {menuOpen ? <X size={18} /> : <Menu size={18} />}
            </button>
            <span className={`badge ${meta?.provider_mode === "live" ? "badge-live" : "badge-sim"}`}>
              {meta?.provider_mode === "live" ? "Live Providers" : "Simulated Upstreams"}
            </span>
            {meta?.eval_hooks && <span className="badge badge-info">Eval Hooks ON</span>}
          </div>
          <div className="row-actions">
            <span className="stat-label">{teams.length} teams</span>
            <button className="btn btn-sm" onClick={refreshAll}>
              <RefreshCw size={14} /> Refresh
            </button>
          </div>
        </header>

        <main className="content">
          {errMsg && <div className="alert alert-err">{errMsg}</div>}
          {statusMsg && <div className="alert alert-ok">{statusMsg}</div>}

          {tab === "overview" && (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">Gateway Overview</h1>
                  <p className="page-sub">Live metrics from the settled ledger and async trace store.</p>
                </div>
              </div>
              <div className="grid-4">
                <div className="card" style={{ marginBottom: 0 }}>
                  <div className="stat-label">Total Requests</div>
                  <div className="stat-val">{metrics?.total_requests ?? 0}</div>
                  <div className="stat-hint">Fallback rate: {((metrics?.fallback_rate || 0) * 100).toFixed(1)}%</div>
                </div>
                <div className="card" style={{ marginBottom: 0 }}>
                  <div className="stat-label">Latency p50 / p95</div>
                  <div className="stat-val">
                    {metrics?.p50_latency_ms ?? "—"} / {metrics?.p95_latency_ms ?? "—"}
                  </div>
                  <div className="stat-hint">milliseconds (successes only)</div>
                </div>
                <div className="card" style={{ marginBottom: 0 }}>
                  <div className="stat-label">Settled Spend (INR)</div>
                  <div className="stat-val">₹{Number(metrics?.total_spend_inr || 0).toFixed(4)}</div>
                  <div className="stat-hint">Active holds: ₹{Number(metrics?.total_held_inr || 0).toFixed(4)}</div>
                </div>
                <div className="card" style={{ marginBottom: 0 }}>
                  <div className="stat-label">Semantic Cache Hit Rate</div>
                  <div className="stat-val">
                    {metrics?.cache_hit_rate != null ? `${(metrics.cache_hit_rate * 100).toFixed(1)}%` : "—"}
                  </div>
                  <div className="stat-hint">
                    {metrics?.cache_hits ?? 0} hits / {metrics?.cache_misses ?? 0} misses
                  </div>
                </div>
              </div>

              <div className="grid-2">
                <div className="card">
                  <div className="row-actions" style={{ justifyContent: "space-between", marginBottom: 12 }}>
                    <h2 style={{ margin: 0, fontSize: 15 }}>Spend by Team</h2>
                    <BarChart3 size={16} color="#5b6570" />
                  </div>
                  {(metrics?.spend_by_team || []).length === 0 ? (
                    <p className="page-sub">No settled ledger charges yet. Send a chat request or run the Refund Lab.</p>
                  ) : (
                    (metrics?.spend_by_team || []).map((row: any) => (
                      <div key={row.team_id} className="bar-row">
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{row.team_name || row.team_id}</span>
                        <div className="bar-track">
                          <div className="bar-fill" style={{ width: `${Math.max(4, (row.spend_inr / maxSpend) * 100)}%` }} />
                        </div>
                        <span className="mono" style={{ textAlign: "right" }}>₹{Number(row.spend_inr).toFixed(4)}</span>
                      </div>
                    ))
                  )}
                </div>

                <div className="card">
                  <h2 style={{ margin: "0 0 12px", fontSize: 15 }}>Pipeline & Circuit Breakers</h2>
                  <p className="stat-hint">
                    Trace backlog: <strong>{metrics?.telemetry?.backlog ?? 0}</strong> · Persisted:{" "}
                    <strong>{metrics?.telemetry?.persisted ?? 0}</strong> · Dropped:{" "}
                    <strong>{metrics?.telemetry?.dropped ?? 0}</strong>
                  </p>
                  <p className="stat-hint">
                    Error rate: <strong>{((metrics?.error_rate || 0) * 100).toFixed(1)}%</strong> · RPM denials:{" "}
                    <strong>{metrics?.rpm_denials ?? 0}</strong>
                  </p>
                  <div style={{ marginTop: 12 }}>
                    {Object.entries(metrics?.breakers || {}).length === 0 ? (
                      <span className="badge badge-live">All breakers closed (healthy)</span>
                    ) : (
                      Object.entries(metrics.breakers).map(([k, v]: [string, any]) => (
                        <div key={k} className="row-actions" style={{ marginBottom: 6 }}>
                          <span className="mono">{k}</span>
                          <span className={`badge ${v.state === "closed" ? "badge-live" : "badge-err"}`}>{v.state}</span>
                          <span className="stat-hint">{v.recent_failures} failures</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </>
          )}

          {tab === "teams" && (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">Teams & API Keys</h1>
                  <p className="page-sub">Manage 40 seeded product teams, ₹ budgets, RPM limits, and scoped keys.</p>
                </div>
              </div>
              {revealedKey && (
                <div className="key-reveal">
                  <strong>New API Key (copy now — shown once):</strong> {revealedKey}
                </div>
              )}
              <div className="card">
                <div className="row-actions">
                  <input className="input" style={{ maxWidth: 260 }} placeholder="New team name" value={newTeamName} onChange={(e) => setNewTeamName(e.target.value)} />
                  <input className="input" style={{ maxWidth: 140 }} type="number" placeholder="Budget INR" value={newTeamBudget} onChange={(e) => setNewTeamBudget(e.target.value)} />
                  <button className="btn btn-primary" onClick={createTeam}>Create Team</button>
                </div>
              </div>
              <div className="card table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Team</th>
                      <th>Policy</th>
                      <th>RPM</th>
                      <th>Spent / Budget (INR)</th>
                      <th>Keys</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {teams.map((t) => (
                      <tr key={t.id}>
                        <td><strong>{t.name}</strong><div className="mono" style={{ color: "#5b6570" }}>{t.id}</div></td>
                        <td><span className="badge badge-muted">{t.default_policy}</span></td>
                        <td>{t.rpm_limit}</td>
                        <td>₹{Number(t.spent_inr || 0).toFixed(4)} / ₹{Number(t.budget_inr).toFixed(2)}</td>
                        <td>{t.active_keys}</td>
                        <td>
                          <button className="btn btn-sm" onClick={() => issueKey(t.id)}>Issue Key</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {tab === "routing" && (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">Routing, Safety & Extensions</h1>
                  <p className="page-sub">Configure policy rankings, sticky A/B experiments, and G3 shadow traffic comparisons.</p>
                </div>
              </div>
              <div className="card">
                <h2 style={{ margin: "0 0 12px", fontSize: 15 }}>Update Team Route Policy</h2>
                <div className="row-actions">
                  <select className="select" style={{ maxWidth: 200 }} value={routeTeam} onChange={(e) => setRouteTeam(e.target.value)}>
                    {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                  </select>
                  <select className="select" style={{ maxWidth: 180 }} value={routePolicy} onChange={(e) => setRoutePolicy(e.target.value)}>
                    <option value="cheapest">Cheapest</option>
                    <option value="fastest">Fastest</option>
                    <option value="best_quality">Best Quality</option>
                  </select>
                  <select className="select" style={{ maxWidth: 180 }} value={routePrimary} onChange={(e) => setRoutePrimary(e.target.value)}>
                    <option value="openai">Prefer OpenAI</option>
                    <option value="anthropic">Prefer Anthropic</option>
                  </select>
                  <button className="btn btn-primary" onClick={saveRoutePolicy}>Save Policy Revision</button>
                </div>
              </div>
              <div className="grid-2">
                <div className="card">
                  <h2 style={{ margin: "0 0 10px", fontSize: 15 }}>A/B Experiments (Bonus B2)</h2>
                  {(abData.experiments || []).map((exp: any) => (
                    <div key={exp.id} className="row-actions" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                      <div>
                        <strong>{exp.name}</strong>
                        <div className="stat-hint">{exp.variant_a_provider} vs {exp.variant_b_provider} ({exp.split_ratio * 100}%)</div>
                      </div>
                      <span className={`badge ${exp.active ? "badge-live" : "badge-muted"}`}>{exp.active ? "Active" : "Stopped"}</span>
                    </div>
                  ))}
                </div>
                <div className="card">
                  <h2 style={{ margin: "0 0 10px", fontSize: 15 }}>Shadow Traffic (G3)</h2>
                  <p className="stat-hint">
                    Samples: <strong>{shadowData.sample_count}</strong> · Exact agreement:{" "}
                    <strong>{shadowData.agreement_rate != null ? `${(shadowData.agreement_rate * 100).toFixed(1)}%` : "—"}</strong>
                  </p>
                </div>
              </div>
            </>
          )}

          {tab === "prompts" && (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">Prompt Registry</h1>
                  <p className="page-sub">Immutable versions, checksums, cache-invalidating promotion, and rollback.</p>
                </div>
              </div>
              {prompts.map((p) => (
                <div key={p.id} className="card">
                  <div className="row-actions" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                    <div>
                      <strong style={{ fontSize: 15 }}>{p.slug}</strong>
                      <span className="badge badge-info" style={{ marginLeft: 8 }}>Active: v{p.active_version}</span>
                      <div className="stat-hint">{p.description}</div>
                    </div>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead><tr><th>Ver</th><th>System Template</th><th>Checksum</th><th>Action</th></tr></thead>
                      <tbody>
                        {(p.versions || []).map((v: any) => (
                          <tr key={v.id}>
                            <td><strong>v{v.version}</strong></td>
                            <td style={{ whiteSpace: "normal", maxWidth: 520 }}>{v.system_template}</td>
                            <td className="mono">{String(v.checksum).slice(0, 10)}</td>
                            <td>
                              {p.active_version === v.version ? (
                                <span className="badge badge-live">Active</span>
                              ) : (
                                <button className="btn btn-sm" onClick={() => promotePrompt(p.id, v.version)}>Promote / Rollback</button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div style={{ marginTop: 12 }}>
                    <textarea className="textarea" placeholder="New immutable system template (use {{market}} variable)" value={newPromptVer} onChange={(e) => setNewPromptVer(e.target.value)} />
                    <div className="row-actions" style={{ marginTop: 8 }}>
                      <input className="input" style={{ maxWidth: 260 }} placeholder="Change note" value={newPromptNote} onChange={(e) => setNewPromptNote(e.target.value)} />
                      <button className="btn btn-primary btn-sm" onClick={() => addPromptVersion(p.id)}>Add Version</button>
                    </div>
                  </div>
                </div>
              ))}
            </>
          )}

          {tab === "evals" && (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">2 × 2 Evaluations</h1>
                  <p className="page-sub">Compare support-triage v1 vs v2 across both configured models with strict pinning.</p>
                </div>
                <button className="btn btn-primary" disabled={loading} onClick={startEvalRun}>
                  {loading ? "Running 4×N…" : "Start 2×2 Evaluation"}
                </button>
              </div>
              {selectedEval && (
                <div className="card">
                  <h2 style={{ margin: "0 0 10px", fontSize: 15 }}>
                    Run <span className="mono">{selectedEval.run.id}</span> ·{" "}
                    <span className="badge badge-info">{selectedEval.run.status}</span>
                  </h2>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Prompt</th><th>Model</th><th>Correct / N</th><th>Accuracy</th><th>Failures</th><th>p50 / p95 ms</th><th>Total ₹</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(selectedEval.cells || []).map((c: any) => (
                          <tr key={`${c.prompt_version}-${c.model_alias}`}>
                            <td>v{c.prompt_version}</td>
                            <td className="mono">{c.model_alias}</td>
                            <td>{c.correct} / {c.total}</td>
                            <td><strong>{c.accuracy != null ? `${(c.accuracy * 100).toFixed(1)}%` : "—"}</strong></td>
                            <td>{c.failures}</td>
                            <td>{c.p50_ms ?? "—"} / {c.p95_ms ?? "—"}</td>
                            <td>₹{Number(c.total_cost_inr).toFixed(4)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {(selectedEval.diffs || []).length > 0 && (
                    <div style={{ marginTop: 14 }}>
                      <h3 style={{ fontSize: 13, margin: "0 0 8px" }}>Case Diffs (v2 vs v1)</h3>
                      {selectedEval.diffs.map((d: any, i: number) => (
                        <div key={i} className="row-actions" style={{ marginBottom: 4 }}>
                          <span className="mono">{d.case_key}</span>
                          <span className="mono">{d.model_alias}</span>
                          <span className={`badge ${d.direction === "improved" ? "badge-live" : "badge-err"}`}>{d.direction}</span>
                          <span className="stat-hint">gold={d.gold_label} ({d.v_a_pred} → {d.v_b_pred})</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
              <div className="card table-wrap">
                <table>
                  <thead><tr><th>Run ID</th><th>Dataset</th><th>Status</th><th>Progress</th><th>Inspect</th></tr></thead>
                  <tbody>
                    {evalRuns.map((r) => (
                      <tr key={r.id}>
                        <td className="mono">{r.id}</td>
                        <td>{r.dataset_id}</td>
                        <td><span className="badge badge-muted">{r.status}</span></td>
                        <td>{r.completed_cases} / {r.total_cases}</td>
                        <td><button className="btn btn-sm" onClick={async () => setSelectedEval(await api(`/api/admin/evals/${r.id}`))}>View</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {tab === "traces" && (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">Request Traces</h1>
                  <p className="page-sub">Sanitized metadata only — zero raw chat prompts, phone numbers, or keys stored.</p>
                </div>
                <div className="row-actions">
                  <input className="input" style={{ width: 220 }} placeholder="Search request ID" value={traceSearch} onChange={(e) => setTraceSearch(e.target.value)} />
                  <button className="btn" onClick={refreshAll}>Search</button>
                </div>
              </div>
              {traceDetail && (
                <div className="card">
                  <div className="row-actions" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                    <strong className="mono">{traceDetail.request_id}</strong>
                    <button className="btn btn-sm" onClick={() => setTraceDetail(null)}>Close</button>
                  </div>
                  <p className="stat-hint">
                    Provider: <strong>{traceDetail.selected_provider || "—"}</strong> · Fallback:{" "}
                    <strong>{traceDetail.fallback_used ? "yes" : "no"}</strong> · Cache:{" "}
                    <strong>{traceDetail.cache_status}</strong> · Redactions:{" "}
                    <span className="mono">{JSON.stringify(traceDetail.redactions)}</span>
                  </p>
                  <div className="table-wrap">
                    <table>
                      <thead><tr><th>#</th><th>Provider</th><th>Model</th><th>Injected</th><th>Status</th><th>Error</th><th>Tokens</th><th>Cost ₹</th></tr></thead>
                      <tbody>
                        {(traceDetail.attempts || []).map((a: any) => (
                          <tr key={a.attempt_id}>
                            <td>{a.attempt_index}</td>
                            <td>{a.provider}</td>
                            <td className="mono">{a.model_alias}</td>
                            <td>{a.injected ? "YES" : "no"}</td>
                            <td>{a.status}</td>
                            <td className="mono">{a.error_code || "—"}</td>
                            <td>{a.prompt_tokens + a.completion_tokens}</td>
                            <td>₹{Number(a.cost_inr).toFixed(4)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
              <div className="card table-wrap">
                <table>
                  <thead><tr><th>Request ID</th><th>Provider</th><th>Status</th><th>Cache</th><th>Fallback</th><th>Latency</th><th>Cost ₹</th><th></th></tr></thead>
                  <tbody>
                    {traces.map((tr) => (
                      <tr key={tr.request_id}>
                        <td className="mono">{tr.request_id}</td>
                        <td>{tr.selected_provider || "—"}</td>
                        <td><span className={`badge ${tr.status_code < 400 ? "badge-live" : "badge-err"}`}>{tr.status_code}</span></td>
                        <td><span className="badge badge-muted">{tr.cache_status}</span></td>
                        <td>{tr.fallback_used ? <span className="badge badge-sim">fallback</span> : "—"}</td>
                        <td>{Number(tr.total_latency_ms).toFixed(1)} ms</td>
                        <td>₹{Number(tr.cost_inr).toFixed(4)}</td>
                        <td><button className="btn btn-sm" onClick={() => openTrace(tr.request_id)}>Inspect</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {tab === "refund" && (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">Refund Lab (Signature Demo · M8)</h1>
                  <p className="page-sub">Tool loop runs through the gateway with server-side authorization and idempotent refund writes.</p>
                </div>
                <select className="select" style={{ width: 150 }} value={customerId} onChange={(e) => { setCustomerId(e.target.value); setAgentSessionId(""); setPendingConfirm(null); }}>
                  <option value="demo-A">Customer: demo-A</option>
                  <option value="demo-B">Customer: demo-B</option>
                </select>
              </div>
              <div className="grid-2">
                <div className="card">
                  <h2 style={{ margin: "0 0 10px", fontSize: 15 }}>Mock Orders ({customerId})</h2>
                  <div className="table-wrap">
                    <table>
                      <thead><tr><th>Order</th><th>Amount</th><th>State</th><th>Refund</th></tr></thead>
                      <tbody>
                        {orders.map((o) => (
                          <tr key={o.order_id}>
                            <td className="mono">{o.order_id}</td>
                            <td>₹{o.amount_inr}</td>
                            <td>{o.payment_status} / {o.delivery_status}</td>
                            <td>{o.refund ? <span className="badge badge-live">{o.refund.receipt_code}</span> : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
                <div className="card">
                  <h2 style={{ margin: "0 0 10px", fontSize: 15 }}>Send Message Through Gateway</h2>
                  <textarea className="textarea" value={agentInput} onChange={(e) => setAgentInput(e.target.value)} />
                  <div className="row-actions" style={{ marginTop: 8 }}>
                    <select className="select" style={{ maxWidth: 210 }} value={agentChaos} onChange={(e) => setAgentChaos(e.target.value)}>
                      <option value="">No chaos injection</option>
                      <option value="openai">Fail provider: openai</option>
                      <option value="anthropic">Fail provider: anthropic</option>
                    </select>
                    <button className="btn btn-primary" disabled={loading} onClick={runRefundMessage}>
                      {loading ? "Running…" : "Send to Agent"}
                    </button>
                  </div>
                  {pendingConfirm && (
                    <div className="alert alert-ok" style={{ marginTop: 12 }}>
                      Eligible: <strong>{pendingConfirm.order_id}</strong> for <strong>₹{pendingConfirm.amount_inr}</strong>.{" "}
                      <button className="btn btn-primary btn-sm" style={{ marginLeft: 8 }} onClick={confirmRefundAction}>
                        Confirm Refund
                      </button>
                    </div>
                  )}
                  {receipt && (
                    <div className="key-reveal" style={{ marginTop: 10 }}>
                      Receipt: <strong>{receipt.receipt_code}</strong> · Status: {receipt.status} · Replay:{" "}
                      {receipt.idempotent_replay ? "YES (idempotent)" : "no"}
                    </div>
                  )}
                </div>
              </div>
              {agentLog.length > 0 && (
                <div className="card">
                  <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Session Timeline</h3>
                  {agentLog.map((entry, idx) => (
                    <div key={idx} style={{ padding: "8px 0", borderBottom: "1px solid var(--border)" }}>
                      <strong>{entry.role === "user" ? "Customer" : "Agent"}:</strong>{" "}
                      <span>{entry.text || entry.reply}</span>
                      {entry.traces && (
                        <div className="row-actions" style={{ marginTop: 4 }}>
                          {entry.traces.map((t: any) => (
                            <span key={t.request_id} className="badge badge-muted">
                              Turn {t.turn}: {t.provider}{t.fallback ? " (fallback)" : ""} · {t.request_id.slice(0, 12)}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}
