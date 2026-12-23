import { useCallback, useEffect, useRef, useState } from "react";
import { Bot, Send } from "lucide-react";
import type { DataBundle } from "../App";
import { Mascot } from "../mascots";
import { api, ApiError, publicPost } from "../lib/api";
import { Empty, Status } from "../components/ui";
import { money, shortId } from "../lib/format";
import type { AgentOrder, TraceDetail } from "../lib/types";

interface ToolEvent {
  tool: string;
  result: Record<string, unknown>;
}

function toolLabel(result: ToolEvent["result"]): string {
  for (const label of [result?.reason, result?.status]) {
    if (typeof label === "string" && label.trim()) return label.trim();
  }
  if (result?.found === true) return "Found";
  if (result?.found === false) return "Not found";
  return "—";
}

type Confirmation = { confirmation_token: string; order_id: string; amount_inr: number };

interface Turn {
  id: number;
  role: "user" | "agent";
  text?: string;
  toolEvents?: ToolEvent[];
  traces?: { request_id: string; provider: string; fallback: boolean; turn: number }[];
}

interface Receipt {
  status: string;
  order_id: string;
  amount_inr: number;
  receipt_code: string;
  idempotent_replay: boolean;
}

export default function Refund({ data }: { data: DataBundle }) {
  const [customer, setCustomer] = useState("demo-A");
  // Remount session state on customer changes so late responses cannot cross customers.
  return <CustomerRefund key={customer} data={data} customer={customer} setCustomer={setCustomer} />;
}

