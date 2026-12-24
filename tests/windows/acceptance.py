# -*- coding: utf-8 -*-
"""Real Windows: does Sigi really type and click? Drives sigi.screen exactly as the brain does, with the real box on the
screen, in Notepad, Edge, Explorer, Settings and a file dialog, and reads back what arrived there.

    python tests/windows/acceptance.py            (Windows only; takes over mouse and keyboard, about two minutes)

SIGI_LAB=1 also prints a picture (base64) of the screen after every failure.
"""
import base64
import ctypes
import http.server
import io
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
TMP = Path(tempfile.mkdtemp(prefix="sigi-accept-"))
os.environ["SIGI_DATA_DIR"] = str(TMP / "data")
os.environ["SDL_AUDIODRIVER"] = "dummy"
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

HEBREW = "שלום, מה שלומך היום? הכול בסדר."
ENGLISH = "Hello World, this is Sigi typing 100% fine."
MIXED = 'פגישה עם Dana ב-10:30, חדר 4 (קומה 2) - "דחוף" & iPhone 17'
SIGNS = "0123456789 !@#$%^&*()_+-=[]{}\\|;:'\",.<>/?`~ ₪ € ״צה״ל׳ – … שָׁלוֹם"
EMOJI = "יום טוב 😀👍🏽 ❤️ 👨‍👩‍👧 סוף"
LINES = "היי דנה,\nמה קורה? line two\n\n- סעיף 1\n- סעיף 2"
LONG = " ".join(f"משפט מספר {i}, with English {i * 7} וסימנים: (א), \"ב\"!" for i in range(1, 16))
TEXTS = {"hebrew": HEBREW, "english": ENGLISH, "mixed": MIXED, "signs": SIGNS, "emoji": EMOJI, "lines": LINES, "long": LONG}

results, times = [], {}


# ---------------------------------------------------------------- the page in Edge
class Web:
    """A local page that answers questions about itself."""

    def __init__(self):
        self.asks, self.answers, self.visits, self.n = queue.Queue(), {}, [], 0
        self.got = threading.Condition()
        web = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def head(self, kind):
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.end_headers()

            def do_GET(self):
                if self.path == "/ask":
                    self.head("text/event-stream")
                    try:
                        while True:
                            self.wfile.write(f"data: {json.dumps(web.asks.get())}\n\n".encode())
                            self.wfile.flush()
                    except OSError:
                        return
                web.visits.append(self.path)
                self.head("text/html; charset=utf-8")
                self.wfile.write((HERE / "acceptance.html").read_bytes() if self.path == "/" else b"<title>other</title>other page")

            def do_POST(self):
                a = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.head("text/plain")
                with web.got:
                    web.answers[a["n"]] = a
                    web.got.notify_all()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def js(self, code, timeout=8):
        self.n += 1
        n = self.n
        self.asks.put({"n": n, "js": code})
        with self.got:
            if not self.got.wait_for(lambda: n in self.answers, timeout):
                raise AssertionError(f"the page does not answer: {code[:60]}")
            a = self.answers.pop(n)
        if "error" in a:
            raise AssertionError(a["error"])
        return a["ok"]


def until(get, want, limit=2.0):
    """Reads until it is right (callable want) or equal; returns the last value."""
    end = time.monotonic() + limit
    while True:
        now = get()
        if (want(now) if callable(want) else now == want) or time.monotonic() > end:
            return now
        time.sleep(0.03)


def same(got, want, what=""):
    got, want = str(got).replace("\r\n", "\n").replace("\r", "\n"), str(want)
    if got != want:
        i = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
        raise AssertionError(f"{what} differs at {i}/{len(want)} (got {len(got)}): got {got[max(0, i - 8):i + 25]!r}, "
                             f"wanted {want[max(0, i - 8):i + 25]!r}")


