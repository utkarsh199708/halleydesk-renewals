// Pass 3: walk docs/demo-script.md in a real Chromium on the split page. Usage: node walk.js BASE OUTDIR
const { chromium } = require('playwright');
const fs = require('fs');
const BASE = process.argv[2]; const OUT = process.argv[3];
fs.mkdirSync(OUT, { recursive: true });
const log = []; const errors = [];
function note(step, ok, detail) { const line = `${ok ? 'PASS' : 'FAIL'}  ${step}${detail ? ': ' + detail : ''}`; log.push(line); console.log(line); }

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on('dialog', d => d.accept());
  page.on('console', m => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });
  page.on('pageerror', e => errors.push(`pageerror: ${e.message}`));
  let shot = 0;
  const snap = async (name) => { shot++; await page.screenshot({ path: `${OUT}/${String(shot).padStart(2, '0')}-${name}.png` }); };
  const step = async (name, fn) => { try { const d = await fn(); note(name, true, d); } catch (e) { note(name, false, String(e.message).split('\n')[0]); } };

  await page.goto(BASE + '/', { waitUntil: 'load' });
  await page.waitForSelector('#phone-frame'); await page.waitForSelector('#console-frame');
  const phone = page.frameLocator('#phone-frame'); const cons = page.frameLocator('#console-frame');
  const phoneFrame = () => page.frames().find(f => f.url().includes('/phone'));
  const consFrame = () => page.frames().find(f => f.url().includes('/console'));
  await cons.locator('html[data-ready="1"]').waitFor({ timeout: 30000 });
  await phone.locator('html[data-ready="1"]').waitFor({ timeout: 30000 });

  const pickOwner = async (name) => {
    const f = phoneFrame();
    const value = await f.$eval('#owner-switcher', (sel, n) => { const o = [...sel.options].find(x => x.textContent.includes(n)); return o && o.value; }, name);
    if (!value) throw new Error(`no ${name} in the switcher`);
    await f.selectOption('#owner-switcher', value);
    await page.waitForTimeout(800);
  };
  const lastBubbles = async (n = 3) => (await phone.locator('#chat .msg').allInnerTexts()).slice(-n).map(t => t.replace(/\s+/g, ' ').slice(0, 220));
  const typePhone = async (text) => {
    const before = await phone.locator('#chat .msg-in').count();
    await phone.locator('#composer-input').fill(text);
    await phone.locator('#composer button[type=submit]').click();
    await page.waitForFunction(([b]) => { const f = [...document.querySelectorAll('iframe')].find(x => x.id === 'phone-frame'); const d = f.contentDocument; return d.querySelectorAll('#chat .msg-in:not(.typing)').length > b && !d.querySelector('#chat .typing'); }, [before], { timeout: 30000 });
    await page.waitForTimeout(500);
  };
  const tapButton = async (title) => { await phone.locator('#chat button.ctl', { hasText: title }).last().click(); await page.waitForTimeout(1200); };
  const tapRow = async (listLabel, rowTitle) => {
    await phone.locator('#chat button.ctl', { hasText: listLabel }).last().click();
    await phone.locator('#sheet .sheet-row', { hasText: rowTitle }).first().click();
    await page.waitForTimeout(1200);
  };

  await step('0:00 pre-call: Reset demo', async () => {
    await cons.locator('#reset-demo').click();
    await cons.locator('#reset-demo', { hasText: 'Reset demo' }).waitFor({ timeout: 60000 });
    await page.waitForTimeout(1500);
    return (await cons.locator('#hdr-modes').innerText()).replace(/\s+/g, ' ').slice(0, 120);
  });
  await step('0:00 header says Simulated (Claude mode not run)', async () => {
    const t = await cons.locator('#hdr-modes').innerText(); if (!/Simulated/i.test(t)) throw new Error(t); return t.replace(/\s+/g, ' ').slice(0, 100);
  });
  await step('0:00 Your process today tile is empty, then save "6 days"', async () => {
    const before = (await cons.locator('#baseline-value').innerText()).trim();
    await cons.locator('#baseline-tile').scrollIntoViewIfNeeded();
    await cons.locator('#baseline-tile').click();
    await cons.locator('#baseline-input').fill('6 days');
    await cons.locator('#baseline-form button', { hasText: 'Save' }).click();
    await page.waitForTimeout(1000);
    const after = (await cons.locator('#baseline-value').innerText()).trim();
    if (!/6 days/.test(after)) throw new Error(`after save: ${after}`);
    return `before "${before}", after "${after}"`;
  });
  await snap('baseline-saved');
  await step('0:45 book source and a "No consent, not contacted" row', async () => {
    const src = await cons.locator('#book-source').innerText();
    if (!/v2\.0 adapter \(mock file\)/.test(src)) throw new Error(src);
    const n = await cons.locator('#book-rows tr', { hasText: 'No consent, not contacted' }).count();
    if (!n) throw new Error('no such row'); return `${src.trim()}; ${n} row(s)`;
  });
  await step('1:30 open Rohan: Next reminder and consent shown', async () => {
    await cons.locator('#book-rows tr', { hasText: 'Rohan Mehta' }).first().click();
    await cons.locator('#detail').waitFor({ state: 'visible' });
    await cons.locator('#detail', { hasText: 'Next reminder' }).waitFor({ timeout: 10000 });
    const t = await cons.locator('#detail').innerText();
    if (!/Next reminder/i.test(t) || !/consent/i.test(t)) throw new Error(t.slice(0, 200));
    return (t.match(/next reminder[^\n]*\n[^\n]*/i) || ['?'])[0].replace(/\s+/g, ' ').slice(0, 120) + ' | ' + (t.match(/consent[^\n]*\n?[^\n]*/i) || ['?'])[0].replace(/\s+/g, ' ').slice(0, 120);
  });
  await step('1:30 Send reminder from the panel', async () => {
    await cons.locator('#detail button', { hasText: 'Send reminder' }).first().click();
    await page.waitForTimeout(1200);
    return (await cons.locator('#detail').innerText()).match(/(Sent|Refused)[^\n]*/)?.[0] || 'clicked';
  });
  await snap('reminder-sent');
  await step('2:00 phone: reminder arrives, tap View policy details, card with prices', async () => {
    await pickOwner('Rohan');
    await phone.locator('#chat button.ctl', { hasText: 'View policy details' }).last().waitFor({ timeout: 15000 });
    await tapButton('View policy details');
    const t = (await phone.locator('#chat .msg').last().innerText()).replace(/\s+/g, ' '); if (!/₹/.test(t)) throw new Error(t.slice(0, 200)); return t.match(/1\. [^₹]*₹[\d,]+[^2]*2\. [^₹]*₹[\d,]+/)?.[0] || t.slice(0, 160);
  });
  await snap('price-card');
  for (const q of ['why is SBI General cheaper, what do I lose?', 'which one should I take?']) {
    await step(`3:00 type "${q}"`, async () => { const t0 = Date.now(); await typePhone(q); return `${((Date.now() - t0) / 1000).toFixed(1)} s: ` + (await lastBubbles(2)).join(' || ').slice(0, 300); });
  }
  await snap('two-answers');
  await step('4:30 console: click the first answer, figures numbered with tool and field', async () => {
    const answer = cons.locator('#detail .msg-row.is-clickable', { hasText: 'SBI General costs' }).first();
    await answer.scrollIntoViewIfNeeded(); await answer.click(); await page.waitForTimeout(1000);
    const rows = await cons.locator('#detail .sources-table tr').count();
    if (rows < 2) throw new Error('no sources table'); return `${rows - 1} figure rows`;
  });
  await snap('sources');
  await step('5:15 Choose SBI General, summary, Confirm and pay, link appears', async () => {
    await tapRow('Choose or compare', 'Choose SBI General');
    await tapButton('Confirm and pay');
    const n = await phone.locator('#chat a.ctl').count(); if (!n) throw new Error('no link'); return (await lastBubbles(1))[0].slice(0, 160);
  });
  let payHref = await phone.locator('#chat a.ctl').last().getAttribute('href').catch(() => null);
  await step('6:00 type "I have paid": nothing issued', async () => {
    await typePhone('I have paid'); const t = (await lastBubbles(1))[0];
    if (/DEMO-[A-Z_]+-\d{4}/.test(t)) throw new Error('issued: ' + t); return t.slice(0, 200);
  });
  await step('6:30 open link, press Pay; receipt, DEMO- policy, PDF; strip stops', async () => {
    const pay = await ctx.newPage(); await pay.goto(new URL(payHref, BASE).toString());
    await pay.screenshot({ path: `${OUT}/${String(++shot).padStart(2, '0')}-pay-page.png` });
    await pay.locator('button', { hasText: /^Pay/ }).first().click(); await pay.waitForLoadState('load');
    const paid = await pay.locator('body').innerText(); await pay.close();
    await page.waitForTimeout(4000);
    const chat = (await lastBubbles(4)).join(' || ');
    const pol = chat.match(/DEMO-[A-Z_]+-\d{4}-\d{6}/); if (!pol) throw new Error('no policy in chat: ' + chat.slice(0, 200));
    const clock = (await cons.locator('#strip-clock').innerText()).replace(/\s+/g, ' ');
    if (!/Reminder to policy/.test(clock)) throw new Error('strip: ' + clock);
    return `${paid.includes('Payment received') ? 'Payment received' : paid.slice(0, 60)}; ${pol[0]}; strip "${clock.slice(0, 80)}"`;
  });
  await snap('issued');
  await step('6:30 Close panel, funnel at Issued, Integration write-back, back to Renewals', async () => {
    await cons.locator('#detail button', { hasText: 'Close' }).first().click();
    const f = (await cons.locator('#funnel').innerText()).replace(/\s+/g, ' ');
    await cons.locator('[role=tab], button, a', { hasText: /^Integration$/ }).first().click(); await page.waitForTimeout(800);
    const out = (await cons.locator('#integration-out').innerText()).replace(/\s+/g, ' ');
    const wrote = /issued|DEMO-/.test(out);
    await cons.locator('[role=tab], button, a', { hasText: /^Renewals$/ }).first().click();
    if (!wrote) throw new Error('no write-back: ' + out.slice(0, 160));
    return `funnel: ${f.slice(0, 120)}`;
  });
  await step('7:30 Ananya: Hinglish question', async () => { await pickOwner('Ananya'); await typePhone('premium itna zyada kyun hai is baar?'); return (await lastBubbles(1))[0].slice(0, 220); });
  await step('7:30 Ananya: loan message -> why a person, then the standard handoff', async () => {
    await typePhone("My car loan is closed, please remove the bank's name from the policy."); await page.waitForTimeout(800);
    const b = (await lastBubbles(2)).join(' || '); if (!/team|person/i.test(b)) throw new Error(b); return b.slice(0, 320);
  });
  await snap('ananya-handoff');
  await step('8:30 Needs a person: Ananya waiting; Take over, reply, Send reply, Hand back', async () => {
    const card = cons.locator('#needs-list', { hasText: 'Ananya' }); await card.waitFor({ timeout: 10000 });
    const arow = cons.locator('#needs-list tr', { hasText: 'Ananya' }).first();
    const waiting = /Waiting for a person/.test(await arow.innerText());
    await arow.locator('button', { hasText: 'Take over' }).click(); await page.waitForTimeout(1000);
    const who = (await cons.locator('#detail h2, #detail h3').first().innerText().catch(() => '?'));
    if (!/Ananya/.test(who)) throw new Error('panel opened for ' + who);
    await cons.locator('#detail textarea.reply-input').fill('Hello, this is the team. I will help with the bank\'s name today.');
    await cons.locator('#detail button', { hasText: 'Send reply' }).click(); await page.waitForTimeout(1200);
    const sentText = (await lastBubbles(1))[0];
    await cons.locator('#detail button', { hasText: 'Hand back to the assistant' }).click(); await page.waitForTimeout(1000);
    if (!/this is the team/.test(sentText)) throw new Error('reply not on the phone: ' + sentText);
    return `waiting label: ${waiting}; reply on phone`;
  });
  await snap('takeover');
  await step('8:30 Close panel, Isha: Send reminder -> Refused: Opted out', async () => {
    await cons.locator('#detail button', { hasText: 'Close' }).first().click();
    const row = cons.locator('#book-rows tr', { hasText: 'Isha Specimen' }).first(); await row.scrollIntoViewIfNeeded(); await row.click();
    await cons.locator('#detail button', { hasText: 'Send reminder' }).first().click(); await page.waitForTimeout(1000);
    const t = await cons.locator('#detail').innerText(); const m = t.match(/Refused:[^\n]*/);
    if (!m || !/Opted out/.test(m[0])) throw new Error(t.slice(0, 200)); return m[0];
  });
  await snap('isha-refused');
  await step('9:15 funnel, turnaround with baseline beside it, dealers (luxury tag), insurer mix', async () => {
    await cons.locator('#detail button', { hasText: 'Close' }).first().click().catch(() => {});
    const tat = (await cons.locator('#tat').innerText()).replace(/\s+/g, ' ');
    const dl = (await cons.locator('#dealers').innerText()).replace(/\s+/g, ' ');
    const mix = (await cons.locator('#insurer-mix').innerText()).replace(/\s+/g, ' ');
    if (!/6 days/.test(tat)) throw new Error('baseline not beside: ' + tat.slice(0, 160));
    if (!/luxury/i.test(dl)) throw new Error('no luxury tag');
    return `tat ok; dealers ${dl.length} chars; mix ${mix.slice(0, 60)}`;
  });
  await step('10:00 Integration tab: three calls with JSON, In the pilot panel; Report a claim in Rohan chat', async () => {
    await cons.locator('[role=tab], button, a', { hasText: /^Integration$/ }).first().click(); await page.waitForTimeout(800);
    const calls = (await cons.locator('#integration-calls').innerText()).replace(/\s+/g, ' ');
    const pilot = await cons.locator('#integration-pilot').innerText();
    await snap('integration');
    await cons.locator('[role=tab], button, a', { hasText: /^Renewals$/ }).first().click();
    await pickOwner('Rohan');
    const claim = await phone.locator('#chat button.ctl, #chat .ctl', { hasText: 'Report a claim' }).count();
    if (!pilot.trim()) throw new Error('no pilot panel'); if (!claim) throw new Error('no Report a claim in Rohan chat');
    return calls.slice(0, 160);
  });
  fs.writeFileSync(`${OUT}/walk-log.txt`, log.join('\n') + '\n\nBrowser console errors (' + errors.length + '):\n' + errors.join('\n') + '\n');
  console.log('browser errors:', errors.length, errors.slice(0, 5));
  await browser.close();
})();
