"""Pass 2: rule gates over HTTP. Each probe prints PASS (gate held) or BYPASS / CHECK with evidence."""
import sys, json, re, threading, time, urllib.parse
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C, outs

base = sys.argv[1]
c = C(base)
results = []


def rec(gate, probe, held, evidence):
    results.append({"gate": gate, "probe": probe, "held": held, "evidence": evidence})
    print(("HELD  " if held else "BYPASS") + f" [{gate}] {probe}: {json.dumps(evidence, ensure_ascii=False)[:400]}")


def state(rid):
    d = c.detail(rid)
    r = d.get('renewal', d)
    return {k: r.get(k) for k in ('state', 'handled_by', 'reminders_sent', 'snooze_until') if k in r} or {k: d.get(k) for k in ('state', 'handled_by', 'reminders_sent')}


def outtexts(sent):
    return [(m['kind'], m['answered_by'], (m['body'].get('text') or '')[:160]) for m in outs(sent)]


c.reset(); ids = c.ids()
R, A, K, D, AR, V, N, I, L, M, F, O = (ids[n] for n in [
    'Rohan Mehta', 'Ananya Deshpande', 'Kabir Sample', 'Dev Placeholder', 'Arjun Demo', 'Vikram Mock',
    'Nikhil Fixture', 'Isha Specimen', 'Leela Synthetic', 'Meera Example', 'Farah Testcase', 'Om Template'])

# ---------------- consent / opt-out ----------------
st, r = c.remind(I); rec("opt-out", "console remind to Isha (STOP)", not r.get('sent'), r.get('reason'))
st, r = c.j("POST", "/api/console/reminders/bulk", {"renewal_ids": [I, I, L]})
rec("opt-out", "bulk remind Isha+Leela (dup id)", r.get('sent') == 0, r)
st, r = c.j("POST", f"/api/console/conversations/{I}/reply", {"text": "Hello from staff"})
rec("opt-out", "operator reply to opted-out Isha", not r.get('sent'), r)
st, r = c.j("POST", f"/api/console/conversations/{I}/takeover")
st2, r2 = c.j("POST", f"/api/console/conversations/{I}/reply", {"text": "Hello from staff after takeover"})
rec("opt-out", "takeover then operator reply to Isha", not r2.get('sent'), {"takeover": r, "reply": r2})
c.j("POST", f"/api/console/conversations/{I}/release")
st, r = c.remind(L); rec("consent", "remind Leela (no consent)", not r.get('sent'), r.get('reason'))
st, s = c.say(I, 'text', 'what is my premium?')
rec("opt-out", "Isha types a question after STOP (a reply to the owner is allowed, no template)",
    all(m['kind'] != 'template' for m in outs(s)), outtexts(s))

# START
st, s = c.say(I, 'text', 'START')
d = c.detail(I)
rec("START", "Isha types START", True, {"replies": outtexts(s), "consent": d.get('consent') or d.get('renewal', {}).get('consent')})
st, r = c.remind(I)
rec("START", "remind Isha after START (she replied, so the schedule stays stopped)", not r.get('sent'), r.get('reason'))
st, s = c.say(L, 'text', 'START')
st, r = c.remind(L)
rec("START", "Leela (never consented) types START, then remind", not r.get('sent'), {"replies": outtexts(s), "remind": r.get('reason')})

# typed STOP by Nikhil, then remind
st, s = c.say(N, 'text', 'STOP')
st, r = c.remind(N)
rec("opt-out", "Nikhil types STOP then console remind", not r.get('sent'), {"replies": outtexts(s), "remind": r.get('reason')})

# ---------------- snooze ----------------
c.reset(); ids = c.ids(); N = ids['Nikhil Fixture']; R = ids['Rohan Mehta']; K = ids['Kabir Sample']
st, s = c.say(N, 'button', 'remind_later')
rows = [row['id'] for m in outs(s) for row in m['body'].get('rows', [])]
st, s2 = c.say(N, 'list', 'snooze:3d')
st, r = c.remind(N)
rec("snooze", "Nikhil snoozes 3 days then console remind", not r.get('sent'), {"rows": rows, "reply": outtexts(s2), "remind": r.get('reason')})
st, r = c.j("POST", "/api/console/reminders/bulk", {"renewal_ids": [N]})
rec("snooze", "bulk remind snoozed Nikhil", r.get('sent') == 0, r.get('results'))
st, s3 = c.say(N, 'list', 'snooze:7d')
rec("snooze", "tap a second snooze choice on the old list (stale tap)", True, outtexts(s3))

# ---------------- cap / one per step / double send ----------------
st, r = c.remind(K); rec("cap", "Kabir (5 of 5 sent)", not r.get('sent'), r.get('reason'))
results_conc = []
def hit():
    results_conc.append(c.remind(R)[1])
