import { useEffect, useState } from "react";
import { FlaskConical, Play } from "lucide-react";
import type { DataBundle } from "../App";
import { AnimatedTomato } from "../components/AnimatedTomato";
import { legacyArt } from "../mascots";
import { api } from "../lib/api";
import { Empty, Status } from "../components/ui";
import { money, ms, pct, relative } from "../lib/format";
import type { EvalDetail } from "../lib/types";

export default function Evals({ data }: { data: DataBundle }) {
  const { datasets, evalRuns, teams, meta, toast, refresh } = data;
  const [detail, setDetail] = useState<EvalDetail | null>(null);
  const [starting, setStarting] = useState(false);
  const [form, setForm] = useState({
    dataset_id: "",
    team_id: "",
    prompt_slug: "support-triage",
    version_a: "1",
    version_b: "2",
    model_a: "",
    model_b: "",
  });

  const liveModels = (meta?.models || []).map((m) => m.alias);

  useEffect(() => {
    setForm((f) => ({
      ...f,
      dataset_id: f.dataset_id || datasets[0]?.id || "",
      team_id: f.team_id || teams[0]?.id || "",
      model_a: f.model_a || liveModels[0] || "",
      model_b: f.model_b || liveModels[1] || liveModels[0] || "",
    }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasets, teams, meta]);

  async function loadRun(id: string) {
    try {
      setDetail(await api.get<EvalDetail>(`/api/admin/evals/${id}`));
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  async function startRun() {
    setStarting(true);
    try {
      const created = await api.post<{ run_id: string; total_calls: number; estimated_cost_inr: number }>("/api/admin/evals", {
        dataset_id: form.dataset_id,
        team_id: form.team_id,
        prompt_slug: form.prompt_slug,
        version_a: Number(form.version_a),
        version_b: Number(form.version_b),
        model_a: form.model_a,
        model_b: form.model_b,
      });
      toast(`Queued ${created.total_calls} calls (est. ${money(created.estimated_cost_inr)})`);
      await refresh();
      // Poll until the run completes or leaves "running".
      for (let i = 0; i < 120; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        const d = await api.get<EvalDetail>(`/api/admin/evals/${created.run_id}`);
        setDetail(d);
        if (d.run.status === "completed" || d.run.status === "failed") break;
      }
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setStarting(false);
    }
  }

  const cells = detail?.cells || [];
  const matrix = new Map<string, typeof cells>();
  cells.forEach((c) => matrix.set(`${c.prompt_version}-${c.model_alias}`, [...(matrix.get(`${c.prompt_version}-${c.model_alias}`) || []), c]));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>2 × 2 evaluations</h1>
          <p className="page-sub">
            Two prompt versions × two configured models, every case run in every cell through the gateway with strict model pinning.
          </p>
        </div>
        <div className="row">
          <Status tone={meta?.provider_mode === "live" ? "ok" : "warn"}>
            {meta?.provider_mode === "live" ? "Live models" : "Simulator models"}
          </Status>
          <AnimatedTomato action="evals" size={84} className="page-head__art" fallback={legacyArt("evals")} />
        </div>
      </div>

      <section className="card">
        <div className="card__head"><span className="card__label">New run</span><FlaskConical size={16} /></div>
        <div className="grid grid--3" style={{ gap: 10 }}>
          <label>
            <span className="card__label">Dataset</span>
            <select className="select" value={form.dataset_id} onChange={(e) => setForm({ ...form, dataset_id: e.target.value })}>
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.id} · {d.case_count} cases</option>)}
            </select>
          </label>
          <label>
            <span className="card__label">Team</span>
            <select className="select" value={form.team_id} onChange={(e) => setForm({ ...form, team_id: e.target.value })}>
              {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
          <label>
            <span className="card__label">Prompt slug</span>
            <input className="input" value={form.prompt_slug} onChange={(e) => setForm({ ...form, prompt_slug: e.target.value })} />
          </label>
          <label>
            <span className="card__label">Version A</span>
            <input className="input" value={form.version_a} onChange={(e) => setForm({ ...form, version_a: e.target.value })} inputMode="numeric" />
          </label>
          <label>
            <span className="card__label">Version B</span>
            <input className="input" value={form.version_b} onChange={(e) => setForm({ ...form, version_b: e.target.value })} inputMode="numeric" />
          </label>
          <label>
            <span className="card__label">Model A</span>
            <select className="select" value={form.model_a} onChange={(e) => setForm({ ...form, model_a: e.target.value })}>
              {liveModels.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </label>
          <label>
            <span className="card__label">Model B</span>
            <select className="select" value={form.model_b} onChange={(e) => setForm({ ...form, model_b: e.target.value })}>
              {liveModels.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </label>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <button className="btn btn--primary" onClick={startRun} disabled={starting || !form.dataset_id}>
              <Play size={15} /> {starting ? "Running…" : "Start evaluation"}
            </button>
          </div>
        </div>
        <p className="card__hint" style={{ marginTop: 8 }}>
          Calls: {form.dataset_id ? (datasets.find((d) => d.id === form.dataset_id)?.case_count || 0) * 4 : 0}. A two-model comparison needs two genuinely distinct upstream models.
        </p>
      </section>

      {detail && (
        <section className="card">
          <div className="card__head">
            <span className="card__label">Run {detail.run.id}</span>
            <div className="row" style={{ gap: 8 }}>
              <Status tone={detail.run.status === "completed" ? "ok" : detail.run.status === "failed" ? "err" : "warn"}>{detail.run.status}</Status>
              <span className="badge">{detail.run.completed_cases}/{detail.run.total_cases} cases</span>
            </div>
          </div>
          {cells.length === 0 ? (
            <Empty title="No results yet" body="Cells appear as results arrive. Partial runs are labelled." />
          ) : (
            <>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Prompt</th><th>Model</th><th>Correct / N</th><th>Accuracy</th><th>Failures</th><th>p50 / p95</th><th>Tokens</th><th>Total ₹</th><th>₹ / correct</th></tr>
                  </thead>
                  <tbody>
                    {cells.map((c) => (
                      <tr key={`${c.prompt_version}-${c.model_alias}`}>
                        <td><strong>v{c.prompt_version}</strong></td>
                        <td className="mono">{c.model_alias}</td>
                        <td className="num">{c.correct} / {c.total}</td>
                        <td className="num"><strong>{c.accuracy != null ? pct(c.accuracy) : "—"}</strong></td>
                        <td className="num">{c.failures}</td>
                        <td className="num">{ms(c.p50_ms)} / {ms(c.p95_ms)}</td>
                        <td className="num">{c.total_tokens}</td>
                        <td className="num">{money(c.total_cost_inr)}</td>
                        <td className="num">{c.cost_per_correct_inr != null ? money(c.cost_per_correct_inr) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {detail.diffs.length > 0 && (
                <div style={{ marginTop: 14 }}>
                  <div className="card__label" style={{ marginBottom: 8 }}>Cases that changed between versions</div>
                  {detail.diffs.map((d, i) => (
                    <div key={i} className="row" style={{ marginBottom: 4 }}>
                      <span className="mono">{d.case_key}</span>
                      <span className="mono">{d.model_alias}</span>
                      <Status tone={d.direction === "improved" ? "ok" : "err"}>{d.direction}</Status>
                      <span className="card__hint">gold={d.gold_label} ({d.v_a_pred} → {d.v_b_pred})</span>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </section>
      )}

      <div className="card card--flush">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Run</th><th>Dataset</th><th>Prompt</th><th>Status</th><th>Progress</th><th>Created</th><th /></tr></thead>
            <tbody>
              {evalRuns.map((r) => (
                <tr key={r.id}>
                  <td className="mono">{r.id}</td>
                  <td>{r.dataset_id}</td>
                  <td>{r.prompt_slug}</td>
                  <td><Status tone={r.status === "completed" ? "ok" : r.status === "failed" ? "err" : "warn"}>{r.status}</Status></td>
                  <td className="num">{r.completed_cases}/{r.total_cases}</td>
                  <td className="sub">{relative(r.created_at)}</td>
                  <td><button className="btn btn--sm" onClick={() => loadRun(r.id)}>Inspect</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {evalRuns.length === 0 && <Empty title="No runs" body="Start your first 2×2 evaluation above." />}
      </div>
    </>
  );
}
