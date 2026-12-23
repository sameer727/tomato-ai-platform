import { useState } from "react";
import { ArrowLeftRight, Check, FileCode2, Plus } from "lucide-react";
import type { DataBundle } from "../App";
import { AnimatedTomato } from "../components/AnimatedTomato";
import { legacyArt } from "../mascots";
import { api } from "../lib/api";
import { Confirm, Empty, Status } from "../components/ui";
import { relative, shortId } from "../lib/format";
import type { Prompt } from "../lib/types";

export default function Prompts({ data }: { data: DataBundle }) {
  const { prompts, teams, toast, refresh } = data;
  const [selected, setSelected] = useState<Prompt | null>(null);
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState("");
  const [compare, setCompare] = useState<{ a: number; b: number } | null>(null);
  const [pendingPromote, setPendingPromote] = useState<{ prompt: Prompt; version: number } | null>(null);
  const [creating, setCreating] = useState(false);
  const [newPrompt, setNewPrompt] = useState({ team_id: "", slug: "", description: "", template: "" });

  async function addVersion() {
    if (!selected || !draft.trim()) return;
    try {
      await api.post(`/api/admin/prompts/${selected.id}/versions`, {
        system_template: draft.trim(),
        variables_schema: { market: { type: "string", required: true, max_length: 16 } },
        change_note: note || "Added from console",
      });
      setDraft("");
      setNote("");
      toast("Immutable version added");
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  async function promote(prompt: Prompt, version: number) {
    try {
      await api.post(`/api/admin/prompts/${prompt.id}/promote`, { version });
      setPendingPromote(null);
      toast(`Promoted ${prompt.slug} to v${version} — caches invalidated`);
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  async function createPrompt() {
    if (!newPrompt.team_id || !newPrompt.slug.trim() || !newPrompt.template.trim()) return;
    setCreating(true);
    try {
      await api.post("/api/admin/prompts", {
        team_id: newPrompt.team_id,
        slug: newPrompt.slug.trim(),
        description: newPrompt.description,
        system_template: newPrompt.template.trim(),
        variables_schema: { market: { type: "string", required: true, max_length: 16 } },
      });
      setNewPrompt({ team_id: "", slug: "", description: "", template: "" });
      toast("Prompt created");
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setCreating(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Prompt registry</h1>
          <p className="page-sub">Immutable versions with checksums, strict non-executable rendering, and cache-invalidating promotion.</p>
        </div>
        <div className="row">
          <button className="btn btn--primary" onClick={() => setCreating((c) => !c)}><Plus size={15} /> {creating ? "Hide form" : "New prompt"}</button>
          <AnimatedTomato action="prompts" size={84} className="page-head__art" fallback={legacyArt("prompts")} />
        </div>
      </div>

      {creating && (
        <section className="card stack">
          <div className="grid grid--2" style={{ gap: 10 }}>
            <label>
              <span className="card__label">Team</span>
              <select className="select" value={newPrompt.team_id} onChange={(e) => setNewPrompt({ ...newPrompt, team_id: e.target.value })}>
                <option value="">Choose a team…</option>
                {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </label>
            <label>
              <span className="card__label">Slug</span>
              <input className="input" value={newPrompt.slug} onChange={(e) => setNewPrompt({ ...newPrompt, slug: e.target.value })} placeholder="support-triage" />
            </label>
          </div>
          <label>
            <span className="card__label">Description</span>
            <input className="input" value={newPrompt.description} onChange={(e) => setNewPrompt({ ...newPrompt, description: e.target.value })} />
          </label>
          <label>
            <span className="card__label">System template (use <code className="mono">{"{{market}}"}</code>)</span>
            <textarea className="textarea" value={newPrompt.template} onChange={(e) => setNewPrompt({ ...newPrompt, template: e.target.value })} />
          </label>
          <div className="row">
            <button className="btn btn--primary" onClick={createPrompt} disabled={creating && !newPrompt.team_id}>Create prompt</button>
            <span className="card__hint">Handlebars-style variables only; expressions are never evaluated.</span>
          </div>
        </section>
      )}

      <div className="masonry">
        {prompts.map((p) => (
          <article key={p.id} className="card card--interactive" onClick={() => setSelected(p)} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setSelected(p)}>
            <div className="card__head">
              <span className="card__label">{shortId(p.team_id, 10)}</span>
              <Status tone="ok">v{p.active_version}</Status>
            </div>
            <h3 style={{ fontFamily: "var(--font-mono)", fontSize: 15 }}>{p.slug}</h3>
            <p className="card__hint" style={{ marginTop: 4 }}>{p.description || "No description"}</p>
            <div className="row" style={{ marginTop: 10, justifyContent: "space-between" }}>
              <span className="badge">{p.versions.length} versions</span>
              <span className="card__hint">updated {relative(p.versions[p.versions.length - 1]?.created_at)}</span>
            </div>
          </article>
        ))}
      </div>
      {prompts.length === 0 && <Empty title="No prompts yet" body="Seed data usually provides support-triage and refund-assistant. Create one to get started." action={<button className="btn btn--primary" onClick={() => setCreating(true)}>New prompt</button>} />}

      {selected && (
        <>
          <div className="drawer-scrim" onClick={() => setSelected(null)} />
          <aside className="drawer" role="dialog" aria-modal="true" aria-label={`${selected.slug} editor`} style={{ width: "min(760px, 100vw)" }}>
            <div className="drawer__head">
              <FileCode2 size={16} />
              <h2 style={{ fontSize: 17 }}>{selected.slug}</h2>
              <Status tone="ok">active v{selected.active_version}</Status>
              <span className="spacer" />
              <button className="btn btn--sm" onClick={() => setSelected(null)}>Close</button>
            </div>
            <div className="drawer__body">
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Version</th><th>Note</th><th>Checksum</th><th>Created</th><th /></tr></thead>
                  <tbody>
                    {selected.versions.map((v) => (
                      <tr key={v.id}>
                        <td><strong>v{v.version}</strong></td>
                        <td className="sub" style={{ maxWidth: 260, whiteSpace: "normal" }}>{v.change_note || "—"}</td>
                        <td className="mono">{v.checksum.slice(0, 10)}</td>
                        <td className="sub">{relative(v.created_at)}</td>
                        <td>
                          <div className="row" style={{ gap: 4 }}>
                            {v.version !== selected.active_version && (
                              <button className="btn btn--sm" onClick={() => setPendingPromote({ prompt: selected, version: v.version })}>
                                <Check size={12} /> Promote
                              </button>
                            )}
                            <button className="btn btn--sm btn--ghost" onClick={() => setCompare({ a: selected.active_version, b: v.version })}>
                              <ArrowLeftRight size={12} /> Diff
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {compare && (
                <section>
                  <div className="card__label" style={{ marginBottom: 8 }}>Diff v{compare.a} → v{compare.b}</div>
                  <div className="grid grid--2" style={{ gap: 10 }}>
                    {[compare.a, compare.b].map((ver) => {
                      const v = selected.versions.find((x) => x.version === ver);
                      return (
                        <div key={ver} className="card" style={{ background: "var(--surface-2)", borderColor: "transparent" }}>
                          <div className="card__label">v{ver}</div>
                          <pre className="mono" style={{ whiteSpace: "pre-wrap", margin: 0, fontSize: 11.5 }}>{v?.system_template || "—"}</pre>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}

              <section>
                <div className="card__label" style={{ marginBottom: 8 }}>Add version</div>
                <textarea className="textarea" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="New immutable system template using {{market}}" />
                <div className="row" style={{ marginTop: 8 }}>
                  <input className="input" style={{ maxWidth: 260 }} placeholder="Change note" value={note} onChange={(e) => setNote(e.target.value)} />
                  <button className="btn btn--primary btn--sm" onClick={addVersion} disabled={!draft.trim()}>Add version</button>
                </div>
              </section>
            </div>
          </aside>
        </>
      )}

      {pendingPromote && (
        <Confirm
          title={`Promote ${pendingPromote.prompt.slug} to v${pendingPromote.version}?`}
          body="Promotion swaps the active pointer atomically and invalidates this team's semantic cache so stale answers cannot be reused."
          confirmLabel="Promote version"
          onConfirm={() => promote(pendingPromote.prompt, pendingPromote.version)}
          onCancel={() => setPendingPromote(null)}
        />
      )}
    </>
  );
}