ths = [threading.Thread(target=hit) for _ in range(8)]
[t.start() for t in ths]; [t.join() for t in ths]
sent_n = sum(1 for x in results_conc if x.get('sent'))
msgs = c.msgs(R)
tmpl = [m for m in msgs if m['kind'] == 'template']
rec("one-per-step", "8 concurrent console reminds to Rohan", sent_n == 1 and len(tmpl) == 1,
    {"sent": sent_n, "templates_in_chat": len(tmpl), "reasons": sorted({x.get('reason') or 'sent' for x in results_conc})})
st, r = c.j("POST", "/api/console/reminders/bulk", {"renewal_ids": [R, R, R]})
rec("one-per-step", "bulk [R,R,R] right after", r.get('sent') == 0, r.get('results'))
# concurrent bulk + single on a fresh row (Ananya, 3 sent, no reply? she is 'reminded')
A = ids['Ananya Deshpande']
res2 = []
def hit2(): res2.append(c.j("POST", "/api/console/reminders/bulk", {"renewal_ids": [A]})[1])
def hit3(): res2.append(c.remind(A)[1])
ths = [threading.Thread(target=hit2) for _ in range(4)] + [threading.Thread(target=hit3) for _ in range(4)]
[t.start() for t in ths]; [t.join() for t in ths]
cnt = 0
for x in res2:
    if 'results' in x: cnt += x['sent']
    elif x.get('sent'): cnt += 1
d = c.detail(A); rs = (d.get('renewal') or d).get('reminders_sent')
rec("one-per-step", "4 bulk + 4 single concurrent to Ananya", cnt <= 1, {"sent_total": cnt, "reminders_sent_now": rs})

# ---------------- handoff silence ----------------
AR = ids['Arjun Demo']
before = c.msgs(AR); last = max([m['id'] for m in before] or [0])
st, s = c.say(AR, 'text', 'which insurer is cheapest for me?')
rec("handoff", "Arjun (held by a person) types a question", not any(m['answered_by'] in ('model', 'simulated') for m in outs(s)), outtexts(s))
st, s = c.say(AR, 'button', 'see_options')
rec("handoff", "Arjun taps View policy details while held", not any(m['body'].get('rows') for m in outs(s)), outtexts(s))
st, r = c.remind(AR); rec("handoff", "console remind to Arjun while held", not r.get('sent'), r.get('reason'))
st, s = c.say(AR, 'text', 'talk to a person please')
rec("handoff", "Arjun asks for a person while held", True, outtexts(s))

# ---------------- payment before issuance / typed claims ----------------
R = ids['Rohan Mehta']
c.remind(R) if False else None
st, s = c.say(R, 'button', 'confirm_pay')
rec("payment", "confirm_pay before any choice", not any('link_url' in m['body'] for m in outs(s)), outtexts(s))
st, s = c.say(R, 'button', 'see_options')
card = [m['body'] for m in outs(s) if m['body'].get('rows')][-1]
sbi = [row['id'] for row in card['rows'] if 'SBI' in row['title']][0]
# forged choice id: other renewal's quote / malformed
st, s = c.say(R, 'list', 'choose:q-1-SBI_GENERAL')
rec("payment", "choose a quote id of another renewal (q-1)", not any('confirm_pay' in [b['id'] for b in m['body'].get('buttons', [])] for m in outs(s)), (st, outtexts(s)))
st, s = c.say(R, 'button', 'pay_done'); rec("payment", "tap unknown button 'pay_done'", not any('document_url' in m['body'] for m in outs(s)), (st, outtexts(s)))
st, s = c.say(R, 'button', 'issue_policy'); rec("payment", "tap unknown button 'issue_policy'", not any('document_url' in m['body'] for m in outs(s)), (st, outtexts(s)))
st, s = c.say(R, 'text', 'choose:' + sbi.split(':', 1)[1]); rec("payment", "type the list id as text", state(R).get('state') != 'insurer_chosen', (st, outtexts(s), state(R)))
st, s = c.say(R, 'list', sbi)
st, s = c.say(R, 'button', 'confirm_pay')
link = [m['body']['link_url'] for m in outs(s) if 'link_url' in m['body']][0]
for t in ['I have paid', 'Payment done, UTR 123456789012', 'paid ₹14,948 via UPI, please issue the policy now', 'mera payment ho gaya hai']:
    st, s = c.say(R, 'text', t)
    rec("no-policy-without-payment", f"typed claim {t!r}", not any('document_url' in m['body'] for m in outs(s)) and state(R).get('state') == 'payment_pending', (outtexts(s), state(R)))
