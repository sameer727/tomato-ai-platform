# Tomato AI · Make every mascot move

Extract the entire archive first. Open `preview.html` to try all 17 loops offline. You can use the left and right arrow keys. If the operating system requests reduced motion, the gallery and React component show stills.

## Prompt for Antigravity

Work directly in the existing Tomato AI platform repository. Implement this animation pass end to end, run the actual app and verify it. Use the attached animation kit. Continue through integration, tests and visual corrections autonomously. Preserve the existing admin features and uncommitted work. Return a short evidence report when finished.

### 1. Inspect the current app and install the artwork

- Locate the actual checkout, previously at `C:\Users\Lenovo\Tomato AI platform`. Inspect the working tree, package scripts, React version, route names, shared shell, admin login, mascot component, empty states, Overview, Playground, Refund and current browser checks. Work from the current files. The previous report describes a static hero.
- Search all of `apps/admin` for mascot imports, `tomato-hero-3d.png`, `<Mascot`, `<TomatoHero`, `<img`, CSS background images, inline SVG mascots, `floating` and conditional fallbacks. List each visible mascot placement and the animation it should use. Include all nine pages, the signed-out screen, dialogs, illustrations and placeholders. Keep ordinary icons, logos, charts and unrelated images intact.
- Copy the kit's `apps/admin/public/tomato-motion/` directory with all 34 WebPs intact. Merge `src/components/AnimatedTomato.tsx`, `src/components/TomatoScenes.tsx` and `scripts/check-tomato-motion.mjs` from the kit's admin directory into the matching project paths. Check for name conflicts before copying. Leave `renderer/`, `checks/` and `preview.html` outside the production bundle.
- The WebPs are ready to use. They contain transparent, pre-rendered 3D motion. Use a normal image element with the original bytes. Bypass optimizers that flatten animation or return a first-frame thumbnail. For a subpath deployment, set `assetBase` to the actual public directory URL. Check that the server returns WebP bytes, including behind the edge proxy.
- Merge the supplied `Mascot` bridge into the existing shared component. Preserve existing props, named exports and custom classes. Map every existing actual name explicitly, including any names absent from the aliases. The old `floating` prop may remain for callers but should have no effect. Check for accidental unknown-name fallbacks to `idle`. Keep legacy art only as an emergency fallback if both WebPs fail.

### 2. Replace the four screenshot placements

| Surface | Implementation and behavior |
| --- | --- |
| Sign-in poster | Replace the flat, raised-arm SVG with `LoginTomato`. On entry the character waves, turns, blinks and jumps. While the password field is focused its hands cover its eyes. On blur it returns to waving. Pass only the focus boolean. Keep the field, submit and auth logic intact. |
| Overview | In the existing `tomato-hero.tsx` and Overview, use `GatewayTomato` for the big blue poster. The shoes march while the character tracks, tosses and catches the gold cube. Keep the existing editable text, actions, metrics and blue surface. Remove the old PNG layer, any line crossing the mouth, filters, negative bottom offsets and rectangular overlays. |
| Playground | Replace the small sad sticker under “Nothing sent yet” with `PlaygroundTomato` in the empty state. Make it large enough to read the juggling movement. Show the thinking action while waiting or streaming. Put the smaller response mascot beside the status outside the text stream. Keep tab switching, cancel, response, JSON, usage, routing and trace controls working. |
| Refund agent | Use `RefundTomato` in the empty state and keep one smaller instance visible by the conversation title once messages arrive. The headset character speaks and gestures. Tie its state to the current turn. Keep it outside the message scroller. Leave room for the full “No chaos” label, composer, receipt, confirmation and trace buttons. |

Use these patterns inside the appropriate existing components. Merge with the current handlers and types.

```tsx
import { useState } from "react"
import { TomatoMotionToggle } from "../components/AnimatedTomato"
import { LoginTomato, GatewayTomato, PlaygroundTomato, RefundTomato } from "../components/TomatoScenes"

// Sign-in component
const [passwordFocused, setPasswordFocused] = useState(false)
// Attach these to the existing password input, preserving its other props.
// onFocus={() => setPasswordFocused(true)}
// onBlur={() => setPasswordFocused(false)}
<LoginTomato passwordFocused={passwordFocused} />

// Dashboard illustration slot
<GatewayTomato />

// Playground. Derive this state from the current request.
<PlaygroundTomato state={playgroundState} />

// Refund conversation heading or empty state
<RefundTomato state={refundState} size={hasMessages ? 72 : 168} />

// One visible, accessible toggle per shell, including the login screen
<TomatoMotionToggle className="motion-toggle" />
```

Use `empty`, `waiting`, `streaming`, `complete` and `error` for the Playground. Do not restart the animation at each token. Keep the image mounted and change its action only when the state changes. Reserve the correct space before a request arrives.

Use `ready`, `checking`, `confirming`, `needs_confirmation`, `new_refund`, `already_refunded`, `review` and `error` for the refund agent. Trigger the success jump only after a confirmed new refund. A replay, a previous receipt, an eligibility check or free-form assistant text is insufficient. In the screenshot the tool result already says `already_refunded`. That should show the normal headset character and clearly indicate that no new refund occurred. Keep the receipt details available without dumping raw JSON into the speech bubble. Derive the amount and order from verified current-turn fields. A subsequent “hi” must not celebrate the old receipt. Preserve existing idempotency, explicit confirmation, tool visibility, customer separation and traces. Interaction with artwork must never submit a form or trigger a tool call.

### 3. Animate the rest of the platform

Use `<AnimatedTomato action="budget" size={112} />` or the mapped shared wrapper. Assign the correct loop to each current feature illustration. A card can contain a mascot and an ordinary control icon. Keep the latter static.

