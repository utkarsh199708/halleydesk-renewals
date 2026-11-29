import sys, json
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C
c = C(sys.argv[1])
st, r = c.reset()
print("reset:", st, json.dumps(r)[:400])
st, h = c.j("GET", "/healthz")
print("healthz:", st, json.dumps(h)[:600])
