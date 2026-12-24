import sys, time, subprocess, ctypes, os, pathlib, threading
sys.stdout.reconfigure(encoding="utf-8"); sys.path.insert(0, str(pathlib.Path(__file__).parents[2]))
os.environ["SIGI_DATA_DIR"]=os.environ["TEMP"]+"\\sg"
from sigi import direct as D, screen as S
from sigi.ui import ui
import logging; logging.getLogger().addHandler(logging.StreamHandler(sys.stdout))
from sigi.core import log; log.setLevel(20)
pc=S.screen.pc
S._uia_pool().submit(int); print("uia ready", S._pool_ready.wait(60))
u=ui.u32(); raw=ctypes.WinDLL("user32")
def raise_(sub):
    P=ctypes.WINFUNCTYPE(ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p); f=[]
    def ea(h,_):
        b=ctypes.create_unicode_buffer(300);u.InternalGetWindowText(h,b,300)
        if u.IsWindowVisible(h) and sub in b.value: f.append(h)
        return 1
    raw.EnumWindows(P(ea),None)
    if f: u.keybd_event(0xE8,0,0,0); u.SetForegroundWindow(f[0]); time.sleep(.6)
    return bool(f)
def value_():
    def g():
        i,m=D._automation(); e=i.GetFocusedElement(); v=e.GetCurrentPropertyValue(30045) if e.GetCurrentPropertyValue(30043) else None
        if v is None:
            d,s=D._text_at(e,m); v=d.GetText(500) if d else None
        return v
    time.sleep(.15); return D._plain(D._ask_windows(g,2))
bad=[0]
value=value_
def do(text, want=..., res="", see=None):
    t=time.perf_counter(); r=D.handle(text); ms=(time.perf_counter()-t)*1000
    got=(see or value)() if want is not ... else ...
    ok=(got==want or (want=="" and got=="\n")) and r==res; bad[0]+=not ok
    print(f"{'OK  ' if ok else 'FAIL'} {ms:5.0f} ms {text!r} -> {r!r}"+("" if want is ... else f" | {got!r}")+("" if ok else f"  wanted {want!r} {res!r}")+f"  {D.note().strip()[:70] if r is None else str()}", flush=True)
def title():
    time.sleep(.3); return pc.front()[1].split(" - ")[0]
def field_tests(tag):
    global value; value=value_
    if tag in ("role textbox","contenteditable"):
        import json
        def value():
            time.sleep(.3); t=pc.front()[1]; return json.loads(t[2:t.rindex('"')+1]) if t.startswith("V ") else t
    NL="שלום מה שלומך?\n"+("\n" if tag in("role textbox","contenteditable") else "")
    print("==",tag, pc.front())
    do("תקליד שלום מה שלומך סימן שאלה","שלום מה שלומך?")
    do("תקליד אני בסדר","שלום מה שלומך? אני בסדר")
    do("פסיק","שלום מה שלומך? אני בסדר,")
    do("תמחק את המילה האחרונה","שלום מה שלומך? אני ")
    do("תמחק את זה","שלום מה שלומך?")
    do("שורה חדשה",NL)
    do("תקליד Hello 123","שלום מה שלומך?\nHello 123")
    do("תקליד סוף טוב","שלום מה שלומך?\nHello 123 סוף טוב"); do("תמחק את המילה האחרונה"); do("תמחק את זה","שלום מה שלומך?\nHello 123")
    do("תמחק הכול","")
    do("תתחיל להקליד",res=D.ON); do("שלום אמא",res=D.ON); do("נקודה",res=D.ON); do("אני בדרך","שלום אמא. אני בדרך",res=D.ON); do("תמחק את זה","שלום אמא.",res=D.ON); do("סיימתי להקליד",res="סיימתי להקליד.")
    long="זה משפט ארוך מאוד שנועד לבדוק הדבקה של טקסט שהוא יותר ממאה ועשרים תווים כדי לראות שהכול נכנס בדיוק כמו שאמרתי ובלי שום שינוי בכלל"
    do("תקליד "+long,"שלום אמא. "+long); time.sleep(1); do("תמחק הכול","")
subprocess.Popen("notepad.exe"); time.sleep(3); raise_("Notepad"); D.warm(); time.sleep(1); field_tests("notepad")
edge=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
page=pathlib.Path(__file__).with_name("page.html").as_uri()
for n in (0,1500):
    value=value_
    subprocess.Popen([edge,"--no-first-run","--no-default-browser-check","--user-data-dir="+os.environ["TEMP"]+"\\e"+str(n),"--new-window",page+f"?n={n}"]); time.sleep(7)
    print("== edge", n, pc.front())
    D.warm(); time.sleep(.8)
    do("תלחץ על שמור","T save",see=title)
    do("תלחצי על הכפתור שמור בשם","T save,saveas",see=title)
    do("לחץ על הכפתור הרשמה",..., "ללחוץ על הרשמה?")
    do("כן","T save,saveas,join",see=title)
    do("תסמן את תזכור אותי","T save,saveas,join,rem true",see=title)
    do("תסמן את תזכור אותי","T save,saveas,join,rem true","זה כבר מסומן.",see=title)
    do("תלחץ על הבא","T save,saveas,join,rem true,next",see=title)
    do("תלחץ על פרטים נוספים","T save,saveas,join,rem true,next,details",see=title)
    do("תלחץ על עריכה","T save,saveas,join,rem true,next,details",None,see=title)
    do("תלחץ על רחוק מאוד",...,None); do("תלחץ על משהו שלא קיים",...,None)
    do("תקליד שלום",...,None)
    do("תלחץ על שם מלא"); do("תקליד עידו כהן","עידו כהן")
    do("תלחץ על סיסמה"); do("תקליד שלום","",D._NO["password"])
    do("תלחץ על הודעה"); field_tests("textarea")
    do("תלחץ על צ'אט"); field_tests("role textbox")
    u.keybd_event(0x10,0,0,0);u.keybd_event(9,0,0,0);u.keybd_event(9,0,2,0);u.keybd_event(0x10,0,2,0);time.sleep(.3)
    field_tests("contenteditable")
subprocess.Popen("explorer.exe C:\\Windows"); time.sleep(4); print("== explorer", pc.front())
do("תקליד שלום",...,None); do("תלחץ על System32",...); do("תלחץ על View",...); time.sleep(.5); do("תלחץ על Details",...); do("תלחץ על Desktop",...)
os.startfile("ms-settings:display"); time.sleep(6); print("== settings", pc.front())
do("תלחץ על Bluetooth & devices",...); time.sleep(1.5); do("תלחץ על בלוטות",...); do("תלחץ על Personalization",...); time.sleep(1.5)
def names():
    i,m=D._automation(); f=i.ElementFromHandle(pc.front()[0]).FindAllBuildCache(4,D._uia["seen"],D._uia["cache"]); return [(f.GetElement(n).CachedName,f.GetElement(n).CachedControlType) for n in range(f.Length)]
print(D._ask_windows(names,3)); do("תבחר Colors",...); time.sleep(1.5); do("תלחץ על Back",...)
subprocess.Popen("cmd.exe",creationflags=16); time.sleep(2); raise_("cmd"); print("== cmd",pc.front()); do("תקליד dir",...,D._NO["terminal"])
print("BAD",bad[0]); os._exit(0)
