// Opens each feed apply link in a real (headless) Chromium page, the way Meet would,
// and reports links that land on a "page doesn't exist" / closed page.
// Use for Workday links, which answer plain HTTP checks with a bot challenge.
// Usage: node browser_check.js FILE   (FILE: JSON lines or JSON list of {"id","applyLink"})
// Prints dead ones as JSON lines {"id","applyLink","reason"}; progress goes to stderr.
const { chromium } = require('playwright');
const fs = require('fs');

const DEAD = /doesn't exist|does not exist|no longer (available|accepting)|job (has )?expired|position (has been )?filled|job not found|this job is closed/i;

(async () => {
  const raw = fs.readFileSync(process.argv[2], 'utf8').trim();
  const items = raw.startsWith('[') ? JSON.parse(raw) : raw.split('\n').filter(Boolean).map(l => JSON.parse(l));
  const browser = await chromium.launch();
  const ctx = await browser.newContext();
  for (const it of items) {
    const page = await ctx.newPage();
    let reason = '';
    try {
      const resp = await page.goto(it.applyLink, { waitUntil: 'domcontentloaded', timeout: 45000 });
      await page.waitForTimeout(7000); // Workday and Oracle render the posting client-side
      const text = await page.innerText('body');
      if (resp && resp.status() >= 400) reason = `HTTP ${resp.status()}`;
      else if (DEAD.test(text)) reason = 'page says closed or missing';
    } catch (e) {
      console.error(`${it.id}: could not load (${e.message.slice(0, 80)})`);
    }
    if (reason) console.log(JSON.stringify({ id: it.id, applyLink: it.applyLink, reason }));
    else console.error(`${it.id}: live`);
    await page.close();
  }
  await browser.close();
})();
