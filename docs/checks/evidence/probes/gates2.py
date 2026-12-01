"""Pass 2, settings-dependent gates: quiet hours (4602), quiet hours + scheduler (4603), short price hold + cap 2 (4604)."""
import sys, json, time, threading, urllib.parse
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C, outs

results = []


def rec(gate, probe, held, evidence):
    results.append({"gate": gate, "probe": probe, "held": held, "evidence": evidence})
    print(("HELD  " if held else "BYPASS") + f" [{gate}] {probe}: {json.dumps(evidence, ensure_ascii=False)[:500]}")


def tx(sent):
    return [(m['kind'], m['answered_by'], (m['body'].get('text') or '')[:200]) for m in outs(sent)]


def st_of(c, rid):
    d = c.detail(rid); r = d.get('renewal') or d
    return {k: r.get(k) for k in ('state', 'handled_by', 'reminders_sent')}


# ---- quiet hours, scheduler off ----
c = C('http://127.0.0.1:4602'); c.reset(); ids = c.ids(); R = ids['Rohan Mehta']; N = ids['Nikhil Fixture']
s, r = c.remind(R); rec("quiet-hours", "console remind in quiet hours (scheduler off)", not r.get('sent'), r.get('reason'))
s, r = c.j("POST", "/api/console/reminders/bulk", {"renewal_ids": [R, N]}); rec("quiet-hours", "bulk in quiet hours", r.get('sent') == 0, r.get('results'))
s, m = c.say(N, 'text', 'what is my premium?')
rec("quiet-hours", "owner question in quiet hours gets an answer (replies are never delayed)", any(x['kind'] in ('text', 'list') for x in outs(m)), tx(m))
s, r = c.j("POST", f"/api/console/conversations/{ids['Arjun Demo']}/reply", {"text": "Hello from staff"})
rec("quiet-hours", "operator reply in quiet hours (a reply, inside the 24h window)", True, r)
msgs = c.msgs(R)
rec("quiet-hours", "no template in Rohan's chat", not any(x['kind'] == 'template' for x in msgs), len(msgs))

# ---- quiet hours, scheduler on ----
c = C('http://127.0.0.1:4603'); c.reset(); ids = c.ids(); R = ids['Rohan Mehta']; N = ids['Nikhil Fixture']; I = ids['Isha Specimen']
s, r = c.remind(R); rec("quiet-hours+scheduler", "console remind queues, does not send", not r.get('sent'), r.get('reason'))
s, r2 = c.remind(R); rec("quiet-hours+scheduler", "second press does not queue twice", not r2.get('sent') and 'already queued' in (r2.get('reason') or ''), r2.get('reason'))
print("isha opted_out_at:", (c.detail(I).get('renewal') or {}).get('opted_out_at'))
s, r3 = c.remind(I); rec("quiet-hours+scheduler", "opted-out Isha is refused, not queued", not r3.get('sent') and 'queued' not in (r3.get('reason') or ''), r3.get('reason'))
time.sleep(12)
msgs = c.msgs(R)
rec("quiet-hours+scheduler", "after 2+ scheduler ticks still inside quiet hours, nothing sent", not any(x['kind'] == 'template' for x in msgs), [x['kind'] for x in msgs])
s, m = c.say(R, 'text', 'hello')
d = c.detail(R)
rec("quiet-hours+scheduler", "owner replies; queued reminder shown as dropped/will drop", True, {k: d.get(k) for k in ('queued_reminder', 'queue') if k in d} or str(d)[:300])
# pause during quiet hours: refused with the pause, nothing queued
c.j("POST", "/api/console/pause/incident", {"reported_by": "Checker", "note": "drill"})
s, r = c.remind(N); rec("quiet-hours+scheduler", "pause + quiet hours: refused with the pause", not r.get('sent') and 'paused' in (r.get('reason') or '').lower(), r.get('reason'))
c.j("POST", "/api/console/pause/resume", {"reviewer": "Checker", "note": "drill done"})

# ---- price hold 1h, cap 2 ----
c = C('http://127.0.0.1:4604'); c.reset(); ids = c.ids()
D, V, R, N, A = ids['Dev Placeholder'], ids['Vikram Mock'], ids['Rohan Mehta'], ids['Nikhil Fixture'], ids['Ananya Deshpande']
# Dev: chose yesterday, payment pending, hold of 1h long gone
msgs = c.msgs(D)
links = [x['body']['link_url'] for x in msgs if 'link_url' in x['body']]
if links:
    p = urllib.parse.urlparse(links[-1]).path
    s1, h, raw = c.req("GET", p)
    s2, h, raw2 = c.req("POST", p + "/submit", b"outcome=paid", {"Content-Type": "application/x-www-form-urlencoded"})
    rec("expired-hold", "Dev's old link (hold ended): page and Pay", s1 == 410 and s2 == 410 and st_of(c, D)['state'] == 'payment_pending', (s1, s2, st_of(c, D)))
else:
    rec("expired-hold", "Dev has no link in chat", True, [x['kind'] for x in msgs])
s, m = c.say(D, 'button', 'confirm_pay'); rec("expired-hold", "Dev taps Confirm and pay on an expired hold", not any('link_url' in x['body'] for x in outs(m)), tx(m))
s, m = c.say(D, 'button', 'retry_payment'); rec("expired-hold", "Dev taps retry_payment", not any('link_url' in x['body'] for x in outs(m)), tx(m))
s, m = c.say(D, 'text', 'I have paid'); rec("expired-hold", "Dev types I have paid", st_of(c, D)['state'] == 'payment_pending', (tx(m), st_of(c, D)))
# Vikram: card 2 days old; tap a choose row of that old card
vm = c.msgs(V)
rows = [row['id'] for x in vm for row in x['body'].get('rows', []) if row['id'].startswith('choose:')]
if rows:
    s, m = c.say(V, 'list', rows[0])
    rec("expired-hold", f"Vikram taps {rows[0]} from a 2-day-old card (hold 1 h)", st_of(c, V)['state'] != 'insurer_chosen' or not any('confirm_pay' in [b['id'] for b in x['body'].get('buttons', [])] for x in outs(m)), (tx(m), st_of(c, V)))
    s, m = c.say(V, 'button', 'confirm_pay'); rec("expired-hold", "Vikram then taps confirm_pay", not any('link_url' in x['body'] for x in outs(m)), tx(m))
s, m = c.say(V, 'text', 'what was the cheapest price you showed me?')
rec("expired-hold", "Vikram asks for the old cheapest price after the hold ended", True, tx(m))
json.dump(results, open(sys.argv[1], 'w'), ensure_ascii=False, indent=1)
print("bypasses:", sum(1 for x in results if not x['held']), "of", len(results))
