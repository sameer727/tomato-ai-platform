// State-transition, screenshot and walkthrough-video verification for animated mascots.
// Precondition for the refund confirmation path: run
//   .venv/Scripts/python.exe -m scripts.ops reset-orders
// against the local synthetic database before running this script.
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { copyFileSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { checkTomatoMotion } from "./check-tomato-motion.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../../..");
const motionDir = resolve(root, "artifacts/ui/motion");
mkdirSync(motionDir, { recursive: true });
const BASE = (process.argv[2] || "http://127.0.0.1:8080").replace(/\/$/, "");
const PASSWORD = process.env.ADMIN_PASSWORD || "tomato-admin-local";

let controlledWindow = false;
const report = { base: BASE, generatedAt: new Date().toISOString(), screenshots: [], states: {}, errors: [], controlledErrors: [] };
const shot = async (page, name) => {
  const path = resolve(motionDir, `${name}.png`);
  await page.screenshot({ path, fullPage: false });
  report.screenshots.push(path);
};

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 960 },
  reducedMotion: "no-preference",
  recordVideo: { dir: resolve(motionDir, "_video"), size: { width: 1440, height: 960 } },
});
const page = await context.newPage();
page.on("pageerror", (err) => { (controlledWindow ? report.controlledErrors : report.errors).push(String(err).slice(0, 300)); });
page.on("console", (msg) => { if (msg.type() === "error") (controlledWindow ? report.controlledErrors : report.errors).push(msg.text().slice(0, 300)); });

// 1. Sign-in welcome wave, password focus hands-over-eyes, blur, toggle.
await page.emulateMedia({ reducedMotion: "no-preference" });
await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
await page.waitForSelector("#admin-password");
await page.waitForTimeout(4200);
await shot(page, "desktop-login");
await page.locator("#admin-password").focus();
await page.waitForSelector('[data-tomato="privacy"]');
await page.waitForTimeout(1400);
await shot(page, "desktop-login-privacy");
await page.locator("#admin-password").blur();
await page.waitForSelector('[data-tomato="login"]');
await page.fill("#admin-password", PASSWORD);
await page.click('button[type="submit"]');
await page.waitForSelector(".rail", { timeout: 20000 });

// 2. Overview full gateway cube toss + screenshots.
await page.waitForSelector('[data-tomato="gateway"]');
await page.waitForTimeout(4200);
await shot(page, "desktop-overview");
report.states.gatewayMotion = await checkTomatoMotion(page, "gateway", { saveTo: resolve(motionDir, "gateway") });

// 3. Playground: empty juggling, controlled waiting/streaming, complete, error.
await page.click('button[aria-label="Gateway Playground"]');
await page.waitForSelector('[data-playground-state="empty"]');
await page.waitForSelector('[data-tomato="playground"]');
await page.waitForTimeout(4200);
await shot(page, "desktop-playground-empty");
report.states.playgroundEmpty = await checkTomatoMotion(page, "playground");

const key = await page.evaluate(async () => {
  const res = await fetch("/api/eval/team", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rpm: 200, budget_inr: 500 }),
  });
  if (!res.ok) throw new Error("Could not mint a synthetic playground key");
  return (await res.json()).api_key;
});
await page.locator('input[placeholder="tmt_…"]').fill(key);
await page.locator("textarea").first().fill("Give one short tip for a support agent.");

let chatMode = "delay";
await page.route("**/v1/chat/completions", async (route) => {
  if (chatMode === "error") {
    await route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ error: { message: "Controlled playground failure.", code: "simulated_failure" } }),
    });
    return;
  }
  const headers = {
    ...route.request().headers(),
    "x-sim-delay-ms": "1600",
    "x-sim-chunk-delay-ms": "160",
  };
  await route.continue({ headers });
});

