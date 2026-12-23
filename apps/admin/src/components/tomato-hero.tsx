/** Dashboard hero with the supplied animated 3D GatewayTomato loop.
 *
 * The character is a transparent animated WebP that always plays automatically (unless
 * the operator pauses motion or the OS requests reduced motion). No static PNG layer,
 * filters, negative bottom offsets or rectangular overlays are used. The original SVG
 * SVG artwork is passed only as a last-resort fallback if both WebP files fail.
 */
import { ArrowRight, KeyRound, Sparkles } from "lucide-react";
import { GatewayTomato } from "./TomatoScenes";
import { legacyArt } from "../mascots";

export function TomatoHero({
  live,
  teamLabel,
  onPlayground,
  onAnalytics,
  onTeams,
}: {
  live: boolean;
  teamLabel?: string;
  onPlayground: () => void;
  onAnalytics: () => void;
  onTeams: () => void;
}) {
  return (
    <section className="hero2" aria-label="Platform summary">
      <div className="hero2__copy">
        <span className="hero2__eyebrow">
          <Sparkles size={13} aria-hidden />
          {live ? "Live gateway" : "Simulated upstreams"}
        </span>
        <h1 className="hero2__title">
          <span>Tomato</span>
          <span>AI</span>
        </h1>
        <p className="hero2__sub">
          One gateway for every model — routing, ₹ budgets, semantic cache, guardrails,
          evaluations and the refund agent{teamLabel ? `, scoped to ${teamLabel}` : ""}.
        </p>
        <div className="hero2__actions">
          <button className="btn btn--primary" onClick={onPlayground}>
            Open playground <ArrowRight size={15} aria-hidden />
          </button>
          <button className="btn btn--light" onClick={onAnalytics}>View analytics</button>
          <button className="btn btn--glass" onClick={onTeams}>
            <KeyRound size={15} aria-hidden /> API keys
          </button>
        </div>
      </div>
      <div className="hero2__art">
        <div className="hero2__art-frame">
          <GatewayTomato fallback={legacyArt("gateway")} />
        </div>
      </div>
    </section>
  );
}
