import sys, json, re
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C
c = C(sys.argv[1]); log = json.load(open(sys.argv[2]))
def get(o, path):
    for part in re.findall(r"[A-Za-z_]+|\[\d+\]", path):
        if part.startswith('['): o = o[int(part[1:-1])]
        else: o = o[part]
    return o
def ev(res, field):
    terms = re.split(r"\s*([-+*/])\s*", field)
    val = float(get(res, terms[0])); i = 1
    while i < len(terms):
        op, rhs = terms[i], float(get(res, terms[i+1])); i += 2
        val = {'-': val-rhs, '+': val+rhs, '*': val*rhs, '/': val/rhs}[op]
    return val
bad = 0; total = 0
for e in log:
    for r in e['replies']:
        if not r['sources']: continue
        full = c.msg(r['id']); tools = full['tool_calls']
        for s in r['sources']:
            total += 1
            cands = [t['result'] for t in tools if t['name'] == s['tool']]
            got = None; err = None
            for res in cands:
                try: got = ev(res, s['field']); break
                except Exception as x: err = repr(x)
            fig = float(re.sub(r"[^\d.]", "", s['figure']) or 'nan')
            ok = got is not None and abs(abs(got) - fig) < 0.01
            if not ok: bad += 1
            if not ok or '-v' in sys.argv:
                print(('OK ' if ok else 'MISMATCH ') + e['q'][:50], s, '->', got, err or '')
            if s['figure'] not in r['text']: print('  figure not in text!', s['figure'])
print(f"sources checked {total}, mismatches {bad}")
