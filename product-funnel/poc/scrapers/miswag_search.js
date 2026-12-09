// Search Miswag (Iraq's biggest online shop) for each product type and keep the first page of results.
// Usage: node scrapers/miswag_search.js in.json out.json   (in: [{"id", "query"}], English product-type words)
// Out: {"<id>": {"query", "total", "results": [{"title", "iqd", "seller"}]}}. Used by iraq_market.py.
const { chromium } = require('playwright');
const fs = require('fs');

(async () => {
  const [inp, out] = process.argv.slice(2);
  const jobs = JSON.parse(fs.readFileSync(inp, 'utf8'));
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ locale: 'en-US' })).newPage();
  const res = {};
  for (const { id, query } of jobs) {
    try {
      await page.goto('https://miswag.com/search?q=' + encodeURIComponent(query), { waitUntil: 'networkidle', timeout: 45000 });
      const r = await page.evaluate(() => {
        const cards = [...document.querySelectorAll('a[href^="/products/"]')]
          .map(a => a.innerText.replace(/\s+/g, ' ').trim()).filter(t => /د\.ع/.test(t));
        const total = Number(((document.body.innerText.match(/([\d,]+) منتج/) || [])[1] || '0').replace(/,/g, ''));
        return { total, cards };
      });
      res[id] = {
        query, total: r.total,
        results: r.cards.map(t => ({
          title: t.split(/[\d,]+ د\.ع/)[0].replace(/^(جديد|\d+%-)\s*/, '').trim(),
          iqd: Number(((t.match(/([\d,]+) د\.ع/) || [])[1] || '0').replace(/,/g, '')),
          seller: ((t.match(/.*\sمن\s(.+)$/) || [])[1] || '').trim(),  // the last "من" (from) names the seller
        })),
      };
    } catch (e) {
      res[id] = { query, error: String(e.message || e).slice(0, 120) };
    }
    await page.waitForTimeout(800);
  }
  await browser.close();
  fs.writeFileSync(out, JSON.stringify(res, null, 1));
  console.error(`${Object.keys(res).length} Miswag searches -> ${out}`);
})();
