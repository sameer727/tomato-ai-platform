// Hero asset verification for the animated 3D GatewayTomato (supplied WebP kit).
import assert from "node:assert/strict";
import { createHash } from "node:crypto";

const expectedPath = "/tomato-motion/gateway.webp";
const expectedDigest = "bdb0ac60bb3f0ecb0e38ccd683374e9ab403a6a548b033d19e04bd4782af8f61";

export async function verifyTomatoHero(page, selector = '[data-tomato="gateway"] img') {
  const hero = page.locator(selector).first();
  await hero.waitFor({ state: "visible", timeout: 10000 });
  await hero.scrollIntoViewIfNeeded();
  const rendered = await hero.evaluate(async (element) => {
    if (!(element instanceof HTMLImageElement)) throw new Error("Hero selector must target the animated <img>");
    await element.decode();
    if (!element.isConnected) throw new Error("The hero was replaced during decoding");
    for (let p = element; p; p = p.parentElement) {
      const style = getComputedStyle(p);
      if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0)
        throw new Error("The hero or an ancestor is hidden");
    }
    const box = element.getBoundingClientRect();
    return {
      url: element.currentSrc || element.src,
      width: element.naturalWidth,
      height: element.naturalHeight,
      displayWidth: Math.round(box.width),
      displayHeight: Math.round(box.height),
      playback: element.getAttribute("data-playback"),
    };
  });
  const actual = new URL(rendered.url);
  assert.equal(actual.origin, new URL(page.url()).origin, "Hero was served from an unexpected origin");
  assert.equal(actual.pathname, expectedPath, "Unexpected hero asset or legacy fallback");
  assert.equal(rendered.width, 816, "Wrong decoded WebP width");
  assert.equal(rendered.height, 704, "Wrong decoded WebP height");
  assert.ok(rendered.displayWidth > 0 && rendered.displayHeight > 0, "The hero has no visible area");
  const response = await page.request.get(actual.href, { maxRedirects: 0 });
  try {
    assert.equal(response.status(), 200, "Production asset request failed");
    assert.match(response.headers()["content-type"] || "", /^image\/webp(?:;|$)/i, "Expected WebP content");
    const sha256 = createHash("sha256").update(await response.body()).digest("hex");
    assert.equal(sha256, expectedDigest, "Served bytes differ from the supplied original WebP");
    return {
      path: expectedPath,
      width: rendered.width,
      height: rendered.height,
      displayWidth: rendered.displayWidth,
      displayHeight: rendered.displayHeight,
      playback: rendered.playback,
      sha256,
    };
  } finally {
    await response.dispose();
  }
}
