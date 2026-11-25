// Workday tenants that answer the collector with a Cloudflare challenge: open their public search page
// in headless Chromium, search "<term> <city>" for each of the company's cities, and print postings
// from the last 2 days as CAND lines. Companies and cities come from ats_config.json (type "workday").
// Usage: node workday_browser_search.js [company name ...]
const { chromium } = require('playwright');
const path = require('path');
const cfg = require(path.join(__dirname, 'ats_config.json'));
const only = process.argv.slice(2).map(s => s.toLowerCase());
const CITY_Q = { 'Mumbai': ['Mumbai'], 'Navi Mumbai': ['Mumbai'], 'Pune': ['Pune'], 'Bengaluru': ['Bengaluru', 'Bangalore'],
                 'Gurugram': ['Gurugram', 'Gurgaon'], 'Noida': ['Noida'], 'Delhi NCR': ['Gurugram'] };
const LOC_OK = /mumbai|thane|navi mumbai|powai|pune|bengaluru|bangalore|karnataka|gurugram|gurgaon|haryana|noida|delhi/i;
const T = cfg.companies.filter(c => c.type === 'workday' && (!only.length || only.includes(c.name.toLowerCase())));
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ userAgent: 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36' });
  for (const c of T) {
    const base = c.host.includes('myworkdaysite') ? `https://${c.host}/en-US/recruiting/${c.tenant}/${c.site}` : `https://${c.host}/en-US/${c.site}`;
    const cities = String(c.cities || 'Mumbai').split(',').map(s => s.trim());
    const qs = [...new Set(cities.flatMap(ci => CITY_Q[ci] || [ci]))];
    const seen = new Set();
    for (const city of qs) for (const q of ['analytics', 'data scientist', 'data analyst']) {
      const p = await ctx.newPage(); const url = `${base}?q=${encodeURIComponent(q + ' ' + city)}`;
      try {
        const r = await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 40000 });
        await p.waitForSelector('[data-automation-id="jobTitle"], [data-automation-id="noJobsFound"]', { timeout: 15000 }).catch(() => {});
        const rows = await p.$$eval('li', ls => ls.filter(l => l.querySelector('[data-automation-id="jobTitle"]')).map(l => ({
          t: l.querySelector('[data-automation-id="jobTitle"]').innerText, href: l.querySelector('a[data-automation-id="jobTitle"]')?.href,
          loc: (l.querySelector('[data-automation-id="locations"]') || {}).innerText, posted: (l.querySelector('[data-automation-id="postedOn"]') || {}).innerText })));
        console.log(JSON.stringify({ n: c.name, q: q + ' ' + city, status: r && r.status(), title: await p.title(), count: rows.length }));
        for (const x of rows) {
          x.href = (x.href || '').split('?')[0];
          if (seen.has(x.href)) continue; seen.add(x.href);
          if (/today|yesterday|\b[12] days? ago/i.test(x.posted || '') && (!x.loc || LOC_OK.test(x.loc) || /locations/i.test(x.loc)))
            console.log('  CAND ' + JSON.stringify({ company: c.name, ...x }));
        }
      } catch (e) { console.log(JSON.stringify({ n: c.name, q, err: e.message.slice(0, 80) })); }
      await p.close();
    }
  }
  await b.close();
})();
