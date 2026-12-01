"""Re-check the open items of the round-2 report on current main: R2-1 (latency growth), R2-2 (POSP line),
R2-4 ("after a loan is closed"), R2-6 (Remind me later before any card)."""
import sys, json, time, threading, re
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C, outs
c = C(sys.argv[1])

# R2-1: latency of each turn over 12 questions, a tap, and /healthz while a turn runs
c.reset(); ids = c.ids(); R = ids['Rohan Mehta']
c.remind(R); c.say(R, 'button', 'see_options')
qs = ["why is SBI General cheaper, what do I lose?", "which one should I take?", "what is my NCB now?", "can you give me a discount?"] * 3
for i, q in enumerate(qs, 1):
    t0 = time.monotonic(); st, s = c.say(R, 'text', q); dt = time.monotonic() - t0
    print(f"R2-1 question {i:>2}: {dt:5.2f} s  status {st}  replies {len(outs(s))}")
t0 = time.monotonic(); st, s = c.say(R, 'button', 'help_me_choose'); print(f"R2-1 tap help_me_choose: {time.monotonic() - t0:5.2f} s status {st}")
box = {}
def q13():
    t0 = time.monotonic(); c.say(R, 'text', 'which one should I take?'); box['q'] = time.monotonic() - t0
th = threading.Thread(target=q13); th.start(); time.sleep(0.05)
t0 = time.monotonic(); st, h = c.j("GET", "/healthz"); box['h'] = time.monotonic() - t0
th.join()
print(f"R2-1 question 13: {box['q']:.2f} s; /healthz during it: {box['h']:.2f} s")

# R2-2: POSP line on the main journey's policy message
c.reset(); ids = c.ids(); R = ids['Rohan Mehta']
c.remind(R); st, s = c.say(R, 'button', 'see_options')
card = [m['body'] for m in outs(s) if m['body'].get('rows')][-1]
sbi = [r['id'] for r in card['rows'] if 'SBI' in r['title']][0]
st, s = c.say(R, 'list', sbi)
summary = [m['body'].get('text', '') for m in outs(s)][-1]
st, s = c.say(R, 'button', 'confirm_pay')
link = [m['body']['link_url'] for m in outs(s) if 'link_url' in m['body']][0]
from urllib.parse import urlparse
p = urlparse(link).path
c.req("POST", p + "/submit", b"outcome=paid", {"Content-Type": "application/x-www-form-urlencoded"})
time.sleep(1)
pol = [m for m in c.msgs(R) if 'document_url' in m['body']][-1]
print("R2-2 summary card names POSP:", 'POSP' in summary)
print("R2-2 policy message template:", pol['template_name'], "| names POSP:", 'POSP' in pol['body']['text'])
print("R2-2 policy message text:", pol['body']['text'].replace('\n', ' / ')[:500])

# R2-4: "after a loan is closed" to an owner with no loan
c.reset(); ids = c.ids(); R = ids['Rohan Mehta']
c.remind(R); c.say(R, 'button', 'see_options')
st, s = c.say(R, 'text', "please remove the bank's name from my policy")
print("R2-4:", [m['body'].get('text', '')[:200] for m in outs(s)])

# R2-6: Remind me later before any card, then 'sold'
c.reset(); ids = c.ids(); R = ids['Rohan Mehta']
st, s1 = c.say(R, 'button', 'remind_later')
st, s2 = c.say(R, 'list', 'sold')
d = c.detail(R); r = d.get('renewal') or d
print("R2-6: first tap ->", [m['body'].get('text', '')[:100] for m in outs(s1)], "| then 'sold' ->", [m['body'].get('text', '')[:120] for m in outs(s2)], "| state", r.get('state'), r.get('closed_reason'))
