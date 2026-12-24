import sys, time, subprocess, ctypes, os, pathlib
sys.stdout.reconfigure(encoding="utf-8")
import comtypes; comtypes.CoInitialize()
import uiautomation as auto
C = auto.uiautomation._AutomationClient.instance() if hasattr(auto,'uiautomation') else None
I, U = C.IUIAutomation, C.UIAutomationCore
u = ctypes.WinDLL("user32"); u.GetForegroundWindow.restype = ctypes.c_void_p
print("iface", [x for x in dir(U) if x.startswith("IUIAutomation") and x[-1].isdigit()])
TYPES=[50000,50031,50005,50011,50019,50007,50024,50002,50013,50003,50004,50015]
def ors(cs):
    c=cs[0]
    for d in cs[1:]: c=I.CreateOrCondition(c,d)
    return c
kinds=ors([I.CreatePropertyCondition(30003,t) for t in TYPES])
seen=I.CreateAndCondition(kinds,I.CreatePropertyCondition(30022,False))
cache=I.CreateCacheRequest()
for p in (30005,30003,30001,30010): cache.AddProperty(p)
def front():
    h=u.GetForegroundWindow(); b=ctypes.create_unicode_buffer(200); u.GetWindowTextW(ctypes.c_void_p(h),b,200); k=ctypes.create_unicode_buffer(200); u.GetClassNameW(ctypes.c_void_p(h),k,200); return h,b.value,k.value
def search(tag,word=None):
    h=front()[0]
    t=time.perf_counter(); top=I.ElementFromHandle(h); t1=time.perf_counter()
    for name,cond in (("all",kinds),("seen",seen)):
        a=time.perf_counter(); r=top.FindAllBuildCache(4,cond,cache); n=r.Length
        rows=[]
        for i in range(n):
            e=r.GetElement(i); b=e.CachedBoundingRectangle; rows.append((e.CachedControlType,e.CachedName,b.left,b.top,b.right,b.bottom))
        print(f"{tag} {name}: {n} in {(time.perf_counter()-a)*1000:.0f} ms (handle {(t1-t)*1000:.0f})", flush=True)
    if word:
        try:
            c=I.CreatePropertyConditionEx(30005,word,3)
            for nm,cc in (("substr",c),("substr+kinds",I.CreateAndCondition(c,kinds)),("kinds+substr",I.CreateAndCondition(kinds,c))):
                a=time.perf_counter(); r=top.FindAllBuildCache(4,cc,cache); print(f"{tag} {nm}: {r.Length} in {(time.perf_counter()-a)*1000:.0f} ms", flush=True)
        except Exception as e: print("substr",repr(e))
    return rows
def focus(tag):
    t=time.perf_counter()
    try:
        e=I.GetFocusedElement()
        out=[e.CurrentControlType,e.CurrentName[:20] if e.CurrentName else '',e.CurrentClassName,"pw",e.CurrentIsPassword,"aria",e.CurrentAriaRole,(e.CurrentAriaProperties or '')[:150]]
        for pid,nm in ((30043,"hasValue"),(30046,"readonly"),(30040,"hasText"),(30119,"hasText2"),(30149,"hasEdit"),(30009,"focusable")):
            try: out+= [nm,e.GetCurrentPropertyValue(pid)]
            except Exception as x: out+=[nm,repr(x)[:40]]
        class G(ctypes.Structure): _fields_=[("cb",ctypes.c_uint),("fl",ctypes.c_uint)]+[(x,ctypes.c_void_p) for x in ("a","f","c","m","s","caret")]+[("r",ctypes.c_long*4)]
        g=G(); g.cb=ctypes.sizeof(g); th=u.GetWindowThreadProcessId(ctypes.c_void_p(front()[0]),None); u.GetGUIThreadInfo(th,ctypes.byref(g)); out+=["caret",g.caret,list(g.r)]
        try:
            tp=e.GetCurrentPattern(10014)
            if tp:
                tp=tp.QueryInterface(U.IUIAutomationTextPattern); s=tp.GetSelection(); r=s.GetElement(0) if s and s.Length else None
                if r:
                    c=r.Clone(); m=c.MoveEndpointByUnit(0,0,-3); out+=["before",m,repr(c.GetText(10)),"sel",repr(r.GetText(10))]
        except Exception as x: out+=["tp",repr(x)[:80]]
        print("FOCUS",tag,out,f"{(time.perf_counter()-t)*1000:.0f} ms", flush=True)
    except Exception as x: print("FOCUS",tag,repr(x), flush=True)
def esc(): u.keybd_event(0x12,0,0,0);u.keybd_event(0x12,0,2,0)
def keys(*v):
    for k in v: u.keybd_event(k,0,0,0)
    for k in reversed(v): u.keybd_event(k,0,2,0)
def activate(sub):
    P=ctypes.WINFUNCTYPE(ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p); f=[]
    def ea(h,_):
        b=ctypes.create_unicode_buffer(200);u.GetWindowTextW(ctypes.c_void_p(h),b,200)
        if u.IsWindowVisible(ctypes.c_void_p(h)) and sub in b.value: f.append(h)
        return 1
    u.EnumWindows(P(ea),0)
    if f: keys(0xE8); u.SetForegroundWindow(ctypes.c_void_p(f[0])); time.sleep(.5)
    return bool(f)
# notepad
print(sys.getwindowsversion())
subprocess.Popen("notepad.exe"); time.sleep(4); activate("Notepad"); print(front()); focus("notepad"); print(search("notepad"))
edge=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
page=pathlib.Path(__file__).with_name("page.html").as_uri()
for n in (0,1500):
    subprocess.Popen([edge,"--no-first-run","--no-default-browser-check","--user-data-dir="+os.environ["TEMP"]+"\\e"+str(n),"--new-window",page+f"?n={n}"]); time.sleep(7)
    print(front()); focus("edge cold")
    for i in range(4):
        rows=search(f"edge{n} #{i}","שמור"); time.sleep(.5)
    if n==0: print([r for r in rows][:60])
    focus("edge input")
    for j in range(1,14):
        keys(9); time.sleep(.25); focus(f"tab{j}")
subprocess.Popen("explorer.exe C:\\Windows"); time.sleep(4); print(front()); focus("explorer"); print(search("explorer","System32")[:25])
os.startfile("ms-settings:display"); time.sleep(6); print(front()); focus("settings"); print(search("settings","Scale")[:40]); print(search("settings","Scale")[:1])