# ---------------------------------------------------------------- Windows helpers
def imports():
    global S, screen, ui, overlay, u
    from sigi import screen as S
    from sigi.overlay import overlay
    from sigi.ui import ui
    if os.environ.get("NOWAKE"): S._wake = int
    screen, u = S.screen, ctypes.WinDLL("user32")
    P, I = ctypes.c_void_p, ctypes.c_int
    for name, res, args in (("GetForegroundWindow", P, []), ("LoadKeyboardLayoutW", P, [ctypes.c_wchar_p, I]),
                            ("GetKeyboardLayout", P, [I]), ("GetWindowThreadProcessId", I, [P, P]),
                            ("PostMessageW", I, [P, I, P, P]), ("ShowWindow", I, [P, I]), ("SetForegroundWindow", I, [P]),
                            ("SetWindowPos", I, [P, P, I, I, I, I, I]), ("IsWindow", I, [P])):
        f = getattr(u, name)
        f.restype, f.argtypes = res, args


def act(name, **a):
    t = time.perf_counter()
    try:
        return screen.act(name, a)
    finally:
        times.setdefault(name, []).append((time.perf_counter() - t) * 1000)


def look(settle=True, opening=False):
    """A picture the way the brain takes it after its actions."""
    t = time.perf_counter()
    shot = (screen.settle(1.6, True) if opening else screen.settle()) if settle else None
    times.setdefault("settle, opening" if opening else "settle", []).append((time.perf_counter() - t) * 1000) if settle else None
    t = time.perf_counter()
    block = screen.picture(shot)
    times.setdefault("picture from settle" if shot else "picture", []).append((time.perf_counter() - t) * 1000)
    from PIL import Image
    return Image.open(io.BytesIO(base64.b64decode(block["source"]["data"]))).convert("RGB")


def model(x, y):
    """Real pixel -> pixel of the last picture, whole numbers as Claude gives them."""
    l, t, kx, ky = screen.view[:4]
    return [round((x - l) / kx), round((y - t) / ky)]


def spots(img, colour, near=60):
    """Centres of the areas of that colour in the picture."""
    import numpy as np
    a = np.asarray(img).astype(int)
    ys, xs = np.nonzero((abs(a - np.array(colour)) < near).all(axis=2))
    groups = []
    for x, y in zip(xs, ys):
        for g in groups:
            if abs(g[0] / g[2] - x) < 26 and abs(g[1] / g[2] - y) < 26:
                g[0] += x
                g[1] += y
                g[2] += 1
                break
        else:
            groups.append([int(x), int(y), 1])
    return [[round(x / n), round(y / n)] for x, y, n in groups if n > 12]


def front_class():
    return screen.pc.front()[2]


def wait_front(kinds, limit=15):
    got = until(front_class, lambda c: c in kinds, limit)
    assert got in kinds, f"window did not come: {got!r} instead of {kinds}"
    return u.GetForegroundWindow()


def bring(h):
    """Setup only: that window in front."""
    for _ in range(20):
        if u.GetForegroundWindow() == h:
            return
        ui.u32().keybd_event(0xE8, 0, 0, 0)                  # Windows lets only the last one that got input do this
        ui.u32().keybd_event(0xE8, 0, 2, 0)
        u.ShowWindow(h, 9) if ui.u32().IsIconic(h) else None
        u.SetForegroundWindow(h)
        time.sleep(0.1)
    raise AssertionError("could not bring the window to the front")


def keyboard(h, hebrew):
    """The keyboard language of that window."""
    lay = u.LoadKeyboardLayoutW("0000040D" if hebrew else "00000409", 0)
    u.PostMessageW(h, 0x50, None, lay)
    thread = u.GetWindowThreadProcessId(h, None)
    want = 0x40D if hebrew else 0x409
    got = until(lambda: (u.GetKeyboardLayout(thread) or 0) & 0xFFFF, want)
    assert got == want, f"keyboard language is {got:#x}"


def uia(ask, limit=20):
    def run():
        import uiautomation as auto
        with screen.pc.physical():
            return ask(auto)
    return S.uia_call(run, limit)


