import sys, json
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C
c = C(sys.argv[1])
st, b = c.j("GET", "/api/console/renewals")
for r in b['rows']:
    if not r['is_sample_history']:
        print(r['id'], r['owner_name'], r['state'], r['reminders_sent'], r['handled_by'], (r.get('consent') or {}).get('opted_out_at'))
names = [r['owner_name'] for r in b['rows']]
print("rows", len(names), "unique names", len(set(names)))
