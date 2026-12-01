// Pass 3b: six off-script actions in a real Chromium. Usage: node offscript.js BASE BASE_SHORT_HOLD OUTDIR
const { chromium } = require('playwright');
const fs = require('fs');
const [BASE, BASE_HOLD, OUT] = process.argv.slice(2);
fs.mkdirSync(OUT, { recursive: true });
const log = []; const errors = [];
const note = (s, ok, d) => { const l = `${ok ? 'PASS' : 'FAIL'}  ${s}${d ? ': ' + d : ''}`; log.push(l); console.log(l); };

async function open(browser, base) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on('dialog', d => d.accept());
  page.on('console', m => { if (m.type() === 'error') errors.push(`${base} console: ${m.text()}`); });
  page.on('pageerror', e => errors.push(`${base} pageerror: ${e.message}`));
  await page.goto(base + '/');
  const phone = page.frameLocator('#phone-frame'), cons = page.frameLocator('#console-frame');
  await cons.locator('html[data-ready="1"]').waitFor({ timeout: 30000 });
  await phone.locator('html[data-ready="1"]').waitFor({ timeout: 30000 });
  const pf = () => page.frames().find(f => f.url().includes('/phone'));
  const h = {
    page, ctx, phone, cons,
    reset: async () => { await cons.locator('#reset-demo').click(); await page.waitForTimeout(500); await cons.locator('#reset-demo', { hasText: 'Reset demo' }).waitFor({ timeout: 60000 }); await page.waitForTimeout(1500); },
    pick: async (name) => { const v = await pf().$eval('#owner-switcher', (s, n) => { const o = [...s.options].find(x => x.textContent.includes(n)); return o && o.value; }, name); await pf().selectOption('#owner-switcher', v); await page.waitForTimeout(1000); },
    type: async (t) => { await phone.locator('#composer-input').fill(t); await phone.locator('#composer button[type=submit]').click(); await page.waitForTimeout(2000); },
    bubbles: async () => (await phone.locator('#chat .msg').allInnerTexts()).map(t => t.replace(/\s+/g, ' ')),
    openRow: async (name) => { const r = cons.locator('#book-rows tr', { hasText: name }).first(); await r.scrollIntoViewIfNeeded(); await r.click(); await cons.locator('#detail', { hasText: name }).waitFor(); await page.waitForTimeout(800); },
    closeDetail: async () => { await cons.locator('#detail button', { hasText: 'Close' }).first().click().catch(() => {}); },
  };
  return h;
}
const api = async (h, path, opts) => { const r = await h.page.request.fetch(h.base + path, opts); return r.json(); };

