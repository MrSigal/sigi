import base64, ctypes, io, os, subprocess, sys, tempfile, time, traceback
from ctypes import wintypes as w
sys.path.insert(0, os.getcwd())
from PIL import Image, ImageChops, ImageStat
from sigi.ui import ui
from sigi import ui as mod
ctl = os.path.join(tempfile.gettempdir(), "desk.txt")
def desk(k):
    open(ctl, "w").write(k); end = time.time() + 15
    while time.time() < end:
        try:
            if open(ctl + ".up").read() == k: break
        except OSError: pass
        time.sleep(.05)
    time.sleep(.25)
def photo(name, img, q=80):
    b = io.BytesIO(); img.convert("RGB").save(b, "JPEG", quality=q); print("PHOTO", name, base64.b64encode(b.getvalue()).decode(), flush=True)
def st(i): s = ImageStat.Stat(i.convert("L")); return f"mean {s.mean[0]:.1f} sd {s.stddev[0]:.1f} ext {i.convert('L').getextrema()}"
def diff(a, b): return ImageStat.Stat(ImageChops.difference(a.convert("L"), b.convert("L"))).mean[0]
def grab(): 
    with ui._physical(): return ui._grab(ui._area and mod.UI.place("strip", 100, ui._area)[0] or 152, 0, 1.0)
class Api:
    def ui_ready(self): ui.flush(); return True
    def shape(self, m, h=100): ui.shape(m, h)
    def get_settings(self): return dict(has_key=True, version="1")
def words(k="x"):
    ui.state("listening"); ui.hearing("תראה לי איפה מזמינים את הטיסה לרומא"); time.sleep(1.2)
def off(): 
    ui.state("idle"); time.sleep(3.6)
def go():
    try: main()
    except Exception: traceback.print_exc()
    sys.stdout.flush(); open(ctl, "w").write("quit"); os._exit(0)
def main():
    ui.ready.wait(60); time.sleep(2); u = ui.u32(); h = ui.hwnd()
    print("BUILD", sys.getwindowsversion(), "unseen", ui.unseen, "screen", u.GetSystemMetrics(0), u.GetSystemMetrics(1))
    print("GL", ui.window.evaluate_js("(()=>{const g=document.createElement('canvas').getContext('webgl');if(!g)return 'none';const e=g.getExtension('WEBGL_debug_renderer_info');return e?g.getParameter(e.UNMASKED_RENDERER_WEBGL):'gl'})()"))
    for k in ("white", "editor", "black", "photo", "game"):
        desk(k); ui._area = ui._area or ui._screen_in_use(); clean = grab(); words(); live = grab()
        print(f"LIVE {k}: clean {st(clean)} | live {st(live)} | diff {diff(clean, live):.2f} class", ui.window.evaluate_js("document.body.className"), "rect", ui.rect())
        n = [0]; real = ui._see_through
        def count(*a, **kw):
            r = real(*a, **kw); n[0] += r; return r
        ui._see_through = count; time.sleep(3); ui._see_through = real; print(f"  pictures per second {n[0] / 3:.1f}")
        u.SetWindowDisplayAffinity(h, 0); time.sleep(.06); seen = grab(); photo("old-" + k, seen); u.SetWindowDisplayAffinity(h, 0x11)
        off()
    # real transparency
    from System import Action
    from System.Drawing import Color
    form = ui.window.native
    def paint(): form.BackColor = Color.Black; form.webview.DefaultBackgroundColor = Color.Transparent
    form.Invoke(Action(paint))
    ui.window.run_js("document.documentElement.style.background=document.body.style.background='transparent';document.querySelector('#behind').style.display='none'")
    dwm, gdi = ctypes.WinDLL("dwmapi"), ctypes.WinDLL("gdi32")
    class BB(ctypes.Structure): _fields_ = [("f", w.DWORD), ("on", w.BOOL), ("rgn", ctypes.c_void_p), ("t", w.BOOL)]
    gdi.CreateRectRgn.restype = ctypes.c_void_p
    def shot(tag):
        for k in ("photo", "white", "game"):
            desk(k); clean = grab(); words(); u.SetWindowDisplayAffinity(h, 0); time.sleep(.1); a = grab(); u.SetWindowDisplayAffinity(h, 0x11)
            box = (0, 0, 40, 90); print(f"CLEAR {tag} {k}: margin diff {diff(clean.crop(box), a.crop(box)):.2f}"); 
            if k == "photo": photo(f"{tag}-{k}", a)
            off()
    shot("none")
    b = BB(3, 1, gdi.CreateRectRgn(0, 0, -1, -1), 0); print("blurbehind", hex(dwm.DwmEnableBlurBehindWindow(ctypes.c_void_p(h), ctypes.byref(b)) & 0xffffffff)); shot("blur")
    m = (ctypes.c_int * 4)(-1, -1, -1, -1); print("extend", dwm.DwmExtendFrameIntoClientArea(ctypes.c_void_p(h), m)); shot("extend")
    # a region on top of it: does alpha survive
    desk("photo"); clean = grab(); words(); ui._gdi(); u.SetWindowRgn(h, gdi.CreateRectRgn(0, 0, 30, 60), True); u.SetWindowDisplayAffinity(h, 0); time.sleep(.15); a = grab()
    print(f"REGION margin {diff(clean.crop((0,0,30,60)), a.crop((0,0,30,60))):.2f}"); photo("region", a)
desk_p = subprocess.Popen([sys.executable, ".github/lab_desk.py", ctl]); desk("white")
ui.create(Api()); ui.start(go)