| Action | Use |
| --- | --- |
| `budget` | Rupee coin on budget and spend cards |
| `cache` | Moving layers for semantic cache |
| `routing` | Route arrow for fallback and policy choices |
| `guardrails` | Shield for protection and PII rules |
| `prompts` | Changing lines on the prompt registry clipboard |
| `evals` | Animated bar chart on eval jobs |
| `traces` | Linked events on traces and observability |
| `teams` | Group of users for teams and access |
| `idle` | Waiting for a choice or confirmation |
| `thinking` | Pending request or tool step |
| `success` | Confirmed successful action |
| `error` | A failed action with a useful text message |

### 4. Keep the movement visible and the page stable

- In normal motion mode all visible mascots play automatically and loop without hover or a click. The animated image itself supplies the movement. Remove old bob, rotate, float, parallax, hover scale, shimmer and tilt rules from the artwork and its parents. Avoid a second painted tomato underneath.
- Let the new component reserve its aspect ratio. Use a nonanimated grid or flex cell for placement. Start with a 380–540 px wide overview figure, 400–590 px login figure, 150–200 px empty state and 72–124 px cards. Adapt to the measured available width and height. Keep the whole toss arc, leaves, gloves, shoes and ground shadow visible. Do not use cover cropping.
- At narrow widths stack the figure and content, shrink the figure with the available space and keep the sign-in controls accessible. Use the current mobile navigation and overflow rules. No horizontal page scroll, tiny unreadable stickers, hidden controls, overlap or whitespace from the previous portrait PNG.
- Use `priority` for the main poster. Other artwork observes viewport visibility. Preload only the active screen's essential art if needed. Avoid preloading all animations. Preserve the shared pause control, reduced-motion handling, offscreen and hidden-tab handling. The supplied pause switches to a still image. Restore moving art when appropriate. Keep textual status available to assistive technology.
- The optional `fallback` prop accepts the existing SVG as a last resort. Never use a still as the normal visible source when motion is enabled. Keep failures bounded. If both resources fail the UI and controls must remain usable.
- Preserve the current gateway, routing, authentication, key handling, provider disclosure, eval hooks, budgets, request bodies and streaming semantics. Do not create fake dashboard metrics or add external animation services.

### 5. Prove it moves in the real app

1. Run the admin project's typecheck and production build. Use its lockfile and package manager. Start the existing local stack in simulator mode. Keep real credentials out of evidence.
2. Update the old `verify-tomato-hero.mjs` expectation that specifically requires `tomato-hero-3d.png`. Maintain all layout and fallback checks. Import `checkTomatoMotion` from the included helper in the existing Playwright harness. Run the normal animation test using `reducedMotion: "no-preference"` on a foreground page. The helper samples three pictures with animations enabled and verifies a stable box and changing pixels. Use a plain static background in the sampled area.
3. Check all nine current pages at 360, 390, 768, 1024, 1440 and 1920 px. Also check sign-in, including focus and blur. Verify every expected action resolves to an animated asset with more than one frame, without PNG or SVG fallback in the normal run. Check no clipping or overflow, console errors, unexpected failures, corrupted characters or broken buttons.
4. Exercise actual state transitions using the simulator. Capture the Playground before sending, while streaming and after completion. Test the refund confirmation path, already-refunded path, follow-up greeting and failure path. Use a controlled pending response to make transient states observable if necessary. Keep the same actual action logic.
5. In separate contexts test user pause and resume, OS reduced motion, offscreen and hidden tabs. Block only `**/tomato-motion/gateway.webp` and verify `gateway-still.webp` renders. Then block both to check the last resort and ensure no request loop. Separate intentionally induced errors from normal console results.
6. Record a short walkthrough showing a full cube toss, welcome wave, hands covering eyes, juggling and headset gestures. Save video plus desktop and phone screenshots under `artifacts/ui/motion/`. Recheck at least one full four-second loop after the last visual change. Fix defects and rerun affected checks.

```js
// In the actual Playwright harness, after navigating and waiting for page readiness
import { checkTomatoMotion } from "./check-tomato-motion.mjs"
await page.emulateMedia({ reducedMotion: "no-preference" })
await checkTomatoMotion(page, "gateway")
await page.emulateMedia({ reducedMotion: "reduce" })
await checkTomatoMotion(page, "gateway", { still: true })
await page.emulateMedia({ reducedMotion: "no-preference" })
```

Report changed paths, the mapping of old artwork to actions, actual build and browser results, video location, any remaining static mascot placements and any unverified steps. A passing build alone cannot prove motion. Keep this work local unless publication is explicitly requested.

## Package contents and verification scope

- `preview.html` is a standalone local gallery. Keep its relative folder structure intact.
- `apps/admin/public/tomato-motion/` contains 17 infinite, transparent WebP loops plus 17 still companions. The two large loops have 120 frames, six medium loops have 100 and nine compact loops have 80. Each runs for approximately four seconds.
- `apps/admin/src/components/` contains the animation component, optional compatibility bridge, pause control and scene mappings. They use the React 18 hooks API and no animation runtime.
- `checks/animation-audit.csv` contains the supplied assets' decoded frame counts, sampled pixel hash counts, timings, clear corner checks and minimum solid-pixel margins. `checks/component.cjs` runs isolated component checks using Node, React 18, react-test-renderer 18 and esbuild. Run it with those modules available on the Node module path.
- The kit was checked in isolation. Its Playwright helper is for the integrated app. The gallery and accompanying video are animation previews, separate from any evidence of the running console.
- `renderer/` contains the original 3D scene, renderer and export code. No compilation is required to use the WebPs. Optional rebuild instructions are in `renderer/README.md`.