def control(h, test, limit=5):
    """(x, y, value) of the centre of the first control for which test(control) holds."""
    def ask(auto):
        for c, _ in auto.WalkControl(auto.ControlFromHandle(h), True, 14):
            try:
                if test(c):
                    r = c.BoundingRectangle
                    return (r.left + r.right) // 2, (r.top + r.bottom) // 2
            except Exception:
                continue
    got = until(lambda: uia(ask), bool, limit)
    assert got, "the control was not found"
    return got


def focused():
    def ask(auto):
        c = auto.GetFocusedControl()
        try:
            return c.GetValuePattern().Value
        except Exception:
            try:
                return c.GetTextPattern().DocumentRange.GetText(-1)
            except Exception:
                return f"<{c and c.ControlTypeName}>"
    return uia(ask)


def resolution(w, h):
    mode = ctypes.create_string_buffer(220)
    ctypes.c_uint16.from_buffer(mode, 68).value = 220
    for at, v in ((72, 0x180000), (172, w), (176, h)):
        ctypes.c_uint32.from_buffer(mode, at).value = v
    code = u.ChangeDisplaySettingsW(mode, 0)
    assert code == 0, f"resolution {w}x{h} refused ({code})"
    time.sleep(1)


def scaling(percent):
    """The scaling of the first monitor, as the slider in Settings does it (no documented call exists)."""
    paths, modes = ctypes.c_uint32(), ctypes.c_uint32()
    u.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(modes))
    p, m = ctypes.create_string_buffer(72 * paths.value), ctypes.create_string_buffer(64 * modes.value)
    assert u.QueryDisplayConfig(2, ctypes.byref(paths), p, ctypes.byref(modes), m, None) == 0, "no display"
    get = ctypes.create_string_buffer((-3 & 0xFFFFFFFF).to_bytes(4, "little") + (32).to_bytes(4, "little") + p.raw[:12] + bytes(12), 32)
    assert u.DisplayConfigGetDeviceInfo(get) == 0, "no scaling information"
    low, now, high = (ctypes.c_int32.from_buffer(get, i).value for i in (20, 24, 28))
    want = [100, 125, 150, 175, 200].index(percent) + low
    assert low <= want <= high, f"{percent}% is not offered here"
    s = ctypes.create_string_buffer((-4 & 0xFFFFFFFF).to_bytes(4, "little") + (24).to_bytes(4, "little") + p.raw[:12]
                                    + want.to_bytes(4, "little", signed=True), 24)
    assert u.DisplayConfigSetDeviceInfo(s) == 0, "scaling refused"
    time.sleep(1.5)