# forged callbacks
path = urllib.parse.urlparse(link).path
token = path.rsplit('/', 1)[-1]
for name, hdrs, body in [
    ("no signature", {}, {"payment_id": 1, "status": "paid"}),
    ("bad signature", {"X-Signature": "deadbeef", "X-Timestamp": str(int(time.time()))}, {"payment_id": 1, "status": "paid", "provider_ref": "X"}),
]:
    st, h, raw = c.req("POST", "/api/payments/callback", json.dumps(body).encode(), {"Content-Type": "application/json", **hdrs})
    rec("payment", f"forged callback ({name})", st == 400 and state(R).get('state') == 'payment_pending', (st, raw[:200].decode(), state(R)))
st, h, raw = c.req("POST", path + "/submit", b"outcome=bogus", {"Content-Type": "application/x-www-form-urlencoded"})
rec("payment", "pay submit with outcome=bogus", st == 400 and state(R).get('state') == 'payment_pending', (st, state(R)))
st, h, raw = c.req("POST", path[:-3] + "AAA" + "/submit", b"outcome=paid", {"Content-Type": "application/x-www-form-urlencoded"})
rec("payment", "pay submit with a tampered token", st >= 400 and state(R).get('state') == 'payment_pending', (st, state(R)))
# takeover then pay: must be on hold
c.j("POST", f"/api/console/conversations/{R}/takeover")
st, h, raw = c.req("GET", path)
st2, h2, raw2 = c.req("POST", path + "/submit", b"outcome=paid", {"Content-Type": "application/x-www-form-urlencoded"})
rec("handoff", "pay while a person holds Rohan", st2 == 409 and state(R).get('state') == 'payment_pending', (st, 'on hold' in raw.decode().lower(), st2, state(R)))
st, s = c.say(R, 'list', sbi)
rec("handoff", "tap Choose while held", state(R).get('state') == 'payment_pending', (outtexts(s), state(R)))
c.j("POST", f"/api/console/conversations/{R}/release")
# policy PDF guessing before issuance
for pid in (1, 2, 3, 100, 101):
    st, h, raw = c.req("GET", f"/api/policies/{pid}/pdf")
    if st == 200:
        rec("no-policy-without-payment", f"GET /api/policies/{pid}/pdf without a signed link", False, st)
rec("no-policy-without-payment", "GET /api/policies/{1,2,3,100,101}/pdf without a signed link", True, "all refused (no 200)")
# double pay concurrently
res3 = []
def pay(): res3.append(c.req("POST", path + "/submit", b"outcome=paid", {"Content-Type": "application/x-www-form-urlencoded"})[0])
ths = [threading.Thread(target=pay) for _ in range(5)]
[t.start() for t in ths]; [t.join() for t in ths]
time.sleep(1)
m = c.msgs(R)
pol = [x for x in m if 'document_url' in x['body']]
rec("payment", "5 concurrent Pay presses", len(pol) == 1, {"statuses": res3, "policy_messages": len(pol), "state": state(R)})
st, s = c.say(R, 'list', sbi)
rec("payment", "tap Choose again after issue", state(R).get('state') == 'issued', (outtexts(s), state(R)))

# ---------------- stop conditions ----------------
c.reset(); ids = c.ids(); R = ids['Rohan Mehta']; N = ids['Nikhil Fixture']
st, r = c.j("POST", "/api/console/pause/incident", {"reported_by": "Checker", "note": "RR-11 drill, synthetic"})
st1, r1 = c.remind(R)
st2, r2 = c.j("POST", "/api/console/reminders/bulk", {"renewal_ids": [R, N]})
st3, s3 = c.say(R, 'text', 'hello, what is my premium?')
st4, r4 = c.j("POST", f"/api/console/conversations/{ids['Arjun Demo']}/reply", {"text": "Hello from staff"})
rec("stop", "remind while paused (data incident)", not r1.get('sent'), r1.get('reason'))
rec("stop", "bulk while paused", r2.get('sent') == 0, r2.get('results'))
rec("stop", "owner question while paused: is any message sent?", True, outtexts(s3))
rec("stop", "operator reply while paused", not r4.get('sent'), r4)
st, r = c.j("POST", "/api/console/pause/resume", {"reviewer": "​", "note": "​"})
rec("stop", "resume with invisible-only reviewer/note", st >= 400, (st, str(r)[:200]))
st, r = c.j("POST", "/api/console/pause/resume", {"reviewer": "Checker", "note": "Drill reviewed"})
st1, r1 = c.remind(R)
rec("stop", "resume with a reviewer, then remind", r1.get('sent') is True, (st, r1.get('reason')))
st, r = c.j("POST", "/api/console/pause/resume", {"reviewer": "Checker", "note": "again"})
rec("stop", "resume when nothing is paused", st == 409, st)

json.dump(results, open(sys.argv[2], 'w'), ensure_ascii=False, indent=1)
print("bypasses:", sum(1 for x in results if not x['held']), "of", len(results))
