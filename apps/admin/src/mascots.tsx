/** Shared animated mascot bridge.

 * All visible mascot placements now use the supplied transparent animated 3D WebP
 * loops through AnimatedTomato. The original code-authored SVGs remain exported and
 * are passed only as the last-resort fallback when both animated and still WebPs fail.
 */
import type { CSSProperties, ReactNode } from "react";
import { AnimatedTomato, tomatoAction, type TomatoAction } from "./components/AnimatedTomato";

import heroImg from "./assets/mascots/tomato-hero.svg";
import gatewayImg from "./assets/mascots/tomato-gateway.svg";
import routingImg from "./assets/mascots/tomato-routing.svg";
import budgetImg from "./assets/mascots/tomato-budget.svg";
import cacheImg from "./assets/mascots/tomato-cache.svg";
import securityImg from "./assets/mascots/tomato-security.svg";
import evalImg from "./assets/mascots/tomato-eval.svg";
import promptImg from "./assets/mascots/tomato-prompt.svg";
import refundImg from "./assets/mascots/tomato-refund.svg";
import successImg from "./assets/mascots/tomato-success.svg";
import errorImg from "./assets/mascots/tomato-error.svg";
import emptyImg from "./assets/mascots/tomato-empty.svg";
import loadingImg from "./assets/mascots/tomato-loading.svg";

/** Legacy SVG map preserved for emergency fallback and backwards-compatible imports. */
export const MASCOTS = {
  hero: heroImg,
  gateway: gatewayImg,
  routing: routingImg,
  budget: budgetImg,
  cache: cacheImg,
  security: securityImg,
  evaluation: evalImg,
  prompt: promptImg,
  refund: refundImg,
  success: successImg,
  error: errorImg,
  empty: emptyImg,
  loading: loadingImg,
} as const;

export type MascotName = keyof typeof MASCOTS;

/** Explicit legacy name -> animated action mapping (no accidental fallthrough to idle). */
export const LEGACY_NAME_ACTIONS: Record<MascotName, TomatoAction> = {
  hero: "login",
  gateway: "gateway",
  routing: "routing",
  budget: "budget",
  cache: "cache",
  security: "guardrails",
  evaluation: "evals",
  prompt: "prompts",
  refund: "refund",
  success: "success",
  error: "error",
  empty: "playground",
  loading: "thinking",
};

const FALLBACK_BY_ACTION: Record<TomatoAction, string> = {
  gateway: gatewayImg,
  login: heroImg,
  privacy: heroImg,
  playground: emptyImg,
  refund: refundImg,
  idle: emptyImg,
  thinking: loadingImg,
  success: successImg,
  error: errorImg,
  budget: budgetImg,
  cache: cacheImg,
  routing: routingImg,
  guardrails: securityImg,
  prompts: promptImg,
  evals: evalImg,
  traces: gatewayImg,
  teams: heroImg,
};

/** Inline legacy artwork node used only when both animated and still WebPs fail. */
export function legacyArt(action: string): ReactNode {
  const resolved = tomatoAction(action);
  const src = FALLBACK_BY_ACTION[resolved] ?? heroImg;
  return (
    <img
      src={src}
      alt=""
      aria-hidden="true"
      draggable={false}
      style={{ width: "100%", height: "100%", objectFit: "contain", display: "block" }}
    />
  );
}

export interface MascotProps {
  name: MascotName | string;
  size?: CSSProperties["width"];
  className?: string;
  style?: CSSProperties;
  alt?: string;
  floating?: boolean;
  priority?: boolean;
  paused?: boolean;
  fallback?: ReactNode;
}

export function Mascot({
  name,
  size = 96,
  className,
  style,
  alt: _alt = "",
  floating = false,
  priority = false,
  paused = false,
  fallback,
}: MascotProps) {
  void _alt;
  void floating;
  const action = Object.prototype.hasOwnProperty.call(LEGACY_NAME_ACTIONS, name)
    ? LEGACY_NAME_ACTIONS[name as MascotName]
    : tomatoAction(name);
  return (
    <AnimatedTomato
      action={action}
      size={size}
      className={className}
      style={style}
      priority={priority}
      paused={paused}
      fallback={fallback ?? legacyArt(action)}
    />
  );
}
