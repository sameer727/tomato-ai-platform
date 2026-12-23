import assert from 'node:assert/strict'

/**
 * Supply the project's Playwright Page with the appropriate UI state already open.
 * Pass a specific root locator if a card has multiple instances.
 */
export async function checkTomatoMotion(page, action, { still = false, root = page, saveTo } = {}) {
  if (!/^[a-z]+$/.test(action)) throw new Error('Invalid action')
  const slot = root.locator('[data-tomato="' + action + '"]').first()
  await slot.scrollIntoViewIfNeeded()
  const art = slot.locator('img')
  const expected = '/' + action + (still ? '-still' : '') + '.webp'
  let loaded = false
  for (let n=0; n<100; n++) {
    loaded = await art.evaluate((img,suffix) => img.complete && img.naturalWidth > 0 &&
      new URL(img.currentSrc).pathname.endsWith(suffix), expected).catch(() => false)
    if (loaded) break
    await page.waitForTimeout(100)
  }
  assert.ok(loaded, action + ' failed to load ' + expected)
  await art.evaluate(img => img.decode())
  const getBox = async () => {
    const box = await slot.boundingBox()
    assert.ok(box && box.width >= 16 && box.height >= 16, 'Invisible mascot')
    return box
  }
  const start = await getBox()
  const samples = []
  for (let k=0; k<3; k++) {
    if (k) await page.waitForTimeout(k===1 ? 370 : 560)
    const picture = await slot.screenshot({animations:'allow', caret:'hide',
      ...(saveTo ? { path: saveTo + '-' + k + '.png' } : {})})
    samples.push(picture)
    const now = await getBox()
    for (const key of ['x','y','width','height'])
      assert.ok(Math.abs(start[key]-now[key])<1, action + ' moved its layout box at ' + key)
  }
  const changed = samples.slice(1).some(buf => !buf.equals(samples[0]))
  assert.equal(changed, !still, action + (still ? ' should be still' : ' appears frozen'))
  return { action, changed, width:start.width, height:start.height, expected }
}
