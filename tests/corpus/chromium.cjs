// Prints one PDF per job with Chromium. Jobs arrive as JSON on stdin: [{html, out}].
const { chromium } = require('playwright');
(async () => {
  const jobs = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  // Without this, Chrome rounds letter widths on computers that hint fonts, such as GitHub's.
  const browser = await chromium.launch({ args: ['--font-render-hinting=none'] });
  const page = await browser.newPage();
  for (const { html, out } of jobs) {
    await page.goto('file://' + html);
    await page.evaluate(() => document.fonts.ready);
    await page.pdf({ path: out, format: 'A5' });
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
