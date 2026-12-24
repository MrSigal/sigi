import json,urllib.request as u
def g(url):
    try: return u.urlopen(u.Request(url,headers={"User-Agent":"lab"}),timeout=40).read().decode("utf-8","replace")
    except Exception as e: print(url,"ERR",e); return "null"
for r in json.loads(g("https://api.github.com/repos/ggml-org/whisper.cpp/releases?per_page=4")) or []:
    print(r["tag_name"],r["published_at"])
    for a in r["assets"]: print("   ",a["name"],a["size"],a.get("digest"))
m="ivrit-ai/zipformer2-66m-streaming-he"
d=json.loads(g(f"https://huggingface.co/api/models/{m}?blobs=true"))
print(d.get("sha"),d.get("gated"),d.get("cardData"))
for s in d["siblings"]: print("  ",s["rfilename"],s.get("size"),(s.get("lfs") or {}).get("sha256"))
print(g(f"https://huggingface.co/{m}/raw/main/README.md")[:9000])
print(g("https://huggingface.co/datasets/google/fleurs/raw/main/data/he_il/dev.tsv")[:900])
print(g("https://huggingface.co/api/datasets/ivrit-ai/turbo-benchmark/tree/main?recursive=true")[:1500])
print(g("https://huggingface.co/api/datasets/ivrit-ai/audio-v2-40s")[:1500])
