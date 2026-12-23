import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  FileCode2,
  FlaskConical,
  Home,
  KeyRound,
  LogOut,
  Route,
  Search,
  Settings2,
  ShieldCheck,
  Terminal,
  Users,
} from "lucide-react";
import { api, onAuthFailure, setToken } from "./lib/api";
import type { ApiKey, EvalRun, Meta, Metrics, Prompt, Team, TraceDetail, TraceRow } from "./lib/types";
import { CommandPalette, type PaletteItem } from "./components/palette";
import { Drawer, Status } from "./components/ui";
import { legacyArt } from "./mascots";
import { LoginTomato } from "./components/TomatoScenes";
import { TomatoMotionToggle as MotionToggle } from "./components/AnimatedTomato";
import Overview from "./pages/Overview";
import Playground from "./pages/Playground";
import Analytics from "./pages/Analytics";
import Teams from "./pages/Teams";
import Routing from "./pages/Routing";
import Prompts from "./pages/Prompts";
import Evals from "./pages/Evals";
import Traces from "./pages/Traces";
import Refund from "./pages/Refund";
import { TraceDetailView } from "./pages/Traces";

export type PageId =
  | "overview"
  | "playground"
  | "analytics"
  | "teams"
  | "routing"
  | "prompts"
  | "evals"
  | "traces"
  | "refund";

export interface Toast {
  id: number;
  text: string;
  tone: "ok" | "err";
}

export interface DataBundle {
  meta: Meta | null;
  metrics: Metrics | null;
  teams: Team[];
  prompts: Prompt[];
  datasets: { id: string; name: string; case_count: number }[];
  evalRuns: EvalRun[];
  traces: TraceRow[];
  ab: { experiments: any[]; stats: any[] };
  shadow: { comparisons: any[]; sample_count: number; agreement_rate: number | null };
  keysByTeam: Record<string, ApiKey[]>;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  toast: (text: string, tone?: "ok" | "err") => void;
  openTrace: (id: string) => void;
  navigate: (page: PageId) => void;
}

const PAGES: { id: PageId; label: string; icon: React.ReactNode }[] = [
  { id: "overview", label: "Home", icon: <Home size={19} /> },
  { id: "playground", label: "Gateway Playground", icon: <Terminal size={19} /> },
  { id: "analytics", label: "Analytics", icon: <BarChart3 size={19} /> },
  { id: "teams", label: "Teams & API Keys", icon: <Users size={19} /> },
  { id: "routing", label: "Routing & Providers", icon: <Route size={19} /> },
  { id: "prompts", label: "Prompt Registry", icon: <FileCode2 size={19} /> },
  { id: "evals", label: "Evaluations", icon: <FlaskConical size={19} /> },
  { id: "traces", label: "Traces", icon: <Activity size={19} /> },
  { id: "refund", label: "Refund Agent", icon: <Bot size={19} /> },
];

const PAGE_KEY = "tomato_page";
const TEAM_KEY = "tomato_team";