(async () => {
  const browser = await chromium.launch();
  const h = await open(browser, BASE); h.base = BASE;
  const msgsOf = async (name) => { const rows = await api(h, '/api/sim/conversations'); const id = rows.find(r => r.owner_name === name).id; return { id, msgs: await api(h, `/api/sim/conversations/${id}/messages`) }; };

  // A. Reset mid-handoff
  try {
    await h.reset(); await h.pick('Ananya');
    await h.type("My car loan is closed, please remove the bank's name from the policy.");
    const row = h.cons.locator('#needs-list tr', { hasText: 'Ananya' }).first(); await row.waitFor({ timeout: 10000 });
    await row.locator('button', { hasText: 'Take over' }).click(); await h.page.waitForTimeout(800);
    await h.reset();
    const needs = (await h.cons.locator('#needs-list').innerText()).replace(/\s+/g, ' ');
    const detailOpen = await h.cons.locator('#detail').isVisible();
    const { msgs } = await msgsOf('Ananya Deshpande');
    const chatAfter = (await h.bubbles()).slice(-1)[0] || '';
    const ok = !/Ananya/.test(needs) && !msgs.some(m => (m.body.text || '').includes('bank')) && !/bank's name/.test(chatAfter);
    await h.page.screenshot({ path: `${OUT}/A-reset-mid-handoff.png` });
    note('A reset mid-handoff (Ananya taken over, then Reset demo)', ok, `needs-list: "${needs.slice(0, 140)}"; detail panel visible: ${detailOpen}; Ananya messages: ${msgs.length}; last phone bubble: "${chatAfter.slice(0, 80)}"`);
  } catch (e) { note('A reset mid-handoff', false, e.message.split('\n')[0]); }

  // B. Double-tap a card
  try {
    await h.reset(); await h.openRow('Rohan Mehta'); await h.cons.locator('#detail button', { hasText: 'Send reminder' }).first().click(); await h.page.waitForTimeout(800);
    await h.closeDetail(); await h.pick('Rohan');
    const vb = h.phone.locator('#chat button.ctl', { hasText: 'View policy details' }).last(); await vb.waitFor();
    await vb.dblclick(); await h.page.waitForTimeout(2500);
    let { msgs } = await msgsOf('Rohan Mehta');
    const cards = msgs.filter(m => m.direction === 'out' && m.body.rows).length;
    const taps = msgs.filter(m => m.direction === 'in').length;
    await h.phone.locator('#chat button.ctl', { hasText: 'Choose or compare' }).last().click();
    await h.phone.locator('#sheet .sheet-row', { hasText: 'Choose SBI General' }).first().click(); await h.page.waitForTimeout(1500);
    const cp = h.phone.locator('#chat button.ctl', { hasText: 'Confirm and pay' }).last();
    await cp.dblclick(); await h.page.waitForTimeout(2500);
    let rid; ({ msgs, id: rid } = await msgsOf('Rohan Mehta'));
    const links = msgs.filter(m => m.body.link_url).length;
    const pays = await api(h, `/api/console/audit?limit=200&renewal_id=${rid}`);
    const created = pays.rows.filter(r => r.action === 'payment_link_created').length;
    await h.page.screenshot({ path: `${OUT}/B-double-tap.png` });
    note('B double-tap "View policy details" and "Confirm and pay"', cards === 1 && links === 1 && created === 1, `owner taps recorded ${taps}; price cards ${cards}; pay links in chat ${links}; payment_link_created rows ${created}`);
  } catch (e) { note('B double-tap', false, e.message.split('\n')[0]); }

  // E. Reload the console during a send (Nikhil, one reminder sent, no reply)
  try {
    await h.reset(); await h.openRow('Nikhil Fixture');
    const before = (await msgsOf('Nikhil Fixture')).msgs.filter(m => m.kind === 'template').length;
    const btn = h.cons.locator('#detail button', { hasText: 'Send reminder' }).first();
    await btn.click(); await h.page.reload(); await h.cons.locator('html[data-ready="1"]').waitFor({ timeout: 30000 });
    await h.page.waitForTimeout(1000);
    const after = (await msgsOf('Nikhil Fixture')).msgs.filter(m => m.kind === 'template').length;
    await h.openRow('Nikhil Fixture'); await h.cons.locator('#detail button', { hasText: 'Send reminder' }).first().click(); await h.page.waitForTimeout(1000);
    const t = await h.cons.locator('#detail').innerText(); const m = t.match(/(Refused|Sent)[^\n]*/);
    const after2 = (await msgsOf('Nikhil Fixture')).msgs.filter(m => m.kind === 'template').length;
    await h.page.screenshot({ path: `${OUT}/E-reload-during-send.png` });
    note('E reload the console during Send reminder, then press it again', after - before <= 1 && after2 === after, `templates before ${before}, after reload ${after}, after second press ${after2}; panel says "${m ? m[0] : '?'}"`);
    await h.closeDetail();
  } catch (e) { note('E reload during send', false, e.message.split('\n')[0]); }

  // D. Reminder to an opted-out owner through the bulk bar
  try {
    await h.reset();
    for (const name of ['Isha Specimen', 'Nikhil Fixture', 'Leela Synthetic']) {
      const box = h.cons.locator(`#bulk-rows input[aria-label="Select ${name}"]`); await box.scrollIntoViewIfNeeded();
      await box.check();
    }
    await h.cons.locator('#bulk-send').click(); await h.page.waitForTimeout(2000);
    const res = (await h.cons.locator('#bulk-result').innerText()).replace(/\s+/g, ' ');
    const isha = (await msgsOf('Isha Specimen')).msgs.filter(m => m.kind === 'template').length;
    await h.cons.locator('#bulk-tools').scrollIntoViewIfNeeded(); await h.page.screenshot({ path: `${OUT}/D-bulk-opted-out.png` });
    note('D bulk reminder to Isha (opted out), Nikhil and Leela (no consent)', /Opted out/.test(res) && /No consent/.test(res), `result rows: "${res.slice(0, 260)}"; templates in Isha's chat: ${isha}`);
  } catch (e) { note('D bulk to opted-out', false, e.message.split('\n')[0]); }

  // F. Change language mid-flow
  try {
    await h.reset(); await h.openRow('Rohan Mehta'); await h.cons.locator('#detail button', { hasText: 'Send reminder' }).first().click(); await h.page.waitForTimeout(800); await h.closeDetail();
    await h.pick('Rohan'); await h.phone.locator('#chat button.ctl', { hasText: 'View policy details' }).last().click(); await h.page.waitForTimeout(1500);
    await h.type('SBI General ka premium kitna hai?');
    const hinglish = (await h.bubbles()).slice(-2).join(' || ');
    await h.phone.locator('#chat button.ctl').filter({ hasText: /Choose|chun/i }).last().click();
    await h.phone.locator('#sheet .sheet-row', { hasText: 'SBI General' }).first().click(); await h.page.waitForTimeout(1500);
    const summary = (await h.bubbles()).slice(-1)[0];
    await h.type('please reply in English from now on');
    const english = (await h.bubbles()).slice(-1)[0];
    await h.phone.locator('#chat button.ctl').filter({ hasText: /Confirm|pay/i }).last().click(); await h.page.waitForTimeout(1500);
    const link = (await h.bubbles()).slice(-1)[0];
    await h.page.screenshot({ path: `${OUT}/F-language-switch.png` });
    const { msgs } = await msgsOf('Rohan Mehta');
    const amounts = new Set(msgs.filter(m => m.direction === 'out').flatMap(m => (m.body.text || '').match(/₹14,948/g) || []));
    note('F Hinglish mid-flow, choose, ask for English, confirm and pay', /₹14,948/.test(summary) && /₹14,948/.test(link), `after Hinglish: "${hinglish.slice(0, 160)}" | summary: "${summary.slice(0, 140)}" | after English request: "${english.slice(0, 140)}" | link: "${link.slice(0, 140)}"`);
  } catch (e) { note('F language switch', false, e.message.split('\n')[0]); }

  // C. Expired price hold (server with RENEWALS_QUOTE_VALID_HOURS=1)
  try {
    const g = await open(browser, BASE_HOLD); g.base = BASE_HOLD;
    await g.reset(); await g.pick('Vikram');
    await g.phone.locator('#chat button.ctl', { hasText: 'Choose or compare' }).last().click();
    await g.phone.locator('#sheet .sheet-row').filter({ hasText: /^Choose/ }).first().click(); await g.page.waitForTimeout(1500);
    const v = (await g.bubbles()).slice(-1)[0];
    await g.pick('Dev');
    const href = await g.phone.locator('#chat a.ctl').last().getAttribute('href').catch(() => null);
    let payText = 'no link in chat', payStatus = 0;
    if (href) { const p = await g.ctx.newPage(); const r = await p.goto(new URL(href, BASE_HOLD).toString()); payStatus = r.status(); payText = (await p.locator('body').innerText()).replace(/\s+/g, ' '); await p.screenshot({ path: `${OUT}/C-expired-pay-page.png` }); await p.close(); }
    await g.page.screenshot({ path: `${OUT}/C-expired-hold.png` });
    note('C expired hold: Vikram taps Choose on a 2-day-old card; Dev opens his old pay link', /no longer held/i.test(v) && (payStatus === 410 || !href), `Vikram: "${v.slice(0, 120)}"; Dev pay page ${payStatus}: "${payText.slice(0, 160)}"`);
    await g.ctx.close();
  } catch (e) { note('C expired hold', false, e.message.split('\n')[0]); }

  fs.writeFileSync(`${OUT}/offscript-log.txt`, log.join('\n') + '\n\nBrowser console errors (' + errors.length + '):\n' + errors.join('\n') + '\n');
  console.log('browser errors:', errors.length, errors.slice(0, 8));
  await browser.close();
})();
