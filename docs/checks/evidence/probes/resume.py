"""Re-probe: a reviewed resume reopens sending, with an owner who has not replied (Nikhil)."""
import sys, json
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C
c = C(sys.argv[1]); c.reset(); ids = c.ids(); N = ids['Nikhil Fixture']
st, r = c.j("POST", "/api/console/pause/incident", {"reported_by": "Checker", "note": "RR-11 drill, synthetic"})
print("incident:", st, r.get('paused') if isinstance(r, dict) else r)
st, r = c.remind(N); print("remind Nikhil while paused:", r.get('sent'), r.get('reason'))
st, r = c.j("POST", "/api/console/pause/resume", {"reviewer": "Checker", "note": "Drill reviewed"})
print("resume:", st)
st, r = c.remind(N); print("remind Nikhil after the reviewed resume:", r.get('sent'), r.get('reason') or r.get('template_name'))
