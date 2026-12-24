import json,os,sys,time,wave,threading,types,subprocess,urllib.request,uuid
from concurrent.futures import ThreadPoolExecutor
import numpy as np
sys.path.insert(0,os.getcwd()); mode,C=sys.argv[1],sys.argv[2]; NEW=mode=="ears"; mode="ears" if mode=="before" else mode; A=sys.argv[3:]
I=json.load(open(C+"/index.json",encoding="utf-8")); R=16000
def pcm(i):
    with wave.open(f"{C}/{i}.wav") as w: return np.frombuffer(w.readframes(w.getnframes()),np.int16)
def out(name,i,text,ms,**k): print("RES",json.dumps(dict(n=name,i=i,t=text,ms=round(ms),**k),ensure_ascii=False),flush=True)
if mode=="google":
    import speech_recognition as sr
    rec=sr.Recognizer(); rec.operation_timeout=10
    def one(name,i,x):
        for k in range(3):
            t=time.time()
            try:
                r=rec.recognize_google(sr.AudioData(x.tobytes(),R,2),language="he-IL",show_all=True); a=r.get("alternative",[]) if isinstance(r,dict) else []
                return out(name,i,a[0]["transcript"] if a else "",(time.time()-t)*1e3,alt=[q["transcript"] for q in a[1:4]],conf=a[0].get("confidence") if a else None)
            except Exception as e: err=repr(e); time.sleep(2)
        out(name,i,"",0,err=err)
    def gain(x):
        f=x.astype(np.float32); n=len(f)//320; l=np.percentile(np.sqrt((f[:n*320].reshape(n,320)**2).mean(1)),90); return np.clip(f*min(20,max(.3,3000/max(l,1))),-32768,32767).astype(np.int16)
    with ThreadPoolExecutor(3) as p:
        for d in I: x=pcm(d["id"]); p.submit(one,"g_raw",d["id"],x); p.submit(one,"g_gain",d["id"],gain(x))
if mode=="zip":
    m=A[0]
    if os.path.exists("sigi/stt.py"):
        from sigi import stt
        from pathlib import Path
        for name,th,beam,hot in (("m_h8",4,4,.8),("m_h8b6",4,6,.8),("m_h0",4,4,0)):
            e=stt.Hebrew(Path(m),threads=th); e.BEAM,e.HOT=beam,hot
            for d in I:
                x=pcm(d["id"]); q=e.begin(); t=time.time(); q.hear(x[:-8000]); full=(time.time()-t)*1e3; t=time.time(); f=q.finish(x); ms=(time.time()-t)*1e3
                out(name,d["id"],f[0][0] if f else "",ms,alt=[c for c,_ in f[1:]],full=round(full+ms),sure=[round(c,3) for _,c in f])
