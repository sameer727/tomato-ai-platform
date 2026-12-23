// Browser verification for the Tomato AI console with animated 3D WebP mascots.
// Usage: node scripts/verify-ui.mjs [baseUrl]
// Writes screenshots to artifacts/ui/ and a JSON report to artifacts/ui/verify.json.
import { chromium } from "playwright";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { checkTomatoMotion } from "./check-tomato-motion.mjs";
import { verifyTomatoHero } from "./verify-tomato-hero.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../../..");
const outDir = resolve(root, "artifacts/ui");
const motionDir = resolve(outDir, "motion");
mkdirSync(outDir, { recursive: true });
mkdirSync(motionDir, { recursive: true });

const BASE = (process.argv[2] || "http://127.0.0.1:8080").replace(/\/$/, "");
const PASSWORD = process.env.ADMIN_PASSWORD || "tomato-admin-local";
const WIDTHS = [360, 390, 768, 1024, 1440, 1920];
const PAGES = [
  ["overview", "Home", "gateway"],
  ["playground", "Gateway Playground", "playground"],
  ["analytics", "Analytics", "traces"],
  ["teams", "Teams & API Keys", "teams"],
  ["routing", "Routing & Providers", "routing"],
  ["prompts", "Prompt Registry", "prompts"],
  ["evals", "Evaluations", "evals"],
  ["traces", "Traces", "traces"],
  ["refund", "Refund Agent", "refund"],
];
const PAGES_FILE = resolve(here, "ui-pages.json");
const EXPECTED_ACTIONS = [
  "gateway", "login", "privacy", "playground", "refund", "idle", "thinking",
  "success", "error", "budget", "cache", "routing", "guardrails", "prompts",
  "evals", "traces", "teams",
];

function countFrames(buf) {
  let count = 0;
  for (let i = 0; i + 4 <= buf.length; i++) {
    if (buf[i] === 0x41 && buf[i + 1] === 0x4e && buf[i + 2] === 0x4d && buf[i + 3] === 0x46) count++;
  }
  return count;
}

const report = {
  base: BASE,
  generatedAt: new Date().toISOString(),
  pages: [],
  widths: [],
  consoleErrors: [],
  failures: [],
  pageOverflows: [],
  mojibake: [],
  heroChecks: [],
  motionChecks: [],
  webpFrames: {},
};

for (const action of EXPECTED_ACTIONS) {
  try {
    const bytes = readFileSync(resolve(root, "apps/admin/public/tomato-motion", `${action}.webp`));
    report.webpFrames[action] = { frames: countFrames(bytes), bytes: bytes.length, animated: countFrames(bytes) > 1 };
  } catch (err) {
    report.webpFrames[action] = { frames: 0, bytes: 0, animated: false, error: String(err).slice(0, 120) };
  }
}

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 960 },
  deviceScaleFactor: 1,
  reducedMotion: "no-preference",
});
const page = await context.newPage();

page.on("console", (msg) => {
  if (msg.type() === "error") report.consoleErrors.push({ where: "boot", text: msg.text().slice(0, 400) });
});
page.on("pageerror", (err) => report.consoleErrors.push({ where: "pageerror", text: String(err).slice(0, 400) }));
page.on("response", (res) => {
  if (res.status() >= 500) report.failures.push({ url: res.url(), status: res.status() });
});

async function login(target, password = PASSWORD) {
  await target.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await target.fill("#admin-password", PASSWORD);
  await target.click('button[type="submit"]');
  await target.waitForSelector(".rail", { timeout: 20000 });
  await target.waitForTimeout(800);
}

// ── sign-in motion, password focus swap, login ───────────────────────────────
await page.emulateMedia({ reducedMotion: "no-preference" });
await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
await page.waitForSelector("#admin-password");
report.loginMotion = { toggleCount: await page.locator(".motion-toggle").count() };
report.loginMotion.welcome = await checkTomatoMotion(page, "login", { saveTo: resolve(motionDir, "check-login") });
await page.locator("#admin-password").focus();
await page.waitForSelector('[data-tomato="privacy"]', { timeout: 5000 });
report.loginMotion.passwordFocus = await checkTomatoMotion(page, "privacy", { saveTo: resolve(motionDir, "check-privacy") });
await page.locator("#admin-password").blur();
await page.waitForSelector('[data-tomato="login"]', { timeout: 5000 });
report.loginMotion.blur = await checkTomatoMotion(page, "login");
await page.screenshot({ path: resolve(motionDir, "desktop-login.png") });
await page.fill("#admin-password", PASSWORD);
await page.click('button[type="submit"]');
await page.waitForSelector(".rail", { timeout: 20000 });
await page.waitForTimeout(800);

