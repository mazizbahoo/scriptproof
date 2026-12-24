// Opens the site the way GitHub Pages serves it, under a folder. Prints what went wrong as JSON.
const { chromium } = require('playwright');
const { createServer } = require('http');
const { readFile } = require('fs/promises');
const { join, extname } = require('path');
const [, , site, shots] = process.argv;
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2' };

(async () => {
  const server = createServer((req, res) => {
    const path = decodeURI(req.url).split('?')[0];
    const file = join(site, path.replace(/^\/scriptproof\//, '') || 'index.html');
    (path.startsWith('/scriptproof/') ? readFile(file) : Promise.reject()).then(
      (body) => { res.writeHead(200, { 'content-type': types[extname(file)] || 'application/octet-stream' }); res.end(body); },
      () => { res.writeHead(404); res.end(); });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const home = `http://127.0.0.1:${server.address().port}/scriptproof/`;
  const browser = await chromium.launch();
  const wrong = [];
  for (const [width, colorScheme] of [[1280, 'light'], [1280, 'dark'], [390, 'light'], [390, 'dark']]) {
    const name = `${width}-${colorScheme}`;
    const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme, reducedMotion: 'reduce' });
    page.on('response', (r) => { if (r.status() >= 400) wrong.push(`${name}: ${r.status()} ${r.url()}`); });
    page.on('request', (r) => { if (!r.url().startsWith(home)) wrong.push(`${name}: outside ${r.url()}`); });
    page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) wrong.push(`${name}: ${m.text()}`); });
    page.on('pageerror', (e) => wrong.push(`${name}: ${e.message}`));
    await page.goto(home);
    await page.evaluate(async () => {
      for (const i of document.images) i.loading = 'eager';
      await Promise.all([...document.images].map((i) => i.decode()));
      await document.fonts.ready;
    });
    if (shots) await page.screenshot({ path: join(shots, `${name}.png`), fullPage: true });
    for (const button of await page.locator('.picker button').all()) {
      await button.click();
      const key = await button.getAttribute('value');
      const seen = await page.evaluate(async () => {
        const [a, b] = [document.getElementById('broken'), document.getElementById('right')];
        await Promise.all([a.decode(), b.decode(), document.fonts.ready]);
        const typed = document.getElementById('typed');
        const inside = (i) => { const r = i.getBoundingClientRect(), p = i.parentElement.getBoundingClientRect(); return r.left >= p.left && r.right <= p.right && r.top >= p.top && r.bottom <= p.bottom; };
        return { wide: document.documentElement.scrollWidth - innerWidth, src: a.getAttribute('src'), fits: inside(a) && inside(b),
          font: [...document.fonts].some((f) => f.status === 'loaded' && getComputedStyle(typed).fontFamily.includes(f.family.replace(/['"]/g, ''))) };
      });
      if (seen.wide > 0) wrong.push(`${name}: ${key} makes the page ${seen.wide}px too wide`);
      if (seen.src !== `pictures/${key === 'nastaliq' ? 'urdu' : key}-fpdf2.png`) wrong.push(`${name}: ${key} shows ${seen.src}`);
      if (!seen.fits) wrong.push(`${name}: ${key} doesn't fit on the sheet`);
      if (!seen.font) wrong.push(`${name}: ${key} has no font`);
      if (shots) await page.locator('.hero').screenshot({ path: join(shots, `${name}-${key}.png`) });
    }
    await page.close();
  }
  await browser.close();
  server.close();
  console.log(JSON.stringify(wrong));
})().catch((e) => { console.error(e); process.exit(1); });
