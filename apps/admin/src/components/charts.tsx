/** Axis-labelled SVG charts drawn from real series. Deliberately dependency-free:
 * the dataset sizes shown here (dozens of points) do not justify a chart library. */
import { useId } from "react";

export interface Point {
  x: string;
  y: number;
}

export function LineChart({
  data,
  height = 180,
  color = "var(--tomato)",
  format = (v: number) => String(v),
  area = true,
}: {
  data: Point[];
  height?: number;
  color?: string;
  format?: (v: number) => string;
  area?: boolean;
}) {
  const gid = useId().replace(/:/g, "");
  if (data.length === 0) {
    return <div className="empty"><p>No samples in this range.</p></div>;
  }
  const w = 640;
  const h = height;
  const pad = { l: 52, r: 10, t: 10, b: 24 };
  const ys = data.map((d) => d.y);
  const max = Math.max(...ys, 0.0001);
  const min = Math.min(...ys, 0);
  const span = max - min || 1;
  const px = (i: number) => pad.l + (i / Math.max(1, data.length - 1)) * (w - pad.l - pad.r);
  const py = (v: number) => pad.t + (1 - (v - min) / span) * (h - pad.t - pad.b);
  const line = data.map((d, i) => `${i === 0 ? "M" : "L"}${px(i).toFixed(1)},${py(d.y).toFixed(1)}`).join(" ");
  const region = `${line} L${px(data.length - 1).toFixed(1)},${h - pad.b} L${px(0).toFixed(1)},${h - pad.b} Z`;
  const ticks = [0, 0.5, 1].map((f) => min + span * f);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ width: "100%", height }} role="img" aria-label="Time series">
      <defs>
        <linearGradient id={`g${gid}`} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.22" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={pad.l} x2={w - pad.r} y1={py(t)} y2={py(t)} stroke="#ececec" strokeWidth="1" />
          <text x={pad.l - 6} y={py(t) + 3.5} fontSize="10" textAnchor="end" fill="#767676" fontFamily="Inter">{format(t)}</text>
        </g>
      ))}
      {area && <path d={region} fill={`url(#g${gid})`} />}
      <path d={line} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      {data.length <= 24 && data.map((d, i) => <circle key={i} cx={px(i)} cy={py(d.y)} r="2.6" fill="#fff" stroke={color} strokeWidth="1.6" />)}
      <text x={pad.l} y={h - 7} fontSize="10" fill="#767676" fontFamily="Inter">{data[0].x}</text>
      <text x={w - pad.r} y={h - 7} fontSize="10" fill="#767676" textAnchor="end" fontFamily="Inter">{data[data.length - 1].x}</text>
    </svg>
  );
}

export function BarChart({
  data,
  height = 180,
  color = "var(--blue-ocean)",
  format = (v: number) => String(v),
}: {
  data: Point[];
  height?: number;
  color?: string;
  format?: (v: number) => string;
}) {
  if (data.length === 0) return <div className="empty"><p>No samples in this range.</p></div>;
  const w = 640;
  const h = height;
  const pad = { l: 44, r: 10, t: 10, b: 26 };
  const max = Math.max(...data.map((d) => d.y), 0.0001);
  const bw = (w - pad.l - pad.r) / data.length;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ width: "100%", height }} role="img" aria-label="Bar chart">
      {[0, 0.5, 1].map((f, i) => {
        const y = pad.t + (1 - f) * (h - pad.t - pad.b);
        return (
          <g key={i}>
            <line x1={pad.l} x2={w - pad.r} y1={y} y2={y} stroke="#ececec" />
            <text x={pad.l - 6} y={y + 3.5} fontSize="10" textAnchor="end" fill="#767676" fontFamily="Inter">{format(max * f)}</text>
          </g>
        );
      })}
      {data.map((d, i) => {
        const bh = (d.y / max) * (h - pad.t - pad.b);
        return (
          <g key={i}>
            <rect
              x={pad.l + i * bw + bw * 0.16}
              y={h - pad.b - bh}
              width={Math.max(2, bw * 0.68)}
              height={Math.max(bh, d.y > 0 ? 2 : 0)}
              rx={Math.min(6, bw * 0.3)}
              fill={color}
            />
            <title>{`${d.x}: ${format(d.y)}`}</title>
          </g>
        );
      })}
    </svg>
  );
}
