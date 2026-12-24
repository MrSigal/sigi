import asyncio,csv,io,json,os,random,subprocess,sys,tarfile,urllib.request,wave
import numpy as np, edge_tts, imageio_ffmpeg
SEM=asyncio.Semaphore(4); R=16000; out=sys.argv[1]; os.makedirs(out,exist_ok=True); H=os.path.dirname(__file__)
S=open(H+"/sentences.txt",encoding="utf-8").read().split("\n"); S=[s for s in S if s]; NS=len(S); S+=[s for s in open(H+"/heldout.txt",encoding="utf-8").read().split("\n") if s]
def dec(b):
    p=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-i","pipe:0","-f","s16le","-ac","1","-ar","16000","pipe:1"],input=b,stdout=subprocess.PIPE,check=True,timeout=60)
    return np.frombuffer(p.stdout,np.int16).astype(np.float32)
async def tts(t,v,r):
    for k in range(9):
        try:
            async def go(): return b"".join([c["data"] async for c in edge_tts.Communicate(t,v,rate=r).stream() if c["type"]=="audio"])
            async with SEM: b=await asyncio.wait_for(go(),15)
            if b: return dec(b)
        except Exception as e: print("tts",repr(e),flush=True); await asyncio.sleep(2)
def band(x,lo,hi):
    f=np.fft.rfft(x); q=np.fft.rfftfreq(len(x),1/R); f*=1/(1+np.exp((lo-q)/(lo*.08+1)))*1/(1+np.exp((q-hi)/(hi*.05))); return np.fft.irfft(f,len(x))
def room(x,g,rt=.45,wet=.5):
    n=int(rt*R); h=g.normal(0,1,n)*np.exp(-6.9*np.arange(n)/n); h/=np.sqrt((h**2).sum()); h*=wet; h[0]=1
    m=len(x)+n; return np.fft.irfft(np.fft.rfft(x,m)*np.fft.rfft(h,m),m)
def noise(n,g):
    w=np.fft.rfft(g.normal(0,1,n)); q=np.fft.rfftfreq(n,1/R); w*=1/np.maximum(q,60)**.7; x=np.fft.irfft(w,n); return x/x.std()
def level(x): 
    a=np.abs(x); return np.sqrt((x[a>a.max()*.05]**2).mean())
def cond(x,c,g):
    x=x/level(x)*2500; pad=lambda y:np.concatenate([np.zeros(int(.7*R)),y,np.zeros(int(.3*R))]); y=pad(x); fl=12
    if c=="room": y=room(y,g)
    if c=="noise": y=y+noise(len(y),g)*2500*10**(-10/20)
    if c=="quiet": y=y*10**(-24/20); fl=8
    if c=="clipped": y=y*10
    if c=="headset": y=band(y,300,3400)
    if c=="laptop": y=band(room(y,g,.6,.8),220,7000)*.4; y=y+noise(len(y),g)*1000*10**(-14/20)
    return np.clip(y+g.normal(0,fl,len(y)),-32768,32767).astype(np.int16)
def save(n,x):
    with wave.open(f"{out}/{n}.wav","wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(R); w.writeframes(x.tobytes())
def pub(i):
    import base64
    b=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-i",f"{out}/{i}.wav","-f","flac","-compression_level","8","pipe:1"],stdout=subprocess.PIPE,stdin=subprocess.DEVNULL,check=True).stdout
    b=base64.b64encode(b).decode()
    for k in range(0,len(b),30000): print("WAV",i,b[k:k+30000])
async def main():
    idx=[]; bad=["room","noise","quiet","clipped","headset","laptop"]
    V=["he-IL-AvriNeural","he-IL-HilaNeural"]
    X=await asyncio.gather(*[tts(s,V[i%2],["+0%","+20%","-10%","+35%"][i//2%4]) for i,s in enumerate(S)])
    Y=await asyncio.gather(*[tts(s,V[1-i%2],["+15%","+0%","+30%"][i%3]) for i,s in enumerate(S)])
    print("tts done",flush=True)
    for i,s in enumerate(S):
        x,y=X[i],Y[i]
        if x is None or y is None: print("MISSING",i); continue
        for k,(a,c) in enumerate([(x,"clean"),(y,bad[i%6]),(x,bad[(i+1+i//6)%6])]):
            n=f"s{i:02d}{k}" if i<NS else f"h{i-NS:02d}{k}"; save(n,cond(a,c,np.random.default_rng(i*10+k))); idx.append(dict(id=n,ref=s,cond=c))
    u="https://huggingface.co/datasets/google/fleurs/resolve/main/data/he_il/"
    rows=[r.split("\t") for r in urllib.request.urlopen(u+"dev.tsv",timeout=60).read().decode().split("\n") if r]
    want={}; seen=set()
    for r in rows:
        if r[0] not in seen and int(r[5])<R*13: seen.add(r[0]); want[r[1]]=r[3]
        if len(want)==50: break
    t=tarfile.open(fileobj=io.BytesIO(urllib.request.urlopen(u+"audio/dev.tar.gz",timeout=60).read()))
    for m in t:
        n=os.path.basename(m.name)
        if n in want:
            x=dec(t.extractfile(m).read()); g=np.random.default_rng(len(idx)); i=f"f{len(idx)}"
            y=np.concatenate([np.zeros(int(.7*R)),x/max(1,level(x))*2500,np.zeros(int(.3*R))])
            save(i,np.clip(y+g.normal(0,12,len(y)),-32768,32767).astype(np.int16)); idx.append(dict(id=i,ref=want[n],cond="real"))
    json.dump(idx,open(out+"/index.json","w",encoding="utf-8"),ensure_ascii=False); [pub(d["id"]) for d in idx]; print("IDX",json.dumps(idx,ensure_ascii=False))
asyncio.run(main())