if mode=="whisper":
    exe,model,name=A; p=subprocess.Popen([exe,"-m",model,"--port","8123","-l","he","-t","4","-nt"],stdout=open("w.log","w"),stderr=subprocess.STDOUT)
    def ask(x,**f):
        import io
        b=io.BytesIO(); w=wave.open(b,"wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(R); w.writeframes(x.tobytes()); w.close()
        B=uuid.uuid4().hex; body=b"".join(f'--{B}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in f.items())+f'--{B}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n\r\n'.encode()+b.getvalue()+f"\r\n--{B}--\r\n".encode()
        return json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8123/inference",body,{"Content-Type":"multipart/form-data; boundary="+B}),timeout=120))["text"].strip()
    for _ in range(90):
        time.sleep(1)
        try: ask(np.zeros(R,np.int16)); break
        except Exception as e: err=e
    else: print(err,open("w.log").read()[-3000:])
    for d in I:
        x=pcm(d["id"]); 
        for v,f in (("",{}),):
            t=time.time(); ctx=min(1500,int(len(x)/R*50)+100)
            try: out(name+v,d["id"],ask(x,temperature="0",audio_ctx=ctx,**f),(time.time()-t)*1e3)
            except Exception as e: out(name+v,d["id"],"",0,err=repr(e))
    p.kill()
if mode=="ears":
    sh,n=map(int,A)
    fl=np.random.default_rng(1).normal(0,12,R*20).astype(np.int16)
    class SD:
        script=np.zeros(0,np.int16); pos=0
        def InputStream(s,callback,blocksize,**k):
            class T:
                def start(q): threading.Thread(target=q.run,daemon=True).start()
                def run(q):
                    t=time.monotonic(); i=0
                    while True:
                        t+=.08; time.sleep(max(0,t-time.monotonic())); c=s.script[s.pos:s.pos+blocksize]; s.pos+=blocksize
                        if len(c)<blocksize: i=(i+1)%200; c=fl[i*blocksize:(i+1)*blocksize]
                        callback(c.reshape(-1,1).copy(),blocksize,None,None)
                def abort(q): pass
                close=abort
            return T()
        def _terminate(s): pass
        _initialize=_terminate
        def play(s,*a): pass
        wait=play
    sd=SD(); sys.modules["sounddevice"]=sd
    from sigi import ears as E
    e=E.Ears(); t=time.time()
    while NEW and not e.writer.model and time.time()-t<200: time.sleep(.2)
    print("model after",round(time.time()-t,1),flush=True)
    import psutil; print("memory MB",psutil.Process().memory_info().rss>>20)
    for d in I[sh::n]:
        x=pcm(d["id"]); e.ref_level=0; e.noise=None; e._history.clear(); e.flush()
        a=np.abs(x.astype(float)); w=np.convolve(a,np.ones(800)/800,"same"); end=np.nonzero(w>w.max()*.08)[0][-1]
        L=np.resize(x[:9000],R*2) if d['cond']!='junk' else fl[:R*2]; sd.script,sd.pos=np.concatenate([L,x]),0
        for _ in range(20): e.read()
        try:
            if hasattr(e,"sentence"):
                T=time.time(); q=e.sentence(lambda: time.time()-T<8); t,e.last_alternatives=q.job.result() if q else (None,()); e.last_pcm=q.pcm if q else None
            else: t=e.listen(5)
        except Exception as q: t="ERR "+repr(q)
        late=(sd.pos-2*R-end)/R; sent=0 if e.last_pcm is None else len(e.last_pcm)/R
        out("NEW" if NEW else "BEFORE",d["id"],t or "",late*1e3,sent=round(sent,2),dur=round(len(x)/R,2),alt=list(getattr(e,"last_alternatives",())))
        time.sleep(.2)
    os._exit(0)

if mode=="junk":
    import asyncio,types
    sys.modules["sounddevice"]=types.SimpleNamespace(InputStream=lambda **k:types.SimpleNamespace(start=lambda:0,abort=lambda:0,close=lambda:0),_terminate=lambda:0,_initialize=lambda:0)
    from sigi import ears as E; import edge_tts, imageio_ffmpeg
    e=E.Ears(); t=time.time()
    while not e.writer.model and time.time()-t<200: time.sleep(.2)
    g=np.random.default_rng(9); n=3*R; t=np.arange(n)/R; z=np.zeros(n)
    J=dict(silence=z,hiss=g.normal(0,900,n),hum=2500*np.sin(2*np.pi*100*t)+1200*np.sin(2*np.pi*300*t),tune=2500*sum(np.sin(2*np.pi*f*t)*(np.floor(t*4)%3==k) for k,f in enumerate((330,440,550))))
    c=z.copy()
    for p in g.integers(0,n-800,14): c[p:p+800]+=g.normal(0,6000,800)*np.exp(-np.arange(800)/90)
    J["clicks"]=c; b=z.copy(); b[9000:15000]=g.normal(0,1500,6000)*np.hanning(6000); J["breath"]=b; b=z.copy(); b[9000:12000]=np.cumsum(g.normal(0,1,3000))*np.exp(-np.arange(3000)/900)*150; J["cough"]=b
    async def say(s,v): return b"".join([c["data"] async for c in edge_tts.Communicate(s,v).stream() if c["type"]=="audio"])
    for i,s in enumerate(["The weather tomorrow will be mostly sunny with a light wind","And that is why the company decided to sell its shares"]):
        for v in ("en-US-GuyNeural","en-US-JennyNeural"):
            m=asyncio.run(say(s,v)); J[f"tv{i}{v[6]}"]=np.frombuffer(subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-i","pipe:0","-f","s16le","-ac","1","-ar","16000","pipe:1"],input=m,stdout=subprocess.PIPE).stdout,np.int16)
    for k,x in J.items():
        x=np.clip(x+g.normal(0,12,len(x)),-32768,32767).astype(np.int16).tobytes()
        try: gg=[a["transcript"] for a in e._ask(x)][:2]
        except Exception as q: gg=repr(q)
        print("JUNK",k,"| result",e.writer.transcribe(x),"| google",gg,"| local",e.writer._local(x)[:2],flush=True)
    print("HF part files",[p.name for p in (E.HERE/"data"/"models").rglob("*")]); os._exit(0)
