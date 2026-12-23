import { AnimatedTomato } from "./AnimatedTomato";
import type { AnimatedTomatoProps, TomatoAction } from "./AnimatedTomato";

type ArtProps = Omit<AnimatedTomatoProps, "action">;
export function LoginTomato({ passwordFocused, ...props }: ArtProps & { passwordFocused: boolean }) {
  return <AnimatedTomato size="100%" priority {...props} action={passwordFocused ? "privacy" : "login"} />;
}

export function GatewayTomato(props: ArtProps) {
  return <AnimatedTomato size="100%" priority {...props} action="gateway" />;
}

export type PlaygroundState = "empty" | "waiting" | "streaming" | "complete" | "error";
const playgroundActions: Record<PlaygroundState, TomatoAction> = {
  empty: "playground", waiting: "thinking", streaming: "thinking", complete: "success", error: "error",
};
export function PlaygroundTomato({ state, ...props }: ArtProps & { state: PlaygroundState }) {
  return <AnimatedTomato size={state === "empty" ? 184 : 60} {...props} action={playgroundActions[state]} />;
}

export type RefundState = "ready" | "checking" | "confirming" | "needs_confirmation" |
  "new_refund" | "already_refunded" | "review" | "error";
const refundActions: Record<RefundState, TomatoAction> = {
  ready: "refund", checking: "thinking", confirming: "thinking", needs_confirmation: "idle",
  new_refund: "success", already_refunded: "refund", review: "idle", error: "error",
};
/** Callers derive state from this turn's structured result. This view cannot initiate a refund. */
export function RefundTomato({ state, ...props }: ArtProps & { state: RefundState }) {
  return <AnimatedTomato size={92} {...props} action={refundActions[state]} />;
}
