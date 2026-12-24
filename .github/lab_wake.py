import sys,time,asyncio,re
sys.path[:0]=["tests/windows","."]
import whole as H, numpy as np
from sigi import ears, stt
calls=["היי סיגי","היי סיגי תפתח מחשבון","היי סיגי תקליד שלום","היי סיגי מה השעה עכשיו","היי סיגי, תעביר לטאב השני"]
no=["היי סיון מה שלומך","היי שירי תפתחי את הדלת","תביא לי סיגריה בבקשה","הסיגנון הזה יפה","ועכשיו לתחזית מזג האוויר למחר","הייתי אתמול בסרט עם גיא","היא סיגלה לעצמה הרגל חדש","ראש הממשלה אמר היום בישיבה כי המצב ישתפר","היי גיא מה קורה איתך","אי אפשר לסגור את זה היום"]
S={}
for v in (H.HIM,H.HER):
    H.HIM=v; H.SAY=dict(enumerate(calls+no)); H.HER=v
    for k,x in H.voices().items(): S[k,v]=x
room=H.Room()
class M:
    alive=True; changed=1; name="x"; lock=None
    def __init__(s): s.b=[]
    def read(s): return s.b.pop(0) if s.b else np.zeros(1280,np.int16)
    def unread(s,c): s.b[:0]=c
    def clear(s): pass
    def close(s): pass
ears.Mic=M
e=ears.Ears(); t=time.time()
while not e.writer.model and time.time()-t<120: time.sleep(1)
print("LAB model",bool(e.writer.model)); model=e.writer.model; n=[0,0]
named=e._named
def spy(p): n[0]+=1; return named(p)
e._named=spy; ask=e._ask
def spy2(p): n[1]+=1; return ask(p)
e._ask=spy2
for on in (True,False):
    e.writer.model=model if on else None; ok=[0,0]; bad=0; n[:]=0,0; miss=[]
    for (k,v),x in S.items():
        for ph,loud in ((0,1),(400,.4),(850,1.5)):
            e.flush(); g=3*16000+ph; y=np.resize(room.noise,g+len(x)+24000).copy(); y[g:g+len(x)]+=x*loud
            e.mic.b=[c.astype(np.int16) for c in np.clip(y[:len(y)//1280*1280],-32768,32767).reshape(-1,1280)]
            hit=False
            while e.mic.b and not hit:
                hit=e.wait_wake(e.read())==""
                if e._maybe and e._maybe[1]: 
                    try: e._maybe[1].result(3)
                    except Exception: pass
            if k<len(calls): ok[0]+=hit; ok[1]+=1; hit or miss.append(k)
            elif hit: bad+=1; print("LAB false",no[k-len(calls)])
    print("LAB local",on,"woke",ok,"false",bad,"of",len(no)*6,"checks here/google",n,"missed",miss,flush=True)
e.writer.model=model
for k in range(len(calls)): print("LAB reads",[t for t,_ in e.writer.heard(S[k,H.HIM].astype(np.int16))][:2])
import os; os._exit(0)
