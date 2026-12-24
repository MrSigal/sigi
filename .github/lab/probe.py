import json,urllib.request as u,os,platform
def g(url,h={}):
    try: return u.urlopen(u.Request(url,headers={"User-Agent":"lab",**h}),timeout=40)
    except Exception as e: print(url,"ERR",e)
def j(url):
    r=g(url); return json.load(r) if r else None
seen=set()
for q in ("ivrit-ai ggml","whisper hebrew ggml","ivrit gguf whisper","whisper-large-v3-turbo-ivrit"):
    for m in j("https://huggingface.co/api/models?limit=50&search="+q.replace(" ","%20")) or []: seen.add(m["id"])
for m in j("https://huggingface.co/api/models?author=ivrit-ai&limit=100") or []:
    seen.add(m["id"])
print("\n".join(sorted(seen)))
for m in sorted(seen):
    if any(k in m.lower() for k in ("ggml","gguf")) or m in ("ivrit-ai/whisper-large-v3-turbo-ct2",):
        d=j(f"https://huggingface.co/api/models/{m}?blobs=true")
        if d:
            print(m,d.get("sha"),d.get("gated"),(d.get("cardData") or {}).get("license"))
            for s in d["siblings"]: print("    ",s["rfilename"],s.get("size"),(s.get("lfs") or {}).get("sha256"))
for t in ("https://huggingface.co/api/datasets/google/fleurs/tree/main/data/he_il?recursive=true","https://huggingface.co/api/datasets?author=ivrit-ai&limit=60"):
    for x in j(t) or []: print({k:x.get(k) for k in ("path","size","id","gated")})
r=g("https://huggingface.co/datasets/google/fleurs/resolve/main/data/he_il/test.tsv")
if r: print(r.read(1500).decode())
print(os.cpu_count(),platform.processor())