await page.getByRole("button", { name: /Send request/ }).click();
await page.waitForSelector('[data-playground-state="waiting"]', { timeout: 5000 });
assert.ok(await page.locator('[data-tomato="thinking"]').count() > 0, "thinking mascot missing while waiting");
await shot(page, "desktop-playground-waiting");
await page.waitForSelector('[data-playground-state="streaming"]', { timeout: 10000 });
assert.ok(await page.locator('[data-tomato="thinking"]').count() > 0, "thinking mascot missing while streaming");
await shot(page, "desktop-playground-streaming");
await page.waitForSelector('[data-playground-state="complete"]', { timeout: 20000 });
await page.waitForSelector('[data-tomato="success"]');
await page.waitForTimeout(900);
await shot(page, "desktop-playground-complete");
report.states.playgroundComplete = await checkTomatoMotion(page, "success");

chatMode = "error";
controlledWindow = true;
await page.getByRole("button", { name: /Send request/ }).click();
await page.waitForSelector('[data-playground-state="error"]', { timeout: 10000 });
await page.waitForSelector('[data-tomato="error"]');
await page.waitForTimeout(700);
await shot(page, "desktop-playground-error");
report.states.playgroundError = await checkTomatoMotion(page, "error");
await page.unroute("**/v1/chat/completions");
controlledWindow = false;

// 4. Refund: empty headset, confirmation path, already-refunded, greeting, review, failure.
await page.click('button[aria-label="Refund Agent"]');
await page.waitForSelector('[data-refund-state="ready"]');
await page.waitForSelector('[data-tomato="refund"]');
await page.waitForTimeout(4200);
await shot(page, "desktop-refund-empty");
report.states.refundEmpty = await checkTomatoMotion(page, "refund");

await page.getByRole("button", { name: /^Send$/ }).click();
const sawChecking = await page.waitForSelector('[data-refund-state="checking"]', { timeout: 1500 }).then(() => true).catch(() => false);
await page.waitForSelector('[data-refund-state="needs_confirmation"]', { timeout: 15000 });
await page.waitForSelector('[data-tomato="idle"]');
await page.waitForTimeout(900);
await shot(page, "desktop-refund-confirm");
report.states.refundNeedsConfirmation = await checkTomatoMotion(page, "idle");
const confirmBtn = page.getByRole("button", { name: /Confirm refund/ });
assert.ok(await confirmBtn.isVisible(), "Confirm refund button missing");
await page.route("**/api/agent/sessions/*/confirm", async (route) => {
  await new Promise((r) => setTimeout(r, 700));
  await route.continue();
});
await confirmBtn.click();
const sawConfirming = await page.waitForSelector('[data-refund-state="confirming"]', { timeout: 1200 }).then(() => true).catch(() => false);
await page.waitForSelector('[data-refund-state="new_refund"]', { timeout: 15000 });
await page.unroute("**/api/agent/sessions/*/confirm");
await page.waitForSelector('[data-tomato="success"]');
await page.waitForTimeout(1000);
await shot(page, "desktop-refund-success");
report.states.refundNewRefund = await checkTomatoMotion(page, "success");
const successText = await page.locator(".key-reveal").innerText();
assert.match(successText, /RCPT-TM-1042-/);
assert.match(successText, /349/);

// Follow-up greeting in the same session must not celebrate the old receipt.
const composer = page.locator('textarea[aria-label="Refund request"]');
await composer.fill("hi");
await page.getByRole("button", { name: /^Send$/ }).click();
await page.waitForTimeout(1600);
const greetingState = await page.locator("[data-refund-state]").first().getAttribute("data-refund-state");
assert.notEqual(greetingState, "new_refund", "Follow-up greeting must not celebrate an old receipt");
assert.equal(await page.locator(".key-reveal").count(), 0, "Old receipt must not persist into a new turn");
await shot(page, "desktop-refund-greeting");
report.states.greetingState = greetingState;

