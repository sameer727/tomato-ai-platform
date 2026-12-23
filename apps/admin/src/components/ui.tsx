/** Shared presentational primitives: status badges, sparklines, skeletons, empty
 * states, drawers and dialogs. No data fetching happens here. */
import React, { useEffect, useId, useRef } from "react";
import { X } from "lucide-react";
import { AnimatedTomato } from "./AnimatedTomato";
import { legacyArt } from "../mascots";

export function Status({ tone, children }: { tone: "ok" | "warn" | "err" | "info" | "neutral" | "brand"; children: React.ReactNode }) {
  const cls = tone === "neutral" ? "badge" : `badge badge--${tone}`;
  return (
    <span className={cls}>
      {tone !== "neutral" && <span className="badge__dot" aria-hidden />}
      {children}
    </span>
  );
}

export function Metric({ label, value, hint, tone }: { label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: string }) {
  return (
    <div>
      <div className="card__label">{label}</div>
      <div className="metric" style={tone ? { color: tone } : undefined}>{value}</div>
      {hint && <div className="card__hint" style={{ marginTop: 4 }}>{hint}</div>}
    </div>
  );
}

/** Deterministic sparkline from real series values (no random noise). */
export function Sparkline({ values, tone = "var(--tomato)" }: { values: number[]; tone?: string }) {
  if (!values.length) return null;
  const w = 100;
  const h = 30;
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const span = max - min || 1;
  const pts = values.map((v, i) => {
    const x = values.length === 1 ? w : (i / (values.length - 1)) * w;
    const y = h - ((v - min) / span) * (h - 4) - 2;
    return [x, y] as const;
  });
  const line = pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const area = `${line} L${w},${h} L0,${h} Z`;
  return (
    <svg className="sparkline" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ color: tone }} role="img" aria-label="Trend sparkline">
      <path className="area" d={area} />
      <path d={line} />
    </svg>
  );
}

export function Ring({ value, label }: { value: number | null; label?: string }) {
  const pct = Math.max(0, Math.min(100, Math.round((value ?? 0) * 100)));
  return (
    <div className="ring" style={{ ["--pct" as any]: pct }} role="img" aria-label={`${pct}% ${label ?? ""}`}>
      <div>{value === null ? "—" : `${pct}%`}</div>
    </div>
  );
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div aria-busy="true" aria-live="polite">
      {Array.from({ length: lines }).map((_, i) => (
        <div key={i} className="skel skel--line" style={{ width: `${92 - i * 12}%` }} />
      ))}
    </div>
  );
}

export function Empty({ title, body, action }: { title: string; body: string; action?: React.ReactNode }) {
  return (
    <div className="empty">
      {!action && <AnimatedTomato action="idle" size={96} fallback={legacyArt("idle")} />}
      <h4>{title}</h4>
      <p>{body}</p>
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="alert alert--err" role="alert">
      <span>{message}</span>
      {onRetry && <button className="btn btn--sm" onClick={onRetry} style={{ marginLeft: "auto" }}>Retry</button>}
    </div>
  );
}

export function Drawer({ title, onClose, children, footer }: { title: React.ReactNode; onClose: () => void; children: React.ReactNode; footer?: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    ref.current?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <>
      <div className="drawer-scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Details"} tabIndex={-1} ref={ref}>
        <div className="drawer__head">
          <h2 style={{ fontSize: 17 }}>{title}</h2>
          <span className="spacer" />
          <button className="btn btn--ghost btn--sm" onClick={onClose} aria-label="Close details"><X size={16} /></button>
        </div>
        <div className="drawer__body">{children}</div>
        {footer && <div style={{ padding: "12px 20px", borderTop: "1px solid var(--border)" }}>{footer}</div>}
      </aside>
    </>
  );
}

export function Confirm({ title, body, confirmLabel, onConfirm, onCancel }: { title: string; body: string; confirmLabel: string; onConfirm: () => void; onCancel: () => void }) {
  const id = useId();
  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onCancel(); }}>
      <div className="palette" role="alertdialog" aria-labelledby={id} style={{ padding: 20, maxWidth: 420 }}>
        <div className="confirm-art"><AnimatedTomato action="idle" size={88} fallback={legacyArt("idle")} /></div>
        <h3 id={id}>{title}</h3>
        <p className="page-sub" style={{ margin: "8px 0 18px" }}>{body}</p>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button className="btn" onClick={onCancel}>Cancel</button>
          <button className="btn btn--primary" onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = React.useState(false);
  return (
    <button
      className="btn btn--sm"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        } catch { /* clipboard unavailable outside secure contexts */ }
      }}
    >
      {done ? "Copied" : label}
    </button>
  );
}
