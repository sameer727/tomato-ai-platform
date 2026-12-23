/** Formatting helpers. Financial values keep paise precision instead of rounding to
 * whole rupees, and latency figures keep one decimal so p95 drift is visible. */

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 4 });
const inrCompact = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", notation: "compact", maximumFractionDigits: 1 });
const int = new Intl.NumberFormat("en-IN");

export function money(value: number | null | undefined, compact = false): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const n = Number(value);
  if (compact && Math.abs(n) >= 10_000) return inrCompact.format(n);
  if (n !== 0 && Math.abs(n) < 0.01) return `₹${n.toFixed(4)}`;
  return inr.format(n);
}

export function count(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return int.format(Number(value));
}

export function ms(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const n = Number(value);
  return n >= 1000 ? `${(n / 1000).toFixed(2)} s` : `${n.toFixed(1)} ms`;
}

export function pct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return "—";
  return `${(Number(value) * 100).toFixed(digits)}%`;
}

export function relative(iso: string | null | undefined): string {
  if (!iso) return "—";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "—";
  const diff = Date.now() - t;
  const m = Math.round(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.round(h / 24)}d ago`;
}

export function shortId(id: string | null | undefined, n = 12): string {
  if (!id) return "—";
  return id.length > n ? `${id.slice(0, n)}…` : id;
}