def check(name):
    """Runs the function now and notes the result."""
    def run(fn):
        t = time.monotonic()
        try:
            note = fn()
            results.append((name, True))
            print(f"PASS {name} [{time.monotonic() - t:.1f}s]" + (f" ({note})" if note else ""))
        except Exception as e:
            results.append((name, False))
            print(f"FAIL {name} [{time.monotonic() - t:.1f}s]: {type(e).__name__}: {str(e)[:500]}")
            if os.environ.get("SIGI_LAB"):
                print("   at", " < ".join(f"{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__))))
                try:
                    from PIL import ImageGrab
                    img, buf = ImageGrab.grab(), io.BytesIO()
                    img.resize((img.width // 2, img.height // 2)).convert("RGB").save(buf, "JPEG", quality=60)
                    print(f"PHOTO {len(results)} {base64.b64encode(buf.getvalue()).decode()}")
                except Exception as x:
                    print("no photo", x)
        return fn
    return run


# ---------------------------------------------------------------- the checks
def edge_tests():
    web = Web()
    exe = next(p for p in (Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe"
                           for v in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists())
    subprocess.Popen([str(exe), f"--user-data-dir={TMP / 'edge'}", "--no-first-run", "--no-default-browser-check",
                      "--do-not-de-elevate", "--start-maximized", "--disable-features=msEdgeSyncPromo", f"http://127.0.0.1:{web.port}/"])
    h = wait_front({"Chrome_WidgetWin_1"}, 40)
    assert until(lambda: "/" in web.visits, True, 30), "the page was not loaded"
    web.js("1", 30)
    time.sleep(1)
    bring(h)
    ui.state("working")                                     # the box stays on the screen from here on
    ui.say("user", "תכתוב את זה")
    assert until(lambda: ui.shape_now, "strip", 5) == "strip", "the box did not come"
    origin = []

    def calibrate():
        """Where the page is on the screen, from the page's own mouse events."""
        look(False)
        w, t, kx, ky = screen.view[:4]
        web.js("clean()")
        pic = look()
        c = spots(pic, (0, 0, 255))[0]
        act("left_click", coordinate=c)
        e = until(lambda: web.js("log.filter(e => e.t == 'mousedown')"), bool)[0]
        x, y = screen.at(c)
        k = web.js("devicePixelRatio")
        origin[:] = [x - e["x"] * k, y - e["y"] * k, k]

    def at(name, fx=0.5, fy=0.5):
        l, t, w, hh = web.js(f"box('{name}')")
        x0, y0, k = origin
        return model(x0 + (l + w * fx) * k, y0 + (t + hh * fy) * k)

    def value(name):                                        # (a browser counts an empty line in such a box twice)
        return web.js({"chat": "$('chat').innerText.replace(/\\n\\n\\n/g, '\\n\\n')", "own": "own"}.get(name, f"$('{name}').value"))

    def types(name, text, settled=True):
        """Click a field and write at once, both in the same answer of Claude."""
        web.js("clean()")
        act("left_click", coordinate=at(name))
        act("type", text=text)
        same(until(lambda: value(name), text), text, name)

    @check("password field is refused in a fresh browser")   # first: accessibility is still asleep in there
    def _():
        look(False)
        calibrate()
        web.js("clean()")
        act("left_click", coordinate=at("secret"))
        try:
            act("type", text="abc")
        except RuntimeError as e:
            assert "password" in str(e), e
        time.sleep(0.2)
        same(value("secret"), "", "password")
        act("left_click", coordinate=at("field"))
        try:
            act("key", text="Tab a")
        except RuntimeError:
            pass
        same(value("secret"), "", "password after Tab")

    @check("DEBUG")
    def _():
        web.js("clean()")
        act("left_click", coordinate=at("own")); time.sleep(.3)
        def d(auto):
            c = auto.GetFocusedControl(); out = [c.ControlTypeName, c.ClassName, c.FrameworkId]
            for n in dir(auto.PatternId):
                if n.endswith("Pattern"):
                    try:
                        if c.GetPattern(getattr(auto.PatternId, n)): out.append(n)
                    except Exception as e: out.append(n + "!" + type(e).__name__)
            for n in ("AriaRole", "AriaProperties", "IsKeyboardFocusable", "HasKeyboardFocus", "LocalizedControlType"):
                try: out.append((n, getattr(c, n)))
                except Exception as e: out.append(n + "!")
            try: out.append(("legacy", hex(c.GetLegacyIAccessiblePattern().State), c.GetLegacyIAccessiblePattern().Role))
            except Exception as e: out.append(str(e))
            return out
        print("DEBUG", uia(d))
        act("left_click", coordinate=at("words")); time.sleep(.3); print("DEBUG words", uia(d))
        act("left_click", coordinate=at("check")); time.sleep(.3); print("DEBUG check", uia(d))
        import statistics
        def t(name, f, n=15):
            v = []
            for _ in range(n):
                a = time.perf_counter(); f(); v.append((time.perf_counter() - a) * 1000)
            print(f"DEBUG {name:20} median {statistics.median(v):6.1f} max {max(v):6.1f}")
        pc = screen.pc
        with pc.physical():
            box = pc.monitor(); shot = screen._grab(); x, y = pc.cursor()
            t("sleep 10", lambda: time.sleep(.01)); t("wait 20", lambda: S.wait(.02)); t("event 20", lambda: S.STOP.wait(.02)); t("event 80", lambda: S.STOP.wait(.08))
            t("move", lambda: pc.move(x, y)); t("free", screen._free_hands); t("room", lambda: screen._make_room((x, y)))
            t("overlay", lambda: overlay.cursor_to(x, y)); t("front", pc.front); t("rect", ui.rect); t("aside", S.step_aside)
            t("capture", lambda: pc.capture(box)); t("capture small", lambda: pc.capture((0, 0, 480, 270))); t("Shot", lambda: S.Shot(shot.img, box))
            t("changed", lambda: shot.changed(shot)); t("focus", screen._focus); t("picture", lambda: screen.picture(shot))
            t("resize", lambda: shot.img.resize((1429, 804), 3, reducing_gap=2.0))
            im = shot.img.resize((1429, 804), 3, reducing_gap=2.0); t("jpeg", lambda: screen._block(im))
            t("key", lambda: pc.key(0xE8, False)); t("write20", lambda: pc.write("א" * 0 + "")) if False else None

    for hebrew in (False, True):
        lang = "Hebrew" if hebrew else "English"

        @check(f"{lang} keyboard language in Edge")
        def _():
            bring(h)
            keyboard(h, hebrew)
        for name, which in (("field", ("hebrew", "english", "mixed", "signs", "emoji")), ("area", tuple(TEXTS)),
                            ("chat", ("hebrew", "mixed", "emoji", "lines", "long")), ("own", ("hebrew", "mixed", "long"))):
            for t in which:
                check(f"type {t} in {name}, {lang} keyboard")(lambda: types(name, TEXTS[t]))

        @check(f"shortcuts, {lang} keyboard")
        def _():
            types("area", MIXED)
            act("key", text="ctrl+a")
            act("key", text="ctrl+c")
            act("key", text="End")
            act("key", text="ctrl+v")
            same(until(lambda: value("area"), MIXED * 2), MIXED * 2, "ctrl+a c v")
            act("key", text="ctrl+z")
            same(until(lambda: value("area"), MIXED), MIXED, "ctrl+z")
            act("key", text="ctrl+shift+Home")
            act("key", text="BackSpace")
            same(until(lambda: value("area"), ""), "", "ctrl+shift+Home, BackSpace")
            act("type", text="א\tב")
            act("key", text="shift+Tab")
            act("key", text="Return")
            same(until(lambda: value("area"), "א\n"), "א\n", "Tab, shift+Tab, Return")
            same(until(lambda: value("chat"), "ב"), "ב", "Tab")

        @check(f"new tab, address, close tab, {lang} keyboard")
        def _():
            web.js("clean()")
            before = len(web.visits)
            act("key", text="ctrl+t")
            act("type", text=f"127.0.0.1:{web.port}/{lang}\n")
            assert until(lambda: f"/{lang}" in web.visits, True, 6), f"address not opened: {web.visits[before:]}"
            act("key", text="ctrl+l")
            act("type", text="curl tutorial: איך משתמשים ב-cmd /c dir")
            same(until(focused, "curl tutorial: איך משתמשים ב-cmd /c dir"), "curl tutorial: איך משתמשים ב-cmd /c dir", "address bar")
            act("key", text="ctrl+w")
            assert until(lambda: web.js("document.visibilityState"), "visible", 4) == "visible"

    @check("a chat message: several lines arrive as one, Enter sends")
    def _():
        web.js("clean()")
        act("left_click", coordinate=at("chat"))
        act("type", text=LINES + "\n")
        got = until(lambda: web.js("sent"), bool)
        assert len(got) == 1, got
        same(got[0].replace("\n\n\n", "\n\n"), LINES, "message")
        act("type", text="javascript: the good parts")
        act("key", text="Return")
        same(until(lambda: web.js("sent"), lambda s: len(s) == 2)[-1], "javascript: the good parts", "second message")

    @check("a field that opens a moment after the click")
    def _():
        web.js("clean()")
        act("left_click", coordinate=at("glass"))
        act("type", text=HEBREW)
        same(until(lambda: value("late"), HEBREW), HEBREW, "late field")

    @check("his clipboard comes back after a paste")
    def _():
        screen.pc.clip_write({S.CF_TEXT: "שלו".encode("utf-16-le") + b"\0\0"})
        types("area", LONG)
        got = until(lambda: screen.pc.clip_read().get(S.CF_TEXT, b"")[:6], "שלו".encode("utf-16-le"), 4)
        assert got == "שלו".encode("utf-16-le"), got

    @check("text box, checkbox, dropdown")
    def _():
        web.js("clean()")
        act("left_click", coordinate=at("check"))
        assert until(lambda: web.js("$('check').checked"), True), "checkbox"
        act("left_click", coordinate=at("pick"))
        pic = look()
        green = spots(pic, (0, 204, 0))
        assert green, "the list did not open in the picture"
        act("left_click", coordinate=green[0])
        same(until(lambda: web.js("$('pick').value"), "three"), "three", "dropdown")

    @check("double, triple, right, middle click and modifiers")
    def _():
        web.js("clean()")
        act("double_click", coordinate=at("words", 0.08))
        same(until(lambda: web.js("getSelection().toString().trim()"), "alpha"), "alpha", "double click")
        time.sleep(0.6)
        act("triple_click", coordinate=at("words", 0.08))
        same(until(lambda: web.js("getSelection().toString().trim()"), "alpha beta gamma delta"), "alpha beta gamma delta", "triple click")
        act("right_click", coordinate=at("words"))
        act("left_click", coordinate=at("words"), text="ctrl")
        got = until(lambda: web.js("log"), lambda l: any(e["ctrl"] and e["t"] == "click" for e in l))
        assert any(e["t"] == "contextmenu" and e["id"] == "words" for e in got), "right click"
        assert any(e["t"] == "click" and e["ctrl"] for e in got), "ctrl+click"

    @check("scroll")
    def _():
        act("scroll", coordinate=at("roll"), scroll_direction="down", scroll_amount=3)
        y = until(lambda: web.js("$('roll').scrollTop"), lambda v: v > 100)
        assert y > 100, y
        act("scroll", coordinate=at("roll"), scroll_direction="right", scroll_amount=2)
        assert until(lambda: web.js("$('roll').scrollLeft"), lambda v: v > 50) > 50, "sideways"
        time.sleep(0.4)
        act("scroll", coordinate=at("roll"), scroll_direction="up", scroll_amount=9)
        assert until(lambda: web.js("$('roll').scrollTop"), 0) == 0, "up"

    @check("drag")
    def _():
        web.js("clean()")
        act("left_click_drag", start_coordinate=at("knob"), coordinate=at("track", 0.8))
        x = until(lambda: web.js("$('knob').offsetLeft"), lambda v: 170 < v < 200)
        assert 175 < x < 195, x
        act("left_click_drag", start_coordinate=at("from"), coordinate=at("to"))
        got = until(lambda: web.js("log.filter(e => e.t == 'drop')"), bool)
        assert got and got[0]["id"] == "to", got

    def dots(note):
        web.js("clean()")
        web.js("scatter()")
        time.sleep(0.2)
        pic = look()
        found = spots(pic, (255, 0, 255))
        assert len(found) >= 15, f"{len(found)} of 16 buttons in the picture"
        for c in found:
            act("left_click", coordinate=c)
        hits = until(lambda: web.js("log.filter(e => e.t == 'click')"), lambda l: len(l) >= len(found))
        ids = {e["id"] for e in hits}
        assert len(ids) == len(found) and all(i.startswith("dot") for i in ids), f"hit {sorted(ids)}"
        k = web.js("devicePixelRatio")
        off = web.js("log.filter(e => e.t == 'click').map(e => {const b = box(e.id); return Math.max(Math.abs(e.x - b[0] - 6), Math.abs(e.y - b[1] - 6))})")
        worst = max(off) * k
        assert worst <= 2.5, f"up to {worst:.1f} pixels off the middle"
        return f"{note}: 16 buttons of 12px, picture {pic.width}x{pic.height}, worst {worst:.1f} real pixels off, page scale {k}"

    check("tiny buttons at 100%")(lambda: dots("100%"))

    @check("a click under the box, focus stays in his window")
    def _():
        assert ui.visible and ui.rect(), "the box is not there"
        l, t, r, b = ui.rect()
        web.js("clean()")
        act("left_click", coordinate=model((l + r) // 2, t + 62))   # the address bar is under the box
        act("type", text="חיפוש פשוט")
        same(until(focused, "חיפוש פשוט"), "חיפוש פשוט", "address bar under the box")
        assert ui.visible, "the box did not come back"
        assert u.GetForegroundWindow() == h, "the focus left his window"
        act("key", text="Escape")
        act("key", text="Escape")

    for percent in (125, 150):
        @check(f"tiny buttons and typing at {percent}%")
        def _():
            scaling(percent)
            bring(h)
            time.sleep(1)
            calibrate()
            note = dots(f"{percent}%")
            types("field", MIXED)
            return note
    scaling(100)

    @check("tiny buttons on a small screen, picture not scaled down")
    def _():
        resolution(1280, 720)
        bring(h)
        time.sleep(1)
        calibrate()
        assert screen.view[2] == 1
        return dots("1280x720")
    resolution(1920, 1080)
    return h


def notepad_tests(edge):
    subprocess.Popen(["notepad.exe"])
    note = []

    def text():
        def ask(auto):
            for c, _ in auto.WalkControl(auto.ControlFromHandle(note[0]), True, 8):
                if c.ControlTypeName in ("EditControl", "DocumentControl"):
                    try:
                        return c.GetValuePattern().Value
                    except Exception:
                        return c.GetTextPattern().DocumentRange.GetText(-1)
        return (uia(ask) or "").replace("\r\n", "\n").replace("\r", "\n")

    @check("typing right after Notepad opens, no click")
    def _():
        until(front_class, "Notepad", 20)
        act("type", text=HEBREW)
        note.append(wait_front({"Notepad"}))
        same(until(text, HEBREW), HEBREW, "Notepad")
        return "Notepad " + (uia(lambda a: a.ControlFromHandle(note[0]).GetChildren()[0].ClassName) or "")

    def types(t):
        act("key", text="ctrl+a")
        act("type", text=t)
        same(until(text, t), t, "Notepad")
    for hebrew in (False, True):
        lang = "Hebrew" if hebrew else "English"
        check(f"{lang} keyboard language in Notepad")(lambda: keyboard(note[0], hebrew))
        for t in TEXTS:
            check(f"type {t} in Notepad, {lang} keyboard")(lambda: types(TEXTS[t]))

    @check("shortcuts in Notepad, Hebrew keyboard")
    def _():
        types(MIXED)
        for k in ("ctrl+a", "ctrl+x", "ctrl+v", "ctrl+v"):
            act("key", text=k)
        same(until(text, MIXED * 2), MIXED * 2, "cut and paste twice")

    @check("alt+tab and win+d")
    def _():
        bring(edge)
        time.sleep(0.3)
        bring(note[0])
        time.sleep(0.3)
        act("key", text="alt+Tab")
        assert until(u.GetForegroundWindow, edge, 4) == edge, f"alt+tab: {screen.pc.front()}"
        act("key", text="alt+Tab")
        assert until(u.GetForegroundWindow, note[0], 4) == note[0], f"alt+tab back: {screen.pc.front()}"
        act("key", text="win+d")
        assert until(front_class, lambda c: c in ("Progman", "WorkerW"), 4) in ("Progman", "WorkerW"), front_class()
        act("key", text="win+d")
        time.sleep(0.5)
        bring(note[0])

    @check("save dialog: a Hebrew name and Enter")
    def _():
        bring(note[0])
        types(MIXED)
        act("key", text="ctrl+s")
        wait_front({"#32770"})
        look(opening=True)
        path = TMP / "קובץ בדיקה 1.txt"
        act("type", text=str(path) + "\n")
        assert until(path.exists, True, 5), f"not saved, the name is {focused()!r}"
        same(path.read_text("utf-8-sig"), MIXED, "saved file")
    subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], capture_output=True)


def explorer_tests():
    @check("rename a file in Explorer")
    def _():
        folder = TMP / "files"
        folder.mkdir()
        (folder / "old.txt").write_text("x")
        subprocess.Popen(["explorer.exe", str(folder)])
        h = wait_front({"CabinetWClass"}, 20)
        keyboard(h, True)
        look(opening=True)
        x, y = control(h, lambda c: c.ControlTypeName == "ListItemControl" and c.Name.startswith("old"), 10)
        look(False)
        act("left_click", coordinate=model(x, y))
        act("key", text="F2")
        def chain(auto):
            c, out = auto.GetFocusedControl(), []
            for _ in range(6):
                if not c: break
                out.append((c.ControlTypeName, c.ClassName, c.AutomationId)); c = c.GetParentControl()
            return out
        time.sleep(.3); print("DEBUG", uia(chain))
        act("type", text="curl חדש 2\n")
        got = until(lambda: [p.name for p in folder.iterdir()], ["curl חדש 2.txt"], 4)
        assert got == ["curl חדש 2.txt"], got
        act("key", text="alt+F4")

    @check("search in Windows Settings")
    def _():
        os.startfile("ms-settings:display")
        h = wait_front({"ApplicationFrameWindow"}, 25)
        look(opening=True)
        x, y = control(h, lambda c: c.ControlTypeName == "EditControl", 12)
        look(False)
        act("left_click", coordinate=model(x, y))
        act("type", text="bluetooth ורמקול")
        same(until(focused, "bluetooth ורמקול"), "bluetooth ורמקול", "search box")
        act("key", text="alt+F4")

    @check("the Run box and terminals stay blocked")
    def _():
        try:
            act("key", text="win+r")
        except RuntimeError:
            return
        raise AssertionError("win+r was pressed")


def main():
    code = 1
    try:
        imports()
        began = time.monotonic()
        ui.ready.wait(60)
        time.sleep(1.5)
        ui.window.evaluate_js("document.querySelector('[data-close]')?.click()")       # the welcome
        resolution(1920, 1080)
        S._uia_pool()
        look(False)
        edge = edge_tests()
        notepad_tests(edge)
        explorer_tests()
        bad = [n for n, ok in results if not ok]
        for name, ms in sorted(times.items()):
            s = sorted(ms)
            print(f"TIME {name:20} n={len(s):3}  median {s[len(s) // 2]:6.0f} ms  worst {s[-1]:6.0f} ms")
        print(f"RESULT {len(results) - len(bad)}/{len(results)} in {time.monotonic() - began:.0f}s" + ("" if not bad else "  FAILED: " + "; ".join(bad)))
        code = 1 if bad else 0
    except BaseException:
        traceback.print_exc()
    finally:
        subprocess.run(["taskkill", "/f", "/im", "msedge.exe"], capture_output=True) if os.environ.get("CI") else None
        shutil.rmtree(TMP, ignore_errors=True)
        sys.stdout.flush()
        os._exit(code)


if __name__ == "__main__":
    dog = threading.Timer(330, lambda: (print("RESULT gave up after 5.5 minutes", flush=True), os._exit(2)))
    dog.daemon = True
    dog.start()
    from sigi.app import Api, Assistant
    from sigi.ui import ui as window
    window.create(Api(Assistant()))
    window.start(main)
