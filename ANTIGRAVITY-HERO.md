# Tomato AI · Final hero integration

Use the current nine-page admin app and its existing hero component. Keep the layout and encoding fixes. Merge only the supplied PNG and helper at their matching repository paths. Compare any existing files first and preserve newer work. Do not replace the Overview page. Do not install this image in a nested public directory.

1. Use the supplied asset at `apps/admin/public/tomato-hero-3d.png`. It is the original 1122 × 1402 blue portrait with a red tomato holding a yellow cube. Serve it at `/tomato-hero-3d.png`. Keep the SVG for load failures only.
2. Build the real frontend with its existing package manager. Launch the production build with the actual service routing. Load the Overview page in a clean authenticated Playwright browser context. Use the established test account and synthetic data.
3. Add the following import to `apps/admin/scripts/verify-ui.mjs` and call the helper on the Overview page at each existing width. For the ordinary image case, use the two lines below at the appropriate points in the script.

```js
import { verifyTomatoHero } from './verify-tomato-hero.mjs';
// After navigating to Overview and waiting for the dashboard to be ready
console.log('Hero check', await verifyTomatoHero(page));
```

If the component uses a CSS background, or different elements at different breakpoints, pass a second parameter with a unique selector for the element displaying the poster. Use the visible media element itself. A stable selector such as `[data-testid="overview-poster"]` works when attached to that element. A preloaded or hidden image does not establish that the correct poster is visible.

4. Rerun all 54 page/width checks and the six Overview hero checks. The helper validates the selected media URL, decoded dimensions, visibility and a separate same-origin fetch of the expected PNG. It checks the supplied original bytes, so a CDN that recompresses the file will be flagged for review.
5. Inspect the screenshots at 360, 390, 768 and 1440 px plus the other two widths. Check title headroom, crown, shoes, cube, panel spacing, CTA visibility, keyboard focus, and reduced motion. Avoid clipping on hover. Keep the desktop composition and stack the poster above the metrics when necessary.
6. In a separate fresh test context, intercept just the PNG and deliberately return a 404. Verify the existing SVG fallback appears without a broken image or an endless retry. Keep the intentional failure separate from the normal error-free sweep. Restore normal networking and confirm the PNG returns.
7. Report the real build result, normal sweep count, PNG checks, fallback result and screenshot locations. Continue with Compose and worker integration, then the 50-stream benchmark. Keep two-provider and two-model verification separate from UI results.

The helper is designed for the existing Playwright suite. It does not contain credentials, start a server or log in. The packaged check has not been run against the actual Windows app.
