import json, urllib.request, urllib.parse, urllib.error, os, re, time
from http.cookiejar import CookieJar
class C:
    def __init__(s, base, code="throwaway-rr11"):
        s.base=base.rstrip('/'); s.op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        s.req("POST","/login",urllib.parse.urlencode({"code":code}).encode(),{"Content-Type":"application/x-www-form-urlencoded"})
    def req(s,m,p,b=None,h=None,t=90):
        r=urllib.request.Request(p if p.startswith('http') else s.base+p,data=b,method=m,headers=h or {})
        try:
            with s.op.open(r,timeout=t) as x: return x.status, dict(x.headers), x.read()
        except urllib.error.HTTPError as e: return e.code, dict(e.headers), e.read()
    def j(s,m,p,d=None,t=90):
        b=None if d is None else json.dumps(d).encode()
        st,_,raw=s.req(m,p,b,{"Content-Type":"application/json"} if b else {},t)
        try: return st, json.loads(raw)
        except Exception: return st, raw.decode('utf-8','replace')[:500]
    def reset(s):
        st, b = s.j("POST","/api/demo/reset",t=180)
        if st != 200 or not isinstance(b, dict) or not b.get('ok'):
            raise SystemExit(f"RESET FAILED on {s.base}: {st} {b}")
        return st, b
    def ids(s):
        _,b=s.j("GET","/api/console/renewals"); return {r['owner_name']:r['id'] for r in b['rows']}
    def say(s,rid,kind,v):
        d={"kind":"text","text":v} if kind=="text" else {"kind":kind,"id":v}
        return s.j("POST",f"/api/sim/conversations/{rid}/inbound",d)
    def msgs(s,rid,after=0): return s.j("GET",f"/api/sim/conversations/{rid}/messages?after={after}")[1]
    def remind(s,rid): return s.j("POST",f"/api/console/renewals/{rid}/remind")
    def detail(s,rid): return s.j("GET",f"/api/console/renewals/{rid}")[1]
    def msg(s,mid): return s.j("GET",f"/api/console/messages/{mid}")[1]
def outs(sent): return [m for m in (sent if isinstance(sent,list) else []) if m.get('direction')=='out']
