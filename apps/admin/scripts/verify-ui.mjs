// Browser verification for the Tomato AI console.
// Usage: node scripts/verify-ui.mjs [baseUrl]
// Writes screenshots to artifacts/ui/ and a JSON report to artifacts/ui/verify.json.
import { chromium } from "playwright";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { verifyTomatoHero } from "./verify-tomato-hero.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../../..");
const outDir = resolve(root, "artifacts/ui");
mkdirSync(outDir, { recursive: true });

const BASE = (process.argv[2] || "http://127.0.0.1:8080").replace(/\/$/, "");
const PASSWORD = process.env.ADMIN_PASSWORD || "tomato-admin-local";
const WIDTHS = [360, 390, 768, 1024, 1440, 1920];
const PAGES = [
  ["overview", "Home"],
  ["playground", "Gateway Playground"],
  ["analytics", "Analytics"],
  ["teams", "Teams & API Keys"],
  ["routing", "Routing & Providers"],
  ["prompts", "Prompt Registry"],
  ["evals", "Evaluations"],
  ["traces", "Traces"],
  ["refund", "Refund Agent"],
];
const PAGES_FILE = resolve(here, "ui-pages.json");

const report = { base: BASE, generatedAt: new Date().toISOString(), pages: [], widths: [], consoleErrors: [], failures: [] };

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, deviceScaleFactor: 1 });
const page = await context.newPage();

page.on("console", (msg) => {
  if (msg.type() === "error") report.consoleErrors.push({ where: "boot", text: msg.text().slice(0, 400) });
});
page.on("pageerror", (err) => report.consoleErrors.push({ where: "pageerror", text: String(err).slice(0, 400) }));
page.on("response", (res) => {
  if (res.status() >= 500) report.failures.push({ url: res.url(), status: res.status() });
});

// ── login ────────────────────────────────────────────────────────────────────
await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
await page.fill("#admin-password", PASSWORD);
await page.click('button[type="submit"]');
await page.waitForSelector(".rail", { timeout: 20000 });
await page.waitForTimeout(800);

// Token used for authenticated checks
const token = await page.evaluate(() => localStorage.getItem("tomato_admin_token"));

// ── page walk (desktop) ──────────────────────────────────────────────────────
for (const [id, label] of PAGES) {
  const before = report.consoleErrors.length;
  await page.goto(`${BASE}/#${id}`, { waitUntil: "domcontentloaded" }).catch(() => {});
  // The app keeps page in React state/localStorage; click nav instead of relying on hash.
  await page.click(`button[aria-label="${label}"]`).catch(() => {});
  await page.waitForTimeout(900);
  const shot = resolve(outDir, `desktop-${id}.png`);
  await page.screenshot({ path: shot, fullPage: id === "overview" });
  const heading = await page.locator("h1").first().textContent().catch(() => null);
  report.pages.push({ id, heading, screenshot: shot, newConsoleErrors: report.consoleErrors.length - before });
}

// ── responsive sweep: every page × every width ──────────────────────────────
// Also scans rendered text for mojibake markers left by Windows-1252 re-encoding.
report.pageOverflows = [];
report.mojibake = [];
report.heroChecks = [];
const MOJIBAKE = ["Ã", "Â", "â€", "ï»¿"];
for (const width of WIDTHS) {
  await page.setViewportSize({ width, height: width < 700 ? 844 : 1000 });
  await page.waitForTimeout(350);
  for (const [id, label] of PAGES) {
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
    if (id === "overview") {
      try {
        const hero = await verifyTomatoHero(page);
        report.heroChecks.push({ viewportWidth: width, ...hero, ok: true });
      } catch (err) {
        report.heroChecks.push({ viewportWidth: width, ok: false, error: String(err).slice(0, 300) });
      }
      const shot = resolve(outDir, `home-${width}.png`);
      await page.screenshot({ path: shot, fullPage: true });
      report.widths.push({ width, screenshot: shot, ...entry });
    }
  }
}
// Leave the browser on the home page for the mascot/palette probes below.
await page.setViewportSize({ width: 1440, height: 960 });
await page.click('button[aria-label="Home"]').catch(() => {});
await page.waitForTimeout(500);

