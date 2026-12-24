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
    with ui._physical(): return ui._grab(152, 0, 720, 260)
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
    end = time.time() + 40
    while ui.clear is None and time.time() < end: time.sleep(.1)
    print("PROOF clear", ui.clear, "unseen", ui.unseen, "tries", ui._tries, f"{time.time() - end + 40:.1f}s")
    plain_judge = ui.spoiled
    def judge(i, r, s):
        x = plain_judge(i, r, s)
        if x: print("  SPOILED?", time.time() % 1000, i.getextrema(), ImageStat.Stat(r).mean, ImageStat.Stat(s[0]).mean if s else None, ImageStat.Stat(s[1]).mean if s else None)
        return x
    ui.spoiled = judge
    def round_(tag, kinds):
        for k in kinds:
            print("--", k, time.time() % 1000, ui.shape_now); desk(k); print("  up", time.time() % 1000); ui._area = ui._screen_in_use(); clean = grab(); t = time.time(); words(); live = grab()
            n = [0]; real = ui._see_through
            def count(*a, **kw):
                r = real(*a, **kw); n[0] += r; return r
            ui._see_through = count; time.sleep(2); ui._see_through = real
            u.SetWindowDisplayAffinity(h, 0); time.sleep(.08); seen = grab(); photo(tag + "-" + k, seen)
            if ui.unseen: u.SetWindowDisplayAffinity(h, 0x11)
            pill, ring = (80, 24, 300, 64), (0, 0, 40, 100)
            m = lambda i, b: ImageStat.Stat(i.convert("L").crop(b)).mean[0]
            print(f"{tag} {k}: live-clean diff {diff(clean, live):.2f}; bubble {m(clean, pill):.0f} -> {m(seen, pill):.0f}; margin diff {diff(clean.crop(ring), seen.crop(ring)):.2f}; pictures/s {n[0] / 2:.1f}; class {ui.window.evaluate_js('document.body.className')!r} unseen {ui.unseen} spoiled {ui._spoiled}")
            off()
    round_("new", ("white", "editor", "black", "photo", "game", "black", "game", "white", "photo"))
    # a driver that paints black where the hidden window is, in every live picture
    good = ui._grab; ui.spoiled = plain_judge
    def broken(x, y, w_, h_):
        i = good(x, y, w_, h_); r = ui.rect()
        if r and w_ > 100 and ui.visible: i.paste((0, 0, 0), (r[0] - x, r[1] - y, r[2] - x, r[3] - y))
        return i
    for c in (True, False):
        if not c: ui.js("clear", False); ui._open_up(False)
        ui.clear, ui.unseen, ui._spoiled = c, True, 0; u.SetWindowDisplayAffinity(h, 0x11); ui._grab = broken; tag = "blackcap-" + ("clear" if c else "opaque")
        for k in ("photo", "game"):
            desk(k); words(); time.sleep(2); u.SetWindowDisplayAffinity(h, 0); time.sleep(.08); ui._grab = good; photo(f"{tag}-{k}", grab()); ui._grab = broken; print(tag, k, "unseen", ui.unseen, "spoiled", ui._spoiled); off()
        ui._grab = good
    # no picture at all, not see-through
    ui._grab = lambda *a: 1 / 0; desk("editor"); ui.clear = False; words(); ui._grab = good; photo("nothing-opaque", grab()); off()
    # proof again from scratch (also puts see-through back), then the graphics card forgets everything
    ui.clear, ui.unseen, ui._tries = None, True, 0; u.SetWindowDisplayAffinity(h, 0x11); desk("photo"); t = time.time()
    while ui.clear is None and time.time() < t + 20: time.sleep(.05)
    print("PROOF again", ui.clear, ui.unseen, f"{time.time() - t:.1f}s")
    ui.window.evaluate_js("document.querySelector('#lens').getContext('webgl').getExtension('WEBGL_lose_context').loseContext()"); round_("lost", ("editor", "photo"))
desk_p = subprocess.Popen([sys.executable, ".github/lab_desk.py", ctl]); desk("white")
ui.create(Api()); ui.start(go)