// Token used for authenticated checks
const token = await page.evaluate(() => localStorage.getItem("tomato_admin_token"));

// ── page walk (desktop) ──────────────────────────────────────────────────────
for (const [id, label] of PAGES) {
  const before = report.consoleErrors.length;
  await page.click(`button[aria-label="${label}"]`).catch(() => {});
  await page.waitForTimeout(900);
  const shot = resolve(outDir, `desktop-${id}.png`);
  await page.screenshot({ path: shot, fullPage: id === "overview" });
  const heading = await page.locator("h1").first().textContent().catch(() => null);
  report.pages.push({ id, heading, screenshot: shot, newConsoleErrors: report.consoleErrors.length - before });
}

// ── responsive sweep: every page × every width + live frame-motion check ────
const MOJIBAKE = ["Ã", "Â", "â€", "ï»¿"];
for (const width of WIDTHS) {
  await page.setViewportSize({ width, height: width < 700 ? 844 : 1000 });
  await page.waitForTimeout(350);
  for (const [id, label, action] of PAGES) {
    await page.click(`button[aria-label="${label}"]`).catch(() => {});
    await page.waitForTimeout(350);
    const measured = await page.evaluate((markers) => {
      const el = document.documentElement;
      const text = document.body.innerText || "";
      const hits = markers.filter((m) => text.includes(m));
      return { scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, mojibake: hits };
    }, MOJIBAKE);
    const entry = {
      page: id,
      width,
      horizontalOverflow: measured.scrollWidth > measured.clientWidth + 2,
      scrollWidth: measured.scrollWidth,
      clientWidth: measured.clientWidth,
    };
    report.pageOverflows.push(entry);
    if (measured.mojibake.length) report.mojibake.push({ page: id, width, markers: measured.mojibake });

    try {
      await page.waitForSelector(`[data-tomato="${action}"]`, { timeout: 8000 });
      const motion = await checkTomatoMotion(page, action);
      const domAssets = await page.evaluate(() => [...document.querySelectorAll("[data-tomato] img")]
        .map((img) => ({ src: img.currentSrc || img.src, loaded: img.complete && img.naturalWidth > 0, playback: img.getAttribute("data-playback") })));
      const badFallback = domAssets.filter((a) => /\.(svg|png)(\?|$)/i.test(a.src));
      report.motionChecks.push({
        page: id, width, action, ok: true, changed: motion.changed,
        box: { width: Math.round(motion.width), height: Math.round(motion.height) },
        expected: motion.expected, badFallbackCount: badFallback.length, domMascots: domAssets.length,
      });
    } catch (err) {
      report.motionChecks.push({ page: id, width, action, ok: false, error: String(err).slice(0, 300) });
    }

    if (id === "overview") {
      try {
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.waitForTimeout(120);
        const hero = await verifyTomatoHero(page);
        report.heroChecks.push({ viewportWidth: width, ...hero, ok: true });
      } catch (err) {
        report.heroChecks.push({ viewportWidth: width, ok: false, error: String(err).slice(0, 300) });
      }
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.waitForTimeout(100);
      const shot = resolve(outDir, `home-${width}.png`);
      await page.screenshot({ path: shot, fullPage: true });
      report.widths.push({ width, screenshot: shot, ...entry });
    }
  }
}

// ── pause / resume, offscreen, hidden tab ────────────────────────────────────
await page.setViewportSize({ width: 1440, height: 960 });
await page.click('button[aria-label="Home"]').catch(() => {});
await page.waitForTimeout(500);
await page.evaluate(() => window.scrollTo(0, 0));
const policy = { toggleCount: await page.locator(".motion-toggle").count() };
const toggle = page.locator(".motion-toggle").first();
await toggle.click();
await page.waitForFunction(() => /gateway-still\.webp/.test(document.querySelector('[data-tomato="gateway"] img')?.currentSrc || ""), { timeout: 5000 });
policy.pause = await checkTomatoMotion(page, "gateway", { still: true });
await toggle.click();
await page.waitForFunction(() => /gateway\.webp/.test(document.querySelector('[data-tomato="gateway"] img')?.currentSrc || ""), { timeout: 5000 });
policy.resume = await checkTomatoMotion(page, "gateway");

