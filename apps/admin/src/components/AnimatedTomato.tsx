import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { CSSProperties, ReactNode } from "react";

export const tomatoActions = [
  "gateway", "login", "privacy", "playground", "refund", "idle",
  "thinking", "success", "error", "budget", "cache", "routing",
  "guardrails", "prompts", "evals", "traces", "teams",
] as const;
export type TomatoAction = (typeof tomatoActions)[number];

const aliases: Record<string, TomatoAction> = {
  hero: "gateway", home: "gateway", overview: "gateway",
  welcome: "login", password: "privacy", support: "refund", agent: "refund",
  chat: "playground", empty: "idle", waiting: "idle", loading: "thinking",
  done: "success", failure: "error", budgets: "budget", billing: "budget",
  policy: "routing", router: "routing", shield: "guardrails", safety: "guardrails",
  registry: "prompts", prompt: "prompts", prompts: "prompts", eval: "evals", evaluation: "evals",
  evals: "evals", trace: "traces", traces: "traces",
  security: "guardrails", guardrails: "guardrails",
  team: "teams", teams: "teams", keys: "teams",
  playground: "playground", gateway_card: "gateway",
};
export function tomatoAction(name: string): TomatoAction {
  const id = name.trim().toLowerCase();
  if (tomatoActions.some(item => item === id)) return id as TomatoAction;
  return Object.prototype.hasOwnProperty.call(aliases, id) ? aliases[id] : "idle";
}

const storageKey = "tomato:pause-animation";
const preference = "(prefers-reduced-motion: reduce)";
let paused = false;
try { paused = typeof window !== "undefined" && window.localStorage.getItem(storageKey) === "1"; }
catch { /* Private browsing may disable storage. */ }

const listeners = new Set<() => void>();
function notify() { listeners.forEach(fn => fn()); }
function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}
function switchMotion() {
  paused = !paused;
  try { window.localStorage.setItem(storageKey, paused ? "1" : "0"); }
  catch { /* The session preference still works. */ }
  notify();
}
function systemState() {
  if (typeof window === "undefined") return "hidden";
  if (window.matchMedia?.(preference).matches) return "reduced";
  return document.hidden ? "hidden" : "normal";
}
function onSystemChange(fn: () => void) {
  const media = window.matchMedia?.(preference);
  media?.addEventListener("change", fn);
  document.addEventListener("visibilitychange", fn);
  return () => {
    media?.removeEventListener("change", fn);
    document.removeEventListener("visibilitychange", fn);
  };
}
const getPaused = () => paused;
const ssrPaused = () => false;
const ssrState = () => "hidden" as const;
function useMotionPolicy() {
  const stopped = useSyncExternalStore(subscribe, getPaused, ssrPaused);
  const system = useSyncExternalStore(onSystemChange, systemState, ssrState);
  return { stopped, system, play: !stopped && system === "normal" };
}

/** Render once in the app shell and once on the separate sign-in screen. */
export function TomatoMotionToggle({ className }: { className?: string }) {
  const { stopped, system } = useMotionPolicy();
  if (system === "reduced") return null;
  return (
    <button className={className} type="button" onClick={switchMotion}>
      {stopped ? "Resume animations" : "Pause animations"}
    </button>
  );
}

export interface AnimatedTomatoProps {
  action: TomatoAction;
  /** Maximum width in pixels, or a responsive CSS width. */
  size?: CSSProperties["width"];
  className?: string;
  priority?: boolean;
  paused?: boolean;
  /** Public directory URL, including the tomato-motion directory. */
  assetBase?: string;
  /** Optional original SVG or other last resort if both WebPs fail. */
  fallback?: ReactNode;
  /** Preserved from legacy Mascot callers; applied to the non-animated placement cell. */
  style?: CSSProperties;
}

function Sprite({ action, base, play, priority, fallback }: {
  action: TomatoAction; base: string; play: boolean; priority: boolean; fallback: ReactNode;
}) {
  const [failed, setFailed] = useState<"animation" | "both" | null>(null);
  if (failed === "both") return <>{fallback}</>;
  const moving = play && failed === null;
  const src = base + "/" + action + (moving ? "" : "-still") + ".webp";
  return (
    <img alt="" src={src} draggable={false} decoding="async"
      loading={priority ? "eager" : "lazy"}
      data-playback={moving ? "playing" : failed ? "fallback" : "still"}
      onError={() => setFailed(moving ? "animation" : "both")}
      style={{ width: "100%", height: "100%", objectFit: "contain", display: "block" }} />
  );
}

/** Artwork only. Keep real status text and controls outside this element. */
export function AnimatedTomato({
  action, size = 152, priority = false, className, assetBase = "/tomato-motion",
  paused: stopHere = false, fallback = null, style,
}: AnimatedTomatoProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(priority);
  const { play } = useMotionPolicy();
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") { setVisible(true); return; }
    const io = new IntersectionObserver(entries => {
      const last = entries[entries.length - 1];
      if (last) setVisible(last.isIntersecting);
    });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  const base = assetBase.replace(/\/+$/, "");
  return (
    <span ref={ref} className={className} data-tomato={action} aria-hidden="true"
      style={{ display: "block", position: "relative", width: size, maxWidth: "100%",
        aspectRatio: "816 / 704", minWidth: 0, flexShrink: 1, pointerEvents: "none", ...style }}>
      <Sprite key={base + "/" + action} action={action} base={base}
        play={play && visible && !stopHere} priority={priority} fallback={fallback} />
    </span>
  );
}

/** Optional bridge. Preserve additional existing props when merging the old component. */
export function Mascot({ name, size, className, fallback }: {
  name: string; size?: CSSProperties["width"]; floating?: boolean;
  className?: string; fallback?: ReactNode;
}) {
  return <AnimatedTomato action={tomatoAction(name)} size={size} className={className} fallback={fallback} />;
}

export default AnimatedTomato;
