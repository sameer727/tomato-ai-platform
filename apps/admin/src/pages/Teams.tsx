import { useMemo, useState } from "react";
import { KeyRound, Plus, RotateCcw, Trash2 } from "lucide-react";
import type { DataBundle } from "../App";
import { AnimatedTomato } from "../components/AnimatedTomato";
import { legacyArt } from "../mascots";
import { api } from "../lib/api";
import { Confirm, CopyButton, Empty, Status, Skeleton } from "../components/ui";
import { money, count, pct, relative } from "../lib/format";
import type { ApiKey, Team } from "../lib/types";

export default function Teams({ data, selectedTeam, loadKeys }: { data: DataBundle; selectedTeam: string; loadKeys: (teamId: string) => Promise<void> }) {
  const { teams, metrics, toast, refresh, loading } = data;
  const [query, setQuery] = useState("");
  const [detail, setDetail] = useState<Team | null>(null);
  const [newName, setNewName] = useState("");
  const [newBudget, setNewBudget] = useState("100");
  const [newRpm, setNewRpm] = useState("60");
  const [creating, setCreating] = useState(false);
  const [revealed, setRevealed] = useState<{ team: string; key: string } | null>(null);
  const [pendingRevoke, setPendingRevoke] = useState<ApiKey | null>(null);
  const [budgetDraft, setBudgetDraft] = useState<{ team: Team; inr: string; tokens: string } | null>(null);

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return teams.filter((t) => !needle || `${t.name} ${t.id} ${t.slug}`.toLowerCase().includes(needle));
  }, [teams, query]);

  async function createTeam() {
    if (!newName.trim()) return;
    setCreating(true);
    try {
      await api.post("/api/admin/teams", { name: newName.trim(), budget_inr: Number(newBudget) || 100, rpm_limit: Number(newRpm) || 60 });
      setNewName("");
      toast("Team created");
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setCreating(false);
    }
  }

  async function issueKey(teamId: string) {
    try {
      const res = await api.post<{ api_key: string }>(`/api/admin/teams/${teamId}/keys`, { name: "console" });
      setRevealed({ team: teamId, key: res.api_key });
      toast("Key issued — copy it now, it is shown once");
      await loadKeys(teamId);
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  async function revoke(key: ApiKey) {
    try {
      await api.del(`/api/admin/keys/${key.id}`);
      toast("Key revoked");
      setPendingRevoke(null);
      await loadKeys(key.team_id);
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  async function saveBudget() {
    if (!budgetDraft) return;
    try {
      await api.patch(`/api/admin/teams/${budgetDraft.team.id}`, {
        budget_inr: Number(budgetDraft.inr) || 0,
        token_budget: Number(budgetDraft.tokens) || 0,
      });
      toast("Budget updated for the current billing period");
      setBudgetDraft(null);
      await refresh();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  async function openTeam(team: Team) {
    setDetail(team);
    setBudgetDraft({ team, inr: String(team.budget_inr), tokens: String(team.token_budget) });
    await loadKeys(team.id);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Teams & API keys</h1>
          <p className="page-sub">{teams.length} seeded product teams. Keys are hashed with a server-side pepper and only the masked prefix is stored.</p>
        </div>
        <div className="row">
          <input className="input" style={{ width: 240 }} placeholder="Search teams" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search teams" />
          <AnimatedTomato action="teams" size={84} className="page-head__art" fallback={legacyArt("teams")} />
        </div>
      </div>

      {revealed && (
        <div className="key-reveal">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
            <strong>New key for {revealed.team} — shown once</strong>
            <CopyButton text={revealed.key} />
          </div>
          {revealed.key}
        </div>
      )}

      <section className="card">
        <div className="card__head"><span className="card__label">Create team</span></div>
        <div className="row">
          <input className="input" style={{ maxWidth: 260 }} placeholder="Team name" value={newName} onChange={(e) => setNewName(e.target.value)} aria-label="New team name" />
          <input className="input" style={{ maxWidth: 140 }} placeholder="Budget ₹" value={newBudget} onChange={(e) => setNewBudget(e.target.value)} aria-label="Budget INR" />
          <input className="input" style={{ maxWidth: 120 }} placeholder="RPM" value={newRpm} onChange={(e) => setNewRpm(e.target.value)} aria-label="RPM limit" />
          <button className="btn btn--primary" onClick={createTeam} disabled={creating || !newName.trim()}><Plus size={15} /> Create</button>
        </div>
      </section>

      <div className="card card--flush">
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Team</th><th>Policy</th><th>RPM</th><th>Spent / budget</th><th>Tokens</th><th>Keys</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {loading && teams.length === 0 && (
                <tr><td colSpan={7}><Skeleton lines={4} /></td></tr>
              )}
              {visible.map((t) => {
                const p = Math.min(1, t.spent_inr / Math.max(t.budget_inr, 0.01));
                return (
                  <tr key={t.id} style={t.id === selectedTeam ? { background: "#fff8f7" } : undefined}>
                    <td>
                      <button className="btn btn--ghost btn--sm" style={{ padding: 0, height: "auto", fontWeight: 700 }} onClick={() => openTeam(t)}>{t.name}</button>
                      <div className="sub mono">{t.id}</div>
                    </td>
                    <td><span className="badge">{t.default_policy}</span></td>
                    <td className="num">{t.rpm_limit}</td>
                    <td>
                      <div className="num">{money(t.spent_inr)} <span className="sub">/ {money(t.budget_inr, true)}</span></div>
                      <div className="progress" style={{ marginTop: 5 }}><span style={{ width: `${p * 100}%`, background: p > 0.85 ? "var(--err)" : undefined }} /></div>
                    </td>
                    <td className="num">{count(t.spent_tokens)}</td>
                    <td className="num">{t.active_keys}</td>
                    <td>
                      <div className="row" style={{ gap: 6 }}>
                        <button className="btn btn--sm" onClick={() => issueKey(t.id)}><KeyRound size={13} /> Issue</button>
                        <button className="btn btn--sm btn--ghost" onClick={() => openTeam(t)}>Manage</button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {!loading && visible.length === 0 && <Empty title="No teams match" body="Adjust the search text to find a team." />}
      </div>

      {detail && (
        <div className="drawer-scrim" onClick={() => setDetail(null)} />
      )}
      {detail && (
        <aside className="drawer" role="dialog" aria-modal="true" aria-label={`${detail.name} details`}>
          <div className="drawer__head">
            <h2 style={{ fontSize: 17 }}>{detail.name}</h2>
            <span className="spacer" />
            <button className="btn btn--sm" onClick={() => setDetail(null)}>Close</button>
          </div>
          <div className="drawer__body">
            <div className="grid grid--2" style={{ gap: 10 }}>
              <div className="hero__stat"><div className="card__label">Spent</div><b>{money(detail.spent_inr)}</b></div>
              <div className="hero__stat"><div className="card__label">Held</div><b>{money(detail.held_inr)}</b></div>
              <div className="hero__stat"><div className="card__label">Budget</div><b>{money(detail.budget_inr)}</b></div>
              <div className="hero__stat"><div className="card__label">Policy rev</div><b>{detail.active_policy_rev}</b></div>
            </div>

            <section>
              <div className="card__label" style={{ marginBottom: 8 }}>Budget for this period</div>
              {budgetDraft && budgetDraft.team.id === detail.id ? (
                <div className="stack">
                  <div className="row">
                    <input className="input" value={budgetDraft.inr} onChange={(e) => setBudgetDraft({ ...budgetDraft, inr: e.target.value })} aria-label="Monthly INR budget" />
                    <input className="input" value={budgetDraft.tokens} onChange={(e) => setBudgetDraft({ ...budgetDraft, tokens: e.target.value })} aria-label="Token budget" />
                  </div>
                  <div className="row">
                    <button className="btn btn--primary btn--sm" onClick={saveBudget}>Save</button>
                    <span className="card__hint">INR budget · token budget</span>
                  </div>
                </div>
              ) : (
                <button className="btn btn--sm" onClick={() => setBudgetDraft({ team: detail, inr: String(detail.budget_inr), tokens: String(detail.token_budget) })}>
                  <RotateCcw size={13} /> Edit budgets
                </button>
              )}
            </section>

            <section>
              <div className="card__label" style={{ marginBottom: 8 }}>API keys</div>
              {(data.keysByTeam[detail.id] || []).length === 0 ? (
                <Empty title="No keys" body="Issue a key to let this team call the gateway." action={<button className="btn btn--primary btn--sm" onClick={() => issueKey(detail.id)}>Issue key</button>} />
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead><tr><th>Key</th><th>Used</th><th>Status</th><th /></tr></thead>
                    <tbody>
                      {(data.keysByTeam[detail.id] || []).map((k) => (
                        <tr key={k.id}>
                          <td className="mono">{k.masked_prefix}</td>
                          <td className="sub">{relative(k.last_used_at)}</td>
                          <td>{k.revoked_at ? <Status tone="err">revoked</Status> : <Status tone="ok">active</Status>}</td>
                          <td>
                            {!k.revoked_at && (
                              <button className="btn btn--sm btn--danger" onClick={() => setPendingRevoke(k)}><Trash2 size={12} /> Revoke</button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <p className="card__hint">Cache hit contribution: {pct(metrics?.cache_hit_rate ?? 0)} platform-wide.</p>
          </div>
        </aside>
      )}

      {pendingRevoke && (
        <Confirm
          title="Revoke this API key?"
          body={`Requests using ${pendingRevoke.masked_prefix} will immediately receive 401 invalid_api_key. This cannot be undone.`}
          confirmLabel="Revoke key"
          onConfirm={() => revoke(pendingRevoke)}
          onCancel={() => setPendingRevoke(null)}
        />
      )}
    </>
  );
}