await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight || document.body.scrollHeight));
await page.waitForFunction(() => /gateway-still\.webp/.test(document.querySelector('[data-tomato="gateway"] img')?.currentSrc || ""), { timeout: 6000 });
policy.offscreenStillSrc = await page.locator('[data-tomato="gateway"] img').first().getAttribute("src");
await page.evaluate(() => window.scrollTo(0, 0));
await page.waitForFunction(() => /gateway\.webp/.test(document.querySelector('[data-tomato="gateway"] img')?.currentSrc || ""), { timeout: 6000 });
policy.onscreenSrc = await page.locator('[data-tomato="gateway"] img').first().getAttribute("src");

await page.evaluate(() => {
  Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
  document.dispatchEvent(new Event("visibilitychange"));
});
await page.waitForFunction(() => /gateway-still\.webp/.test(document.querySelector('[data-tomato="gateway"] img')?.currentSrc || ""), { timeout: 5000 });
policy.hiddenStillSrc = await page.locator('[data-tomato="gateway"] img').first().getAttribute("src");
await page.evaluate(() => {
  Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
  document.dispatchEvent(new Event("visibilitychange"));
});
await page.waitForFunction(() => /gateway\.webp/.test(document.querySelector('[data-tomato="gateway"] img')?.currentSrc || ""), { timeout: 5000 });
policy.visibleSrc = await page.locator('[data-tomato="gateway"] img').first().getAttribute("src");
policy.ok = Boolean(policy.pause?.changed === false && policy.resume?.changed === true && policy.offscreenStillSrc?.includes("gateway-still.webp")
  && policy.onscreenSrc?.includes("gateway.webp") && policy.hiddenStillSrc?.includes("gateway-still.webp") && policy.visibleSrc?.includes("gateway.webp"));
report.motionPolicy = policy;

// ── command palette ──────────────────────────────────────────────────────────
await page.keyboard.press("Control+k");
await page.waitForTimeout(400);
report.paletteOpens = await page.locator(".palette").count() > 0;
await page.keyboard.type("teams");
await page.waitForTimeout(250);
report.paletteHasResults = await page.locator(".palette__item").count() > 0;
await page.keyboard.press("Escape");

// ── keyboard nav / focus ────────────────────────────────────────────────────
await page.keyboard.press("Tab");
report.focusVisible = await page.evaluate(() => {
  const el = document.activeElement;
  if (!el) return false;
  const s = getComputedStyle(el);
  return s.outlineStyle !== "none" || s.boxShadow !== "none";
});

// ── authenticated API cross-checks (data actually wired) ────────────────────
const apiCheck = await page.evaluate(async (t) => {
  const headers = { Authorization: `Bearer ${t}` };
  const out = {};
  for (const path of ["/api/admin/metrics", "/api/admin/teams", "/api/admin/prompts", "/api/admin/traces?limit=5"]) {
    const r = await fetch(path, { headers });
    out[path] = { status: r.status, ok: r.ok };
  }
  return out;
}, token);
report.api = apiCheck;

// ── reduced-motion context: stills, no toggle ───────────────────────────────
const reducedContext = await browser.newContext({ viewport: { width: 1440, height: 960 }, reducedMotion: "reduce" });
const reducedPage = await reducedContext.newPage();
await reducedPage.goto(`${BASE}/`, { waitUntil: "networkidle" });
await reducedPage.waitForSelector("#admin-password");
report.reducedMotion = {
  loginStill: await checkTomatoMotion(reducedPage, "login", { still: true }),
  toggleCount: await reducedPage.locator(".motion-toggle").count(),
};
await login(reducedPage);
await reducedPage.waitForSelector('[data-tomato="gateway"]');
report.reducedMotion.overviewStill = await checkTomatoMotion(reducedPage, "gateway", { still: true });
report.reducedMotion.ok = report.reducedMotion.toggleCount === 0 && !report.reducedMotion.loginStill.changed && !report.reducedMotion.overviewStill.changed;
await reducedContext.close();

// ── block only gateway.webp: still companion must render, bounded requests ──
const stillFallbackContext = await browser.newContext({ viewport: { width: 1440, height: 960 }, reducedMotion: "no-preference" });
const stillFallbackPage = await stillFallbackContext.newPage();
let blockedAnim = 0;
await stillFallbackPage.route("**/tomato-motion/gateway.webp", async (route) => {
  blockedAnim += 1;
  await route.fulfill({ status: 404, contentType: "text/plain", body: "blocked for still fallback test" });
});
await login(stillFallbackPage);
await stillFallbackPage.waitForFunction(() => {
  const img = document.querySelector('[data-tomato="gateway"] img');
  return img && img.complete && img.naturalWidth > 0 && /gateway-still\.webp/.test(img.currentSrc || img.src);
}, { timeout: 10000 });
await stillFallbackPage.waitForTimeout(1000);
const stillSrc = await stillFallbackPage.locator('[data-tomato="gateway"] img').first().getAttribute("src");
report.stillFallback = { ok: blockedAnim === 1 && /gateway-still\.webp/.test(stillSrc || ""), blockedRequests: blockedAnim, src: stillSrc };
await stillFallbackContext.close();