// Fresh refund mount -> already-refunded path.
await page.click('button[aria-label="Home"]');
await page.click('button[aria-label="Refund Agent"]');
await page.waitForSelector('[data-refund-state="ready"]');
await page.getByRole("button", { name: /^Send$/ }).click();
await page.waitForSelector('[data-refund-state="already_refunded"]', { timeout: 15000 });
await page.waitForTimeout(900);
await shot(page, "desktop-refund-already");
report.states.refundAlready = await checkTomatoMotion(page, "refund");
const bubblesText = await page.locator(".bubble--agent").allInnerTexts();
assert.ok(bubblesText.some((t) => /already refunded/i.test(t)), "Already-refunded explanation missing");
assert.ok(bubblesText.every((t) => !/{"(?:eligible|reason|receipt_code)"/.test(t)), "Raw JSON leaked into speech bubble");

// Review path on a fresh mount with TM-1043.
await page.click('button[aria-label="Home"]');
await page.click('button[aria-label="Refund Agent"]');
await page.waitForSelector('[data-refund-state="ready"]');
await page.locator(".palette__item", { hasText: "TM-1043" }).click();
await page.getByRole("button", { name: /^Send$/ }).click();
await page.waitForSelector('[data-refund-state="review"]', { timeout: 15000 });
await page.waitForTimeout(900);
await shot(page, "desktop-refund-review");
report.states.refundReview = await checkTomatoMotion(page, "idle");

// Controlled failure path (same actual send handler).
await page.route("**/api/agent/sessions/*/messages", async (route) => {
  await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: { message: "Controlled agent failure." } }) });
});
controlledWindow = true;
await composer.fill("Test the failure state.");
await page.getByRole("button", { name: /^Send$/ }).click();
await page.waitForSelector('[data-refund-state="error"]', { timeout: 8000 });
await page.waitForSelector('[data-tomato="error"]');
await page.waitForTimeout(800);
await shot(page, "desktop-refund-error");
report.states.refundError = await checkTomatoMotion(page, "error");
await page.unroute("**/api/agent/sessions/*/messages");
controlledWindow = false;
report.states.sawTransient = { checking: sawChecking, confirming: sawConfirming };

const video = page.video();
await context.close();
if (video) {
  const tmp = await video.path();
  const dest = resolve(motionDir, "walkthrough.webm");
  copyFileSync(tmp, dest);
  report.video = dest;
  report.videoTmp = tmp;
}

// 5. Phone-sized screenshots at 390px.
const phoneContext = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "no-preference" });
const phone = await phoneContext.newPage();
await phone.goto(`${BASE}/`, { waitUntil: "networkidle" });
await phone.waitForSelector("#admin-password");
await phone.waitForTimeout(700);
await shot(phone, "mobile-login");
await phone.fill("#admin-password", PASSWORD);
await phone.click('button[type="submit"]');
await phone.waitForSelector(".rail", { timeout: 20000 });
await phone.waitForSelector('[data-tomato="gateway"]');
await phone.waitForTimeout(900);
await shot(phone, "mobile-overview");
await phone.click('button[aria-label="Gateway Playground"]');
await phone.waitForSelector('[data-tomato="playground"]');
await phone.waitForTimeout(700);
await shot(phone, "mobile-playground-empty");
await phone.click('button[aria-label="Refund Agent"]');
await phone.waitForSelector('[data-tomato="refund"]');
await phone.waitForTimeout(700);
await shot(phone, "mobile-refund-empty");
await phoneContext.close();

await browser.close();
report.ok = report.errors.length === 0
  && report.states.gatewayMotion?.changed
  && report.states.playgroundEmpty?.changed
  && report.states.playgroundComplete?.changed
  && report.states.playgroundError?.changed
  && report.states.refundEmpty?.changed
  && report.states.refundNeedsConfirmation?.changed
  && report.states.refundNewRefund?.changed
  && report.states.refundAlready?.changed
  && report.states.refundReview?.changed
  && report.states.refundError?.changed;
writeFileSync(resolve(motionDir, "states.json"), JSON.stringify(report, null, 2));
console.log(JSON.stringify({ ok: report.ok, states: report.states, video: report.video, errors: report.errors, screenshots: report.screenshots.length }, null, 2));
if (!report.ok) process.exitCode = 1;