export default function App() {
  const [token, setTokenState] = useState(() => localStorage.getItem("tomato_admin_token") || "");
  const [password, setPassword] = useState("");
  const [passwordFocused, setPasswordFocused] = useState(false);
  const [loginErr, setLoginErr] = useState("");
  const [page, setPage] = useState<PageId>(() => {
    const stored = localStorage.getItem(PAGE_KEY) as PageId | null;
    return stored && PAGES.some((p) => p.id === stored) ? stored : "overview";
  });
  const [meta, setMeta] = useState<Meta | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [teams, setTeams] = useState<Team[]>([]);
  const [prompts, setPrompts] = useState<Prompt[]>([]);
  const [datasets, setDatasets] = useState<{ id: string; name: string; case_count: number }[]>([]);
  const [evalRuns, setEvalRuns] = useState<EvalRun[]>([]);
  const [traces, setTraces] = useState<TraceRow[]>([]);
  const [ab, setAb] = useState<{ experiments: any[]; stats: any[] }>({ experiments: [], stats: [] });
  const [shadow, setShadow] = useState<{ comparisons: any[]; sample_count: number; agreement_rate: number | null }>({ comparisons: [], sample_count: 0, agreement_rate: null });
  const [keysByTeam, setKeysByTeam] = useState<Record<string, ApiKey[]>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [traceDetail, setTraceDetail] = useState<TraceDetail | null>(null);
  const [selectedTeam, setSelectedTeam] = useState<string>(() => localStorage.getItem(TEAM_KEY) || "");
  const [profileOpen, setProfileOpen] = useState(false);
  const [stuck, setStuck] = useState(false);
  const [playgroundKey, setPlaygroundKeyState] = useState<string>(() => sessionStorage.getItem("tomato_playground_key") || "");
  const setPlaygroundKey = useCallback((value: string) => {
    setPlaygroundKeyState(value);
    if (value) sessionStorage.setItem("tomato_playground_key", value);
    else sessionStorage.removeItem("tomato_playground_key");
    localStorage.removeItem(TEAM_KEY + ":key");
  }, []);

  const toast = useCallback((text: string, tone: "ok" | "err" = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev.slice(-2), { id, text, tone }]);
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 3600);
  }, []);

  const navigate = useCallback((next: PageId) => {
    setPage(next);
    localStorage.setItem(PAGE_KEY, next);
    window.scrollTo({ top: 0 });
  }, []);

  useEffect(() => {
    onAuthFailure(() => {
      setTokenState("");
      setLoginErr("Session expired. Sign in again.");
    });
  }, []);

  const refresh = useCallback(async () => {
    if (!localStorage.getItem("tomato_admin_token")) return;
    setLoading(true);
    setError(null);
    try {
      const [m, t, p, d, e, tr, abr, sh] = await Promise.all([
        api.get<Metrics>("/api/admin/metrics"),
        api.get<{ teams: Team[] }>("/api/admin/teams"),
        api.get<{ prompts: Prompt[] }>("/api/admin/prompts"),
        api.get<{ datasets: { id: string; name: string; case_count: number }[] }>("/api/admin/datasets"),
        api.get<{ runs: EvalRun[] }>("/api/admin/evals"),
        api.get<{ traces: TraceRow[] }>("/api/admin/traces?limit=200"),
        api.get<{ experiments: any[]; stats: any[] }>("/api/admin/ab"),
        api.get<{ comparisons: any[]; sample_count: number; agreement_rate: number | null }>("/api/admin/shadow"),
      ]);
      setMetrics(m);
      setTeams(t.teams || []);
      setPrompts(p.prompts || []);
      setDatasets(d.datasets || []);
      setEvalRuns(e.runs || []);
      setTraces(tr.traces || []);
      setAb(abr);
      setShadow(sh);
      setSelectedTeam((prev) => {
        if (prev && (t.teams || []).some((x) => x.id === prev)) return prev;
        const first = (t.teams || [])[0]?.id || "";
        if (first) localStorage.setItem(TEAM_KEY, first);
        return first;
      });
    } catch (err: any) {
      setError(err?.message || "Could not load platform data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetch("/api/admin/meta").then((r) => r.json()).then(setMeta).catch(() => {});
  }, []);

  useEffect(() => {
    if (token) refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  useEffect(() => {
    if (!token) return;
    const interval = setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, 20000);
    return () => clearInterval(interval);
  }, [token, refresh]);

  useEffect(() => {
    const onScroll = () => setStuck(window.scrollY > 4);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (!token) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [token]);

  const loadKeys = useCallback(async (teamId: string) => {
    try {
      const res = await api.get<{ keys: ApiKey[] }>(`/api/admin/teams/${teamId}/keys`);
      setKeysByTeam((prev) => ({ ...prev, [teamId]: res.keys }));
    } catch {
      /* non-fatal */
    }
  }, []);

  const openTrace = useCallback(async (id: string) => {
    try {
      const detail = await api.get<TraceDetail>(`/api/admin/traces/${id}`);
      setTraceDetail(detail);
    } catch (err: any) {
      toast(err?.message || "Trace not found", "err");
    }
  }, [toast]);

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
      setTokenState(data.token);
    } catch (err: any) {
      setLoginErr(err.message);
    }
  }

  const paletteItems: PaletteItem[] = useMemo(() => {
    const items: PaletteItem[] = PAGES.map((p) => ({
      id: `page-${p.id}`,
      label: p.label,
      group: "Pages",
      run: () => navigate(p.id),
    }));
    teams.slice(0, 40).forEach((t) => {
      items.push({
        id: `team-${t.id}`,
        label: t.name,
        group: "Teams",
        hint: t.id,
        run: () => navigate("teams"),
      });
    });
    prompts.forEach((p) => {
      items.push({ id: `prompt-${p.id}`, label: p.slug, group: "Prompts", hint: `v${p.active_version}`, run: () => navigate("prompts") });
    });
    (meta?.models || []).forEach((m) => {
      items.push({ id: `model-${m.alias}`, label: m.alias, group: "Models", hint: m.provider, run: () => navigate("playground") });
    });
    evalRuns.slice(0, 10).forEach((r) => {
      items.push({ id: `eval-${r.id}`, label: r.id, group: "Evaluations", hint: r.status, run: () => navigate("evals") });
    });
    traces.slice(0, 20).forEach((tr) => {
      items.push({ id: `trace-${tr.request_id}`, label: tr.request_id, group: "Traces", hint: tr.selected_provider || tr.status_code.toString(), run: () => openTrace(tr.request_id) });
    });
    return items;
  }, [teams, prompts, meta, evalRuns, traces, navigate, openTrace]);

  const failedRecent = useMemo(() => traces.filter((t) => t.status_code >= 400).length, [traces]);

  const data: DataBundle = {
    meta,
    metrics,
    teams,
    prompts,
    datasets,
    evalRuns,
    traces,
    ab,
    shadow,
    keysByTeam,
    loading,
    error,
    refresh,
    toast,
    openTrace,
    navigate,
  };

  if (!token) {
    return (
      <div className="login">
        <section className="login__poster">
          <div className="login__copy">
            <div className="badge badge--dark">Tomato AI · Internal console</div>
            <h1 className="login__title">
              One gateway.
              <br />
              Every model.
            </h1>
            <p className="login__subtitle">
              Routing, budgets, caching, guardrails, evals and a refund agent — operated from one place.
            </p>
          </div>
          <div className="login__art" data-login-art>
            <LoginTomato passwordFocused={passwordFocused} fallback={legacyArt("login")} />
          </div>
          <div className="login__badges row">
            <span className="badge badge--dark">₹ budgets</span>
            <span className="badge badge--dark">PII safe</span>
            <span className="badge badge--dark">Async traces</span>
          </div>
        </section>
        <section className="login__form">
          <div className="login__panel">
            <div className="row" style={{ justifyContent: "flex-end" }}>
              <MotionToggle className="btn btn--sm motion-toggle" />
            </div>
            <form className="login__card" onSubmit={handleLogin}>
              <div className="row">
                <div className="rail__brand" aria-hidden style={{ marginBottom: 0 }}>T</div>
                <div>
                  <h2>Tomato AI</h2>
                  <p className="card__hint">Gateway control plane</p>
                </div>
              </div>
              {loginErr && <div className="alert alert--err" role="alert">{loginErr}</div>}
              <label className="card__label" htmlFor="admin-password">Admin password</label>
              <input
                id="admin-password"
                className="input"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                onFocus={() => setPasswordFocused(true)}
                onBlur={() => setPasswordFocused(false)}
                required
              />
              <button className="btn btn--primary" type="submit">Sign in to console</button>
              <p className="card__hint">
                Environment:{" "}
                {meta ? (meta.provider_mode === "live" ? "Live providers" : "Simulated upstreams") : "loading…"}
              </p>
            </form>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="shell">
      <nav className="rail" aria-label="Primary navigation">
        <button className="rail__brand" onClick={() => navigate("overview")} aria-label="Tomato AI home">T</button>
        <div className="rail__nav">
          {PAGES.map((p) => (
            <button
              key={p.id}
              className="rail__btn"
              onClick={() => navigate(p.id)}
              aria-current={page === p.id ? "page" : undefined}
              aria-label={p.label}
            >
              {p.icon}
              <span className="rail__tip">{p.label}</span>
              {p.id === "traces" && failedRecent > 0 && <span className="rail__dot" aria-label={`${failedRecent} failed requests`}>{failedRecent > 99 ? "99+" : failedRecent}</span>}
            </button>
          ))}
        </div>
        <div className="rail__spacer" />
        <button className="rail__btn" onClick={() => navigate("routing")} aria-label="Settings"><Settings2 size={19} /><span className="rail__tip">Settings</span></button>
        <button
          className="rail__btn"
          aria-label="Sign out"
          onClick={() => { setToken(""); setTokenState(""); }}
        >
          <LogOut size={19} />
          <span className="rail__tip">Sign out</span>
        </button>
      </nav>

      <div className="main">
        <header className={`topbar ${stuck ? "topbar--stuck" : ""}`}>
          <div className="search" onClick={() => setPaletteOpen(true)}>
            <Search size={17} color="#767676" aria-hidden />
            <input
              placeholder="Search teams, prompts, models, traces…"
              aria-label="Search platform"
              onFocus={() => setPaletteOpen(true)}
              readOnly
            />
            <span className="kbd">Ctrl K</span>
          </div>
          <div className="topbar__right">
            <MotionToggle className="btn btn--sm motion-toggle" />
            <Status tone={meta?.provider_mode === "live" ? "ok" : "warn"}>
              {meta?.provider_mode === "live" ? "Live" : "Simulator"}
            </Status>
            {meta?.eval_hooks && <span className="badge badge--info">Hooks on</span>}
            <button className="btn btn--ghost btn--sm" aria-label="Notifications" onClick={() => toast(failedRecent ? `${failedRecent} requests failed recently` : "No new notifications")}>
              <Bell size={17} />
            </button>
            <select
              className="select topbar__team"
              value={selectedTeam}
              aria-label="Current team"
              onChange={(e) => {
                setSelectedTeam(e.target.value);
                localStorage.setItem(TEAM_KEY, e.target.value);
              }}
            >
              {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              {teams.length === 0 && <option value="">No teams</option>}
            </select>
            <div style={{ position: "relative" }}>
              <button className="rail__brand" style={{ background: "#171717", boxShadow: "none", margin: 0, width: 38, height: 38, fontSize: 14 }} onClick={() => setProfileOpen((o) => !o)} aria-label="Profile menu">A</button>
              {profileOpen && (
                <div className="menu" onMouseLeave={() => setProfileOpen(false)}>
                  <button onClick={() => { setProfileOpen(false); navigate("routing"); }}><ShieldCheck size={15} /> Platform settings</button>
                  <button onClick={() => { setProfileOpen(false); navigate("teams"); }}><KeyRound size={15} /> Manage keys</button>
                  <button onClick={() => { setProfileOpen(false); setToken(""); setTokenState(""); }}><LogOut size={15} /> Sign out</button>
                </div>
              )}
            </div>
          </div>
        </header>

        <main className="content" id="main">
          {error && (
            <div className="alert alert--err" role="alert">
              {error}
              <button className="btn btn--sm" style={{ marginLeft: "auto" }} onClick={refresh}>Retry</button>
            </div>
          )}

          {page === "overview" && <Overview data={data} selectedTeam={selectedTeam} />}
          {page === "playground" && <Playground data={data} selectedTeam={selectedTeam} apiKey={playgroundKey} onApiKey={setPlaygroundKey} />}
          {page === "analytics" && <Analytics data={data} />}
          {page === "teams" && <Teams data={data} selectedTeam={selectedTeam} loadKeys={loadKeys} />}
          {page === "routing" && <Routing data={data} selectedTeam={selectedTeam} />}
          {page === "prompts" && <Prompts data={data} />}
          {page === "evals" && <Evals data={data} />}
          {page === "traces" && <Traces data={data} />}
          {page === "refund" && <Refund data={data} />}
        </main>
      </div>

      {paletteOpen && <CommandPalette items={paletteItems} onClose={() => setPaletteOpen(false)} />}

      {traceDetail && (
        <Drawer title="Trace detail" onClose={() => setTraceDetail(null)}>
          <TraceDetailView trace={traceDetail} />
        </Drawer>
      )}

      <div className="toast-host" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.tone === "err" ? "toast--err" : ""}`}>{t.text}</div>
        ))}
      </div>
    </div>
  );
}
