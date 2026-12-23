// Use with an authenticated Playwright page on the production Overview route.
// The default targets an <img>. Set selector to the hero media element for CSS backgrounds.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

const expectedPath = '/tomato-hero-3d.png';
const expectedDigest = 'a3f6845377243fdbe32570265e03a232924097b0902fbf01e1f53e3393caf975';

export async function verifyTomatoHero(page, selector = 'img[src*="tomato-hero-3d.png"]') {
  const hero = page.locator(selector);
  await hero.waitFor({ state: 'visible', timeout: 10000 });
  await hero.scrollIntoViewIfNeeded();
  const rendered = await hero.evaluate(async (element) => {
    const image = element instanceof HTMLImageElement;
    const css = getComputedStyle(element).backgroundImage;
    const urls = Array.from(css.matchAll(/url\(["']?([^"')]+)["']?\)/g), m => m[1]);
    const src = image ? element.currentSrc || element.src :
      urls.find(value => new URL(value, document.baseURI).pathname === '/tomato-hero-3d.png');
    if (!src) throw new Error('Select the element that displays the PNG, including its CSS background if applicable.');
    const pic = image ? element : new Image();
    if (!image) pic.src = src;
    await pic.decode();
    if (!element.isConnected) throw new Error('The hero was replaced during decoding');
    for (let p = element; p; p = p.parentElement) {
      const style = getComputedStyle(p);
      if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0)
        throw new Error('The hero or an ancestor is hidden');
    }
    const box = element.getBoundingClientRect();
    return {
      url: image ? (element.currentSrc || element.src) : pic.src,
      width: pic.naturalWidth, height: pic.naturalHeight,
      displayWidth: Math.round(box.width), displayHeight: Math.round(box.height)
    };
  });
  const actual = new URL(rendered.url);
  assert.equal(actual.origin, new URL(page.url()).origin, 'Hero was served from an unexpected origin');
  assert.equal(actual.pathname, expectedPath, 'Unexpected hero asset or SVG fallback');
  assert.equal(rendered.width, 1122, 'Wrong decoded PNG width');
  assert.equal(rendered.height, 1402, 'Wrong decoded PNG height');
  assert.ok(rendered.displayWidth > 0 && rendered.displayHeight > 0, 'The hero has no visible area');
  const response = await page.request.get(actual.href, { maxRedirects: 0 });
  try {
    assert.equal(response.status(), 200, 'Production asset request failed');
    assert.match(response.headers()['content-type'] || '', /^image\/png(?:;|$)/i, 'Expected PNG content');
    const sha256 = createHash('sha256').update(await response.body()).digest('hex');
    assert.equal(sha256, expectedDigest, 'Served bytes differ from the supplied original PNG');
    return { path: expectedPath, width: rendered.width, height: rendered.height,
      displayWidth: rendered.displayWidth, displayHeight: rendered.displayHeight, sha256 };
  } finally {
    await response.dispose();
  }
}
