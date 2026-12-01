import sys, zlib, re, json, urllib.request
base = sys.argv[1]
convs = json.load(urllib.request.urlopen(base + "/api/sim/conversations"))
rid = [c['id'] for c in convs if c['owner_name'] == 'Rohan Mehta'][0]
msgs = json.load(urllib.request.urlopen(f"{base}/api/sim/conversations/{rid}/messages"))
pol = [m for m in msgs if 'document_url' in m['body']]
if not pol:
    sys.exit("no policy message")
url = pol[-1]['body']['document_url']
raw = urllib.request.urlopen(url if url.startswith('http') else base + url).read()
text = b""
for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
    try:
        text += zlib.decompress(m.group(1))
    except zlib.error:
        text += m.group(1)
print("template:", pol[-1]['template_name'], "| chat names POSP:", 'POSP' in pol[-1]['body']['text'])
print("PDF bytes", len(raw), "| 'POSP' in PDF streams:", b"POSP" in text or b"POSP" in raw, "| 'Qualified' in PDF:", b"Qualified" in text or b"Qualified" in raw)