// ── block both WebPs: legacy SVG last resort, no request loop ───────────────
const legacyFallbackContext = await browser.newContext({ viewport: { width: 1440, height: 960 }, reducedMotion: "no-preference" });
const legacyFallbackPage = await legacyFallbackContext.newPage();
let blockedAnim2 = 0, blockedStill2 = 0;
await legacyFallbackPage.route("**/tomato-motion/gateway.webp", async (route) => {
  blockedAnim2 += 1;
  await route.fulfill({ status: 404, contentType: "text/plain", body: "blocked animation" });
});
await legacyFallbackPage.route("**/tomato-motion/gateway-still.webp", async (route) => {
  blockedStill2 += 1;
  await route.fulfill({ status: 404, contentType: "text/plain", body: "blocked still" });
});
await login(legacyFallbackPage);
await legacyFallbackPage.waitForFunction(() => {
  const img = document.querySelector('[data-tomato="gateway"] img');
  return img && img.complete && img.naturalWidth > 0 && /\.svg(\?|$)/.test(img.currentSrc || img.src);
}, { timeout: 10000 });
await legacyFallbackPage.waitForTimeout(1000);
const legacyFallback = await legacyFallbackPage.evaluate(() => {
  const img = document.querySelector('[data-tomato="gateway"] img');
  return { src: img?.getAttribute("src"), loaded: Boolean(img && img.complete && img.naturalWidth > 0) };
});
report.legacyFallback = {
  ok: legacyFallback.loaded && blockedAnim2 === 1 && blockedStill2 === 1,
  src: legacyFallback.src,
  blockedAnimRequests: blockedAnim2,
  blockedStillRequests: blockedStill2,
};
await legacyFallbackContext.close();

await browser.close();

report.summary = {
  pagesChecked: report.pages.length,
  consoleErrors: report.consoleErrors.length,
  serverFailures: report.failures.length,
  overflowChecks: report.pageOverflows.length,
  overflowingWidths: [...new Set(report.pageOverflows.filter((w) => w.horizontalOverflow).map((w) => w.width))],
  overflowingPages: report.pageOverflows.filter((w) => w.horizontalOverflow).map((w) => `${w.page}@${w.width}`),
  mojibakeHits: report.mojibake.length,
  motionChecksPassed: report.motionChecks.filter((m) => m.ok && m.changed).length,
  motionChecksFailed: report.motionChecks.filter((m) => !m.ok || !m.changed).length,
  webpAnimatedAssets: Object.values(report.webpFrames).filter((w) => w.animated).length,
  heroChecksPassed: report.heroChecks.filter((h) => h.ok).length,
  heroChecksFailed: report.heroChecks.filter((h) => !h.ok).length,
  loginMotionOk: Boolean(report.loginMotion.welcome?.changed && report.loginMotion.passwordFocus?.changed && report.loginMotion.blur?.changed),
  motionPolicyOk: Boolean(report.motionPolicy.ok),
  reducedMotionOk: Boolean(report.reducedMotion.ok),
  stillFallbackOk: Boolean(report.stillFallback.ok),
  legacyFallbackOk: Boolean(report.legacyFallback.ok),
  paletteWorks: report.paletteOpens && report.paletteHasResults,
  apiHealthy: Object.values(report.api).every((v) => v.ok),
};
writeFileSync(resolve(outDir, "verify.json"), JSON.stringify(report, null, 2));
writeFileSync(PAGES_FILE, JSON.stringify(PAGES.map(([id, label]) => [id, label])));
console.log(JSON.stringify(report.summary, null, 2));
if (report.consoleErrors.length) console.log("CONSOLE ERRORS:", JSON.stringify(report.consoleErrors.slice(0, 5), null, 2));
if (report.motionChecks.some((m) => !m.ok || !m.changed)) console.log("MOTION FAILURES:", JSON.stringify(report.motionChecks.filter((m) => !m.ok || !m.changed).slice(0, 8), null, 2));
