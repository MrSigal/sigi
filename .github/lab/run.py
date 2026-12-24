import json,os,sys,time,wave,threading,types,subprocess,urllib.request,uuid
from concurrent.futures import ThreadPoolExecutor
import numpy as np
sys.path.insert(0,os.getcwd()); mode,C=sys.argv[1],sys.argv[2]; A=sys.argv[3:]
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
    import sherpa_onnx
    m=A[0]
    import onnxruntime as ort
    for f in ("encoder","decoder","joiner"):
        s=ort.InferenceSession(f"{m}/{f}.int8.onnx"); md=s.get_modelmeta().custom_metadata_map
        print(f,md,[(v.name,v.shape,v.type) for v in s.get_inputs()][:9],[(v.name,v.shape) for v in s.get_outputs()][:9])
    for name,kw in dict(z_greedy={},z_beam4=dict(decoding_method="modified_beam_search",max_active_paths=4)).items():
        rec=sherpa_onnx.OnlineRecognizer.from_transducer(tokens=m+"/tokens.txt",encoder=m+"/encoder.int8.onnx",decoder=m+"/decoder.int8.onnx",joiner=m+"/joiner.int8.onnx",model_type="zipformer2",num_threads=4,**kw)
        for d in I:
            x=pcm(d["id"]).astype(np.float32)/32768; t=time.time(); s=rec.create_stream(); s.accept_waveform(R,x); s.accept_waveform(R,np.zeros(int(1.5*R),np.float32)); s.input_finished()
            while rec.is_ready(s): rec.decode_stream(s)
            out(name,d["id"],rec.get_result(s),(time.time()-t)*1e3)
    if os.path.exists("sigi/stt.py"):
        from sigi import stt
        for th in (4,2):
            from pathlib import Path; e=stt.Hebrew(Path(m),threads=th)
            for d in I:
                x=pcm(d["id"]); t=time.time(); r=e.write(x); full=(time.time()-t)*1e3
                q=e.begin(); q.hear(x[:-8000]); t=time.time(); f=q.finish(x); out(f"mine{th}",d["id"],r[0] if r else "",(time.time()-t)*1e3,alt=r[1:],full=round(full),sure=[round(c,3) for _,c in f])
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
    e=E.Ears(); ready=getattr(e,"local_ready",None)
    if ready: print("local",ready(400))
    real=e._ask
    from sigi import stt; from pathlib import Path; hb=stt.Hebrew(Path("m"),4); pool=ThreadPoolExecutor(6)
    def var(name,i,p):
        t=time.time()
        try: a=real(p.tobytes()); out(name,i,a[0]["transcript"] if a else "",(time.time()-t)*1e3,alt=[q["transcript"] for q in a[1:4]],conf=a[0].get("confidence") if a else None)
        except Exception as q: out(name,i,"",0,err=repr(q))
    for d in I[sh::n]:
        x=pcm(d["id"]); e.ref_level=0; got=[]
        def ask(p,real=real,got=got):
            a=real(p); got.append([(q["transcript"],q.get("confidence")) for q in a[:3]]); return a
        e._ask=ask; e.flush(); end=0
        a=np.abs(x.astype(float)); w=np.convolve(a,np.ones(800)/800,"same"); end=np.nonzero(w>w.max()*.08)[0][-1]
        sd.script,sd.pos=np.concatenate([fl[:4000],x]),0
        try: t=e.listen(5)
        except Exception as q: t="ERR "+repr(q)
        late=(sd.pos-4000-end)/R; sent=0 if e.last_pcm is None else len(e.last_pcm)/R
        out("ears",d["id"],t or "",late*1e3,sent=round(sent,2),dur=round(len(x)/R,2),last=got[-1:] ,alt=getattr(e,"last_alternatives",None))
        P=e.last_pcm
        if P is not None:
            z=lambda s,v=0: np.concatenate([P,np.random.default_rng(3).normal(0,v,int(s*R)).astype(np.int16)])
            l=e.level_of(P); k=min(12,max(1,3000/max(l,1))); G=np.clip(z(.6).astype(float)*k,-32768,32767).astype(np.int16); B=np.concatenate([np.zeros(4000,np.int16),z(.6)])
            fs=[pool.submit(var,n,d["id"],q) for n,q in dict(c_p0=P,c_p3=z(.3),c_p6=z(.6),c_p10=z(1.),c_n6=z(.6,15),c_g6=G,c_b6=B).items()]
            t=time.time(); r=hb.begin().finish(P); out("c_local",d["id"],r[0][0] if r else "",(time.time()-t)*1e3,sure=r[0][1] if r else 0)
            [q.result() for q in fs]
        else: [out(n,d["id"],"",0) for n in "c_p0 c_p3 c_p6 c_p10 c_n6 c_g6 c_b6 c_local".split()]
        time.sleep(.2)
    os._exit(0)
