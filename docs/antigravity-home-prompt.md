> Superseded: the static 3D PNG hero described in the original prompt has been replaced by the animated WebP Tomato Motion Kit integration. See `START_HERE.md` and `README.md` for the current mascot mapping and verification evidence.

# Antigravity prompt — rebuild the Tomato AI home screen around the new 3D hero

Copy everything inside the block below into Antigravity after saving the new 3D Tomato
render to `apps/admin/public/tomato-hero-3d.png`.

The current React component already reads that path and falls back to the bundled SVG
if the file is missing, so the prompt treats the image as a drop-in asset.

```text
You are rebuilding the Home ("Overview") screen of the Tomato AI gateway admin console in
`apps/admin/` (React 18 + TypeScript + Vite, plain CSS in `src/styles.css`, no Tailwind).
Keep all existing data wiring, routes, and other eight pages working.

ART ASSET
- The new 3D Tomato hero render is at `apps/admin/public/tomato-hero-3d.png`.
- It is a portrait/square PNG: the 3D Tomato character sits in the lower half, with clear
  sky-blue headroom above it reserved for the heading. Match the component's blue gradient
  (#8bdcff → #4cc0fa → #2aa7e6) to the image background; if the PNG already includes the
  blue background, set it edge-to-edge inside the hero and do not add a second gradient.
- Never crop the tomato's face or shoes. Keep `object-fit: contain`, bottom-anchored.
- Use `apps/admin/src/components/tomato-hero.tsx` (`TomatoHero`) as the single source of
  truth for the hero. Change its props only if necessary; keep the `HERO_ART_3D` path and
  the `MASCOTS.hero` onError fallback.
- Give the image a subtle 3D-feel idle animation (float + tiny rotateX/rotateY tilt, 6–8s
  ease-in-out loop) that pauses under `prefers-reduced-motion: reduce`. Do not use WebGL
  or heavy animation libraries.

HOME SCREEN STRUCTURE (desktop ≥ 1180px)
1. Hero (`.hero2`), full content width, ~380px tall, rounded 26px:
   - Left column: status eyebrow ("Simulated upstreams" / "Live gateway"), giant white
     display heading "TOMATO AI" (two lines, uppercase, Plus Jakarta Sans 800), one short
     subtitle, and three actions: Open playground (primary), View analytics, API keys.
   - Right column: the 3D Tomato artwork, bottom-anchored, with clear blue space above it
     for the heading. The heading must never overlap the mascot.
   - On screens ≤ 980px stack vertically: copy block on top, clear blue gap, mascot below,
     centered; no horizontal overflow at 360px or 390px.
2. KPI row (4 cards): Total requests, Settled spend (with budget progress), Cache hit rate
   (with progress), Gateway p95 latency (with p50 + TTFT p95). Neutral white cards, one
   colored icon tile each, tabular numerals.
3. Two-column row: Request traffic LineChart (real trace buckets, last 7 hours) + Platform
   status panel (providers, models, circuit breakers, routing policy, fallback rate, active
   keys, team budget progress).
4. Module grid (4 columns desktop, 2 tablet, 1 mobile) of 8 compact cards, each with a
   small mascot: Semantic cache, Guardrails, Evaluations, Prompt registry, Refund agent,
   Routing, Teams & keys, Gateway playground. Every card navigates with `data.navigate`.
5. Bottom two-column row: Recent activity (real traces, openTrace on click) + Spend by team
   bars from `metrics.spend_by_team`.
- Preserve loading skeletons and empty states when metrics/traces are absent.
- Keep the visual language calm: white cards, 1px #e5e5e5 borders, tomato accent used
  sparingly, rounded 16–20px cards, no full-bleed saturated backgrounds except the hero.
- Keep the existing topbar, rail, command palette, and all other eight pages untouched
  except for shared CSS fixes.

RESPONSIVE / OVERFLOW REQUIREMENTS
- No horizontal page scroll on any of the 9 pages at 360, 390, 768, 1024, 1440, 1920px.
- On ≤ 980px the topbar wraps and the search bar takes its own full-width row.
- On ≤ 720px the rail is a horizontal icon strip; the middle nav scrolls inside the rail
  (`min-width: 0; overflow-x: auto`) while brand and sign-out stay fixed — the document
  itself must not widen.
- Use `min-width: 0` on grid/flex children, `overflow-wrap: anywhere` for long IDs/emails,
  and wrap wide tables in `.table-wrap`.
- Keep focus-visible outlines and keyboard access on all clickable cards/buttons.

ENCODING
- All source files are UTF-8 without BOM. Never edit them through PowerShell 5.1
  Get-Content/Set-Content. If any mojibake appears (Ã, Â, â€), run
  `.venv/Scripts/python.exe scripts/fix_encoding.py` and confirm residual is 0.
- Use real characters directly: ₹, ·, —, …, ×, →.

VERIFY BEFORE FINISHING
1. `cd apps/admin && npm run build` → 0 TypeScript errors.
2. From repo root: `.venv/Scripts/python.exe scripts/fix_encoding.py` → residual 0.
3. With simulator (:8005) and edge (:8080) running and the new PNG in
   `apps/admin/public/tomato-hero-3d.png`:
   `cd apps/admin && node scripts/verify-ui.mjs`
   Expected summary: pagesChecked 9, consoleErrors 0, serverFailures 0,
   overflowingWidths [], overflowingPages [], mojibakeHits 0, paletteWorks true,
   apiHealthy true.
4. Inspect `artifacts/ui/desktop-overview.png` and `artifacts/ui/home-360.png`; the mascot
   must not cover the heading or buttons, and the 360px layout must stack cleanly.
5. Confirm the hero image actually loaded (no fallback SVG) at desktop and mobile widths.
```