function CustomerRefund({ data, customer, setCustomer }: {
  data: DataBundle;
  customer: string;
  setCustomer: (customer: string) => void;
}) {
  const { meta, openTrace, toast, refresh } = data;
  const [orders, setOrders] = useState<AgentOrder[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [input, setInput] = useState(customer === "demo-A"
    ? "My cancelled order TM-1042 was charged. Please refund it."
    : "Please check whether order TM-1045 is eligible for a refund.");
  const [chaos, setChaos] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pending, setPending] = useState<Confirmation | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [busy, setBusy] = useState(false);
  const [traceData, setTraceData] = useState<TraceDetail | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const nextTurn = useRef(0);
  const inFlight = useRef(false);
  const orderRequest = useRef(0);
  const traceRequest = useRef(0);
  const [orderStatus, setOrderStatus] = useState<"loading" | "ready" | "error">("loading");

  const loadOrders = useCallback(async (cid: string) => {
    const request = ++orderRequest.current;
    setOrderStatus("loading");
    try {
      const res = await fetch(`/api/agent/orders?customer_id=${encodeURIComponent(cid)}`);
      if (!res.ok) throw new Error("Orders unavailable");
      const d = await res.json();
      if (request !== orderRequest.current) return;
      if (!Array.isArray(d.orders)) throw new Error("Invalid order response");
      setOrders(d.orders);
      setOrderStatus("ready");
    } catch {
      if (request !== orderRequest.current) return;
      setOrders([]);
      setOrderStatus("error");
    }
  }, []);

  useEffect(() => { loadOrders(customer); }, [customer, loadOrders]);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth" }); }, [turns.length]);

  function clearDecision() {
    setPending(null);
    setReceipt(null);
    traceRequest.current += 1;
    setTraceData(null);
  }

  async function send() {
    if (!input.trim() || inFlight.current) return;
    inFlight.current = true;
    clearDecision();
    setBusy(true);
    const text = input;
    const userTurn = nextTurn.current;
    nextTurn.current += 2;
    setInput("");
    setTurns((t) => [...t, { id: userTurn, role: "user", text }]);
    try {
      let sid = sessionId;
      if (!sid) {
        const s = await publicPost<{ session_id: string }>("/api/agent/sessions", { customer_id: customer });
        sid = s.session_id;
        setSessionId(sid);
      }
      const res = await fetch(`/api/agent/sessions/${encodeURIComponent(sid)}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: text, chaos_fail_provider: meta?.eval_hooks && chaos ? chaos : undefined }),
      });
      const payload = await res.json();
      if (!res.ok) throw new Error(payload?.error?.message || `HTTP ${res.status}`);
      setTurns((t) => [...t, {
        id: userTurn + 1,
        role: "agent",
        text: payload.reply,
        toolEvents: payload.tool_events || [],
        traces: payload.traces || [],
      }]);
      const decision = payload.pending_confirmation as Confirmation | null | undefined;
      if (decision && (typeof decision.confirmation_token !== "string" || !decision.confirmation_token.trim() ||
          typeof decision.order_id !== "string" || !decision.order_id.trim() ||
          !Number.isFinite(decision.amount_inr) || decision.amount_inr <= 0)) {
        throw new Error("Invalid refund details. Please recheck the order.");
      }
      setPending(decision ?? null);
      await loadOrders(customer);
    } catch (e: unknown) {
      toast(e instanceof Error ? e.message : "Message could not be sent.", "err");
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  async function confirm() {
    if (!sessionId || !pending || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      const res = await fetch(`/api/agent/sessions/${encodeURIComponent(sessionId)}/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation_token: pending.confirmation_token }),
      });
      const payload = await res.json();
      if (!res.ok) throw new Error(payload?.error?.message || `HTTP ${res.status}`);
      const result = payload.receipt as Receipt | undefined;
      if (!result || !result.receipt_code || result.order_id !== pending.order_id ||
          result.amount_inr !== pending.amount_inr) {
        throw new Error("Receipt could not be verified. Recheck the order before retrying.");
      }
      setReceipt(result);
      setPending(null);
      toast(result.idempotent_replay ? "Existing receipt. No second refund issued." : "Mock refund recorded");
      await loadOrders(customer);
      try { await refresh(); } catch { toast("Receipt saved. Dashboard refresh failed.", "err"); }
    } catch (e: unknown) {
      setPending(null);
      toast(e instanceof Error ? e.message : "Recheck the order before retrying.", "err");
      await loadOrders(customer);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  async function openTurnTrace(id: string) {
    const request = ++traceRequest.current;
    setTraceData(null);
    try {
      const trace = await api.get<TraceDetail>(`/api/admin/traces/${encodeURIComponent(id)}`);
      if (request === traceRequest.current) setTraceData(trace);
    } catch (error) {
      if (request !== traceRequest.current) return;
      toast(error instanceof ApiError && error.status === 404
        ? "Trace unavailable. Try again shortly."
        : "Unable to load this trace.", "err");
    }
  }

  function presetOrder(orderId: string) {
    if (inFlight.current) return;
    clearDecision();
    setInput(`My order ${orderId} — please check whether I can get a refund.`);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Refund agent</h1>
          <p className="page-sub">Check a mock order, review the amount and confirm a refund. Select a model turn to inspect its trace.</p>
        </div>
        <div className="row">
          <select className="select" style={{ width: 150 }} value={customer} disabled={busy} onChange={(e) => setCustomer(e.target.value)} aria-label="Customer">
            <option value="demo-A">demo-A</option>
            <option value="demo-B">demo-B</option>
          </select>
          <Status tone={meta?.provider_mode === "live" ? "ok" : "warn"}>{meta?.provider_mode === "live" ? "Live" : "Simulator"}</Status>
        </div>
      </div>

      <div className="split">
        <section className="card" style={{ display: "flex", flexDirection: "column", minHeight: 460 }}>
          <div className="card__head">
            <span className="card__label">Conversation</span>
            <div className="row" style={{ gap: 6 }}>
              {meta?.eval_hooks && (
                <select className="select" style={{ width: 150, height: 32 }} value={chaos} disabled={busy} onChange={(e) => setChaos(e.target.value)} aria-label="Chaos injection">
                  <option value="">No chaos</option>
                  {(meta?.providers || []).map((p) => <option key={p} value={p}>Fail {p}</option>)}
                </select>
              )}
            </div>
          </div>

          <div className="chat" style={{ flex: 1, overflowY: "auto", maxHeight: 380, paddingRight: 4 }}>
            {turns.length === 0 && (
              <Empty title="Start a refund conversation" body="Try TM-1042 for the eligible path, TM-1043 for human review, or TM-1045 as the other customer." action={<Mascot name="refund" size={120} floating />} />
            )}
            {turns.map((t) => (
              <div key={t.id} className={t.role === "user" ? "bubble bubble--user" : "bubble bubble--agent"}>
                {t.text}
                {t.toolEvents && t.toolEvents.length > 0 && (
                  <div style={{ marginTop: 8 }}>
                    {t.toolEvents.map((ev, i) => (
                      <div key={i} className="tool-step">
                        <Bot size={12} />
                        <code>{ev.tool}</code>
                        <span>{toolLabel(ev.result)}</span>
                      </div>
                    ))}
                  </div>
                )}
                {t.traces && t.traces.length > 0 && (
                  <div className="row" style={{ gap: 6, marginTop: 8 }}>
                    {t.traces.map((tr) => (
                      <button key={tr.request_id} className="badge badge--info" style={{ border: 0, cursor: "pointer" }} onClick={() => openTurnTrace(tr.request_id)} title={tr.request_id}>
                        turn {tr.turn} · {tr.provider}{tr.fallback ? " · fallback" : ""}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
            <div ref={bottom} />
          </div>

          <div style={{ marginTop: 12 }}>
            <textarea className="textarea" style={{ fontFamily: "var(--font-body)", fontSize: 13.5 }} aria-label="Refund request" rows={3} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); }} />
            <div className="row" style={{ marginTop: 8 }}>
              <button className="btn btn--primary" onClick={send} disabled={busy || !input.trim()}><Send size={14} /> {busy ? "Working…" : "Send"}</button>
              <span className="card__hint">Ctrl/⌘ + Enter to send</span>
            </div>
          </div>

          {pending && (
            <div className="alert alert--ok" role="status" style={{ marginTop: 12, flexWrap: "wrap" }}>
              Eligible: <strong>{pending.order_id}</strong> for <strong>{money(pending.amount_inr)}</strong>. A refund is only written after you confirm.
              <button className="btn btn--primary btn--sm" style={{ marginLeft: "auto" }} onClick={confirm} disabled={busy}>Confirm refund</button>
            </div>
          )}
          {receipt && (
            <div className="key-reveal" style={{ marginTop: 12 }}>
              Receipt {receipt.receipt_code} · {receipt.order_id} · {receipt.status} · {money(receipt.amount_inr)} {receipt.idempotent_replay ? "· idempotent replay" : ""}
            </div>
          )}
        </section>

        <div className="stack">
          <section className="card">
            <div className="card__head"><span className="card__label">Mock orders · {customer}</span><span className="badge">{orders.length}</span></div>
            {orderStatus === "loading" ? <p role="status">Loading orders…</p> :
             orderStatus === "error" ? <div className="alert alert--err" role="alert">Could not load orders. <button className="btn btn--sm" onClick={() => loadOrders(customer)}>Retry</button></div> :
             orders.length === 0 ? <Empty title="No synthetic orders" body="Seed data should contain TM-1042 … TM-1046." /> : (
              <div className="stack" style={{ gap: 8 }}>
                {orders.map((o) => (
                  <button key={o.order_id} className="palette__item" style={{ padding: "10px 8px", border: "1px solid var(--border)", borderRadius: 12 }} disabled={busy} onClick={() => presetOrder(o.order_id)}>
                    <div style={{ textAlign: "left" }}>
                      <div className="mono">{o.order_id} · {money(o.amount_inr)}</div>
                      <div className="card__hint">{o.payment_status} · {o.delivery_status} · {o.item_summary}</div>
                    </div>
                    {o.refund ? <Status tone="ok">{o.refund.receipt_code}</Status> : <Status tone="neutral">{o.order_status}</Status>}
                  </button>
                ))}
              </div>
            )}
          </section>

          <section className="card">
            <div className="card__head"><span className="card__label">Linked traces</span></div>
            {traceData ? (
              <div className="stack">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span className="mono">{shortId(traceData.request_id, 20)}</span>
                  <Status tone={traceData.status_code < 400 ? "ok" : "err"}>{traceData.status_code}</Status>
                </div>
                <div className="row" style={{ gap: 6 }}>
                  <span className="badge">{traceData.selected_provider}</span>
                  <span className="badge">{traceData.total_tokens} tokens</span>
                  <span className="badge">{money(traceData.cost_inr)}</span>
                </div>
                <button className="btn btn--sm" onClick={() => openTrace(traceData.request_id)}>Open full trace</button>
              </div>
            ) : (
              <p className="card__hint">Click a turn badge to inspect the gateway trace for that model call.</p>
            )}
          </section>
        </div>
      </div>
    </>
  );
}
