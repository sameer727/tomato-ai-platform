/** Dashboard hero with a drop-in slot for the 3D Tomato artwork.
 *
 * Drop the new render at `apps/admin/public/tomato-hero-3d.png` (portrait or square
 * works best, character centred toward the bottom with clear blue headroom above it).
 * Until that file exists the bundled SVG mascot is shown, so builds never break.
 * Set VITE_TOMATO_HERO to point at a different file if the name changes.
 */
import { useState } from "react";
import { ArrowRight, KeyRound, Sparkles } from "lucide-react";
import { MASCOTS } from "../mascots";

export const HERO_ART_3D =
  (import.meta.env.VITE_TOMATO_HERO as string | undefined) || "/tomato-hero-3d.png";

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
  const [src, setSrc] = useState(HERO_ART_3D);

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
        <img
          src={src}
          alt="3D Tomato mascot"
          draggable={false}
          onError={() => {
            if (src !== MASCOTS.hero) setSrc(MASCOTS.hero);
          }}
        />
      </div>
    </section>
  );
}