// ── mascot assets ───────────────────────────────────────────────────────────
const mascotProbe = await page.evaluate(async () => {
  const names = ["hero", "gateway", "routing", "budget", "cache", "security", "evaluation", "prompt", "refund", "success", "error", "empty", "loading"];
  const results = [];
  for (const n of names) {
    const img = [...document.querySelectorAll("img")].find((i) => i.currentSrc.includes(n) || i.src.includes(n));
    results.push({ name: n, renderedOnPage: Boolean(img), loaded: img ? img.complete && img.naturalWidth > 0 : null });
  }
  return results;
});
report.mascots = mascotProbe;

// ── command palette ────────────────────────────────────────────────────────
await page.setViewportSize({ width: 1440, height: 960 });
await page.keyboard.press("Control+k");
await page.waitForTimeout(400);
report.paletteOpens = await page.locator(".palette").count() > 0;
await page.keyboard.type("teams");
await page.waitForTimeout(250);
report.paletteHasResults = (await page.locator(".palette__item").count()) > 0;
await page.keyboard.press("Escape");

// ── keyboard nav / focus ───────────────────────────────────────────────────
await page.keyboard.press("Tab");
report.focusVisible = await page.evaluate(() => {
  const el = document.activeElement;
  if (!el) return false;
  const s = getComputedStyle(el);
  return s.outlineStyle !== "none" || s.boxShadow !== "none";
});

// ── authenticated API cross-checks (data actually wired) ───────────────────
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

// ── intentional PNG failure: SVG fallback must render, no endless retry ─────
const fallbackContext = await browser.newContext({ viewport: { width: 1440, height: 960 } });
const fallbackPage = await fallbackContext.newPage();
let fallbackRequests = 0;
await fallbackPage.route("**/tomato-hero-3d.png", async (route) => {
  fallbackRequests += 1;
  await route.fulfill({ status: 404, contentType: "text/plain", body: "blocked for fallback test" });
});
await fallbackPage.goto(`${BASE}/`, { waitUntil: "networkidle" });
await fallbackPage.fill("#admin-password", PASSWORD);
await fallbackPage.click('button[type="submit"]');
await fallbackPage.waitForSelector(".rail", { timeout: 20000 });
const fallbackOk = await fallbackPage
  .waitForFunction(() => {
    const img = document.querySelector('img[alt="3D Tomato mascot"]');
    if (!img) return false;
    return img.complete && img.naturalWidth > 0 && /tomato-hero/.test(img.currentSrc || img.src) && !/tomato-hero-3d\.png/.test(img.currentSrc || img.src);
  }, { timeout: 10000 })
  .then(() => true)
  .catch(() => false);
const fallbackSrc = await fallbackPage.locator('img[alt="3D Tomato mascot"]').getAttribute("src").catch(() => null);
report.heroFallback = { ok: fallbackOk, src: fallbackSrc, blockedRequests: fallbackRequests };
await fallbackContext.close();
await browser.close();

report.summary = {
  pagesChecked: report.pages.length,
  consoleErrors: report.consoleErrors.length,
  serverFailures: report.failures.length,
  overflowChecks: report.pageOverflows.length,
  overflowingWidths: [...new Set(report.pageOverflows.filter((w) => w.horizontalOverflow).map((w) => w.width))],
  overflowingPages: report.pageOverflows.filter((w) => w.horizontalOverflow).map((w) => `${w.page}@${w.width}`),
  mojibakeHits: report.mojibake.length,
  heroChecksPassed: report.heroChecks.filter((h) => h.ok).length,
  heroFallbackOk: report.heroFallback.ok,
  paletteWorks: report.paletteOpens && report.paletteHasResults,
  apiHealthy: Object.values(report.api).every((v) => v.ok),
};
writeFileSync(resolve(outDir, "verify.json"), JSON.stringify(report, null, 2));
writeFileSync(PAGES_FILE, JSON.stringify(PAGES));
console.log(JSON.stringify(report.summary, null, 2));
if (report.consoleErrors.length) console.log("CONSOLE ERRORS:", JSON.stringify(report.consoleErrors.slice(0, 5), null, 2));
