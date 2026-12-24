// Takes a picture of each card. Jobs arrive as JSON on stdin: [{html, out}].
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 } });
  for (const { html, out } of JSON.parse(require('fs').readFileSync(0, 'utf8'))) {
    await page.goto('file://' + html);
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: out });
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
