# Tomato AI · Felt mascot set

Open `preview.html` after extracting the complete ZIP. The gallery contains 17 four-second loops with matching stills. The dashboard starts with the hand-on-head pose, then the tomato blinks, kicks and waves. The waiting animation keeps the quiet seated pose.

The dark backdrop belongs only to the preview. The app artwork is transparent, including around the fuzzy edges. Each action retains its previous filename, dimensions, timing and alpha support. The existing React components can load it directly.

## Paste into Antigravity

> Apply this felt mascot set to the current Tomato AI admin project. The motion integration was reported in commit 6d75a2e. Work on the current tree and preserve all local edits.
>
> 1. Extract the kit outside the repository. Compare the names of the 34 WebP files in the extracted `apps/admin/public/tomato-motion/` folder against the same folder in the existing checkout. Back up any locally changed art first. Copy only those 34 WebPs to the matching paths. Keep unrelated files intact. Do not ship the gallery, source renderer, GIF or preview video with the app.
> 2. Keep AnimatedTomato, TomatoScenes, login focus, the refund state machine, routing, pause, reduced motion, lazy loading, offscreen behavior and the existing bounded emergency fallback. The new WebPs replace the existing animated images and their still companions. Preserve their transparency. Keep the dashboard blue and the other current surfaces intact. Avoid adding a black rectangle, extra CSS movement, gloves, shoes or a second character.
> 3. Check the existing admin build and run its current UI and motion checks, including verify-ui.mjs and verify-motion-states.mjs, with the local services running. Use a fresh browser context so same-name assets cannot be served from a stale cache. Verify the served WebP bytes against the kit. If deployed static assets are cached indefinitely, use the project's asset revision mechanism when preparing a release.
> 4. Check sign-in, password focus and blur, overview, Playground streaming and refund states. Verify that the seated character's hand and both feet are visible, the new cream eyes have their triangular cutouts and all visible characters move. Check the nine pages at 360, 390, 768, 1024, 1440 and 1920 pixels. Test pause and reduced motion separately. Keep working through any failures you can fix.
> 5. Capture updated phone and desktop screenshots plus a short recording of the new mascot. Report the actual results and changed paths. Keep the existing backend and provider settings untouched.

## Action guide

| Use | Files, without the WebP extension |
| --- | --- |
| Seated dashboard and waiting | gateway, idle |
| Login and covered eyes | login, privacy |
| Prompt and refund flow | playground, thinking, refund, success, error |
| Admin tools | budget, cache, guardrails, routing, prompts, evals, traces, teams |

Each name also has a `-still.webp` file for pause, reduced motion and fallback. All visible movement is inside the animated WebP.

## What was verified separately

The asset audit in `checks/animation-audit.csv` lists decoded frame counts, sampled frame fingerprints, transparent corner checks, solid-pixel margins and loop metadata. `checks/SHA256SUMS` lists the intended bytes. The project itself needs its browser checks after installation.

## Optional rebuild

The source directory contains the procedural 3D character, pose animation, wool texture and renderer. Linux or WSL with Bash 5, GNU C++17, OpenMP and FFmpeg with libwebp_anim and libwebp can regenerate the images. No source build is required for installation. In a working copy of the extracted kit, run the following commands. Rendering replaces the kit's WebPs and writes about 1.5 GiB of intermediate data to the render directory.

```bash
cd source
bash cc
bash bake.sh
# Or render a specific pair
bash bake.sh gateway idle
```

The optional decoder audit requires the libwebpdemux.so.2 runtime.

```bash
g++ -O3 -std=c++17 check.cpp -o check -l:libwebpdemux.so.2
./check ../apps/admin/public/tomato-motion/*.webp
```
