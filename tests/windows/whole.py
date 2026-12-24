# -*- coding: utf-8 -*-
"""The whole chain on real Windows: the real program with its window, wake model, speech detector and recognition (over the
internet), in the real Notepad and Edge. Only two things are not real: the microphone plays Hebrew made with edge-tts, in
real time, over the noise of a room; and Claude is a local server that speaks its protocol and answers after 1-2 seconds.

    pip install edge-tts imageio-ffmpeg
    python tests/windows/whole.py                 (Windows only; takes over mouse and keyboard, about four minutes)

Prints PASS/FAIL, the way of every sentence (end of his word -> shown -> routed -> done), what the box showed, and pictures of
it as "PHOTO name <base64 jpeg>". It depends on two free services, so it is run by hand and is no step of the build."""
import asyncio
import base64
import contextlib
import http.server
import io
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import acceptance as W                                          # noqa: E402  its helpers; it also points Sigi at a folder of its own

import numpy as np                                              # noqa: E402

RATE, CHUNK = 16000, 1280
HIM, HER = "he-IL-AvriNeural", "he-IL-HilaNeural"
CALL, STOP, THANKS = "היי סיגי", "עצור", "תודה"
SAY = {
    "call": CALL, "type": "תקליד שלום מה שלומך היום", "save": "תלחץ על שמור", "dictate": "תתחיל להקליד",
    "d1": "היום הלכתי לים עם חברים", "d2": "המים היו קרים אבל היה כיף", "d3": "מחר אני חוזר לעבודה", "enough": "סיימתי להקליד",
    "form": "תמלא את הטופס עם הפרטים של דנה", "add1": "ואחרי זה תסמן שאני מסכים", "add2": "ותבחר בצבע כחול",
    "notes": "תמלא את ההערות בשם של המנהל", "fix": "לא, תרשום שם רועי", "long": "תעבור על כל העמוד ותבדוק אותו", "stop": STOP,
    "ask": "מי כתב את התקווה", "ask2": "ובאיזו שנה הוא נולד", "other": "אמא אני כבר בא לאכול", "tv": "ועכשיו נעבור לתחזית מזג האוויר למחר",
    "free": "היינו שם שלושה ימים עם כל המשפחה", "wish": "אני רוצה לשמור את זה", "aside": "אחי אני כבר בא אליך",
    "once": "היי סיגי תפתח מחשבון", "thanks": THANKS,
}
results, story, page, utterances = [], [], [], {}
began = time.time()


def note(kind, what=""):
    story.append((time.time(), kind, what))


# ---------------------------------------------------------------- his voice
def voices():
    import edge_tts
    import imageio_ffmpeg

    def sound(mp3):
        raw = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1"],
                             input=mp3, stdout=subprocess.PIPE, check=True, timeout=60).stdout
        x = np.frombuffer(raw, np.int16).astype(np.float32)
        loud = np.nonzero(np.abs(x) > np.abs(x).max() * 0.03)[0]
        x = x[max(0, loud[0] - 400):loud[-1] + 400]             # so the end of the clip is the end of his word
        return x / np.sqrt(np.mean(x[np.abs(x) > np.abs(x).max() * 0.05] ** 2)) * 2300

    async def one(text, voice, gate):
        for _ in range(6):
            with contextlib.suppress(Exception):
                async with gate:
                    mp3 = b"".join([c["data"] async for c in edge_tts.Communicate(text, voice, rate="+5%").stream() if c["type"] == "audio"])
                return sound(mp3)
            await asyncio.sleep(2)
        raise RuntimeError("no voice for the test")

    async def every():
        gate = asyncio.Semaphore(6)
        return await asyncio.gather(*(one(t, HER if k == "tv" else HIM, gate) for k, t in SAY.items()))
    return dict(zip(SAY, asyncio.run(every())))


class Room:
    """What the microphone hears: a quiet room with a fan, and whoever talks, on one clock."""

    def __init__(self):
        self.lock, self.at, self.t0, self.clips = threading.Lock(), 0, time.time(), []
        g = np.random.default_rng(3)
        w = np.fft.rfft(g.normal(0, 1, RATE * 8)) / np.maximum(np.fft.rfftfreq(RATE * 8, 1 / RATE), 60) ** 0.7
        x = np.fft.irfft(w)
        self.noise = x / x.std() * 45

    def chunk(self):
        with self.lock:
            a, self.at = self.at, self.at + CHUNK
            out = self.noise[np.arange(a, a + CHUNK) % len(self.noise)].copy()
            for start, x in self.clips:
                lo, hi = max(a, start), min(a + CHUNK, start + len(x))
                if lo < hi:
                    out[lo - a:hi - a] += x[lo - start:hi - start]
            self.clips = [c for c in self.clips if c[0] + len(c[1]) > a]
            return np.clip(out, -32768, 32767).astype(np.int16)

    def say(self, name, x, loud=1.0, wait=0.0):
        with self.lock:
            start = max(self.at + CHUNK, self.at + int(wait * RATE))
            self.clips.append((start, x * loud))
            t = self.t0 + start / RATE
        utterances[name] = (t, t + len(x) / RATE)
        return utterances[name]


def fake_mic(room):
    from sigi import ears

    class RoomMic(ears.Mic):
        """The real one with its buffer; only the device is replaced."""

        def _open(self, first=False):
            self.alive, self.name = True, "room"
            self.changed += 1

            def play():
                room.t0 = time.time()
                room.at = 0
                while not self.closed:
                    time.sleep(max(0.0, room.t0 + (room.at + CHUNK) / RATE - time.time()))
                    self._data(room.chunk()[:, None], CHUNK, None, None)
            threading.Thread(target=play, daemon=True).start()
            return True

        def _keep(self):
            pass
    ears.Mic = RoomMic


# ---------------------------------------------------------------- Claude
def on(name, /, **a):
    return name, a, False


def hand(name, /, **a):
    return name, a, True


JOBS = (        # what is in his words -> the answers of Claude, one after the other: actions, or a text
    ("טופס", [[on("click_control", name="שם מלא"), hand("type", text="דנה כהן")], [on("click_control", name="עיר"), hand("type", text="חיפה")],
              [hand("wait", duration=1)]]),
    ("מסכים|אסכים", [[on("click_control", name="אני מסכים")]]), ("כחול", [[on("click_control", name="כחול")]]),
    ("רועי", [[on("click_control", name="הערות"), hand("key", text="ctrl+a"), hand("type", text="רועי")]]),
    ("הערות", [[on("click_control", name="הערות")], [hand("wait", duration=4), hand("key", text="ctrl+a"), hand("type", text="משה")]]),
    ("עמוד", [[hand("wait", duration=2)], [hand("wait", duration=2)], [hand("wait", duration=2)], [on("click_control", name="אדום")]]),
    ("התקווה|תקווה", ["נפתלי הרץ אימבר כתב את התקווה, והיא נכתבה כשיר בשם תקוותנו."]), ("נולד", ["הוא נולד בשנת 1856."]),
    ("לאכול|אמא", ["IGNORE"]),
)


class Claude:
    """Does what is asked in order; a correction with "לא" replaces the job it is at."""

    def __init__(self):
        self.jobs, self.seen, self.sent, self.n, self.lock = [], set(), None, 0, threading.Lock()

    def next(self, body):
        with self.lock:
            last = body["messages"][-1]["content"]
            done = {b.get("tool_use_id") for b in last if b["type"] == "tool_result" and not b.get("is_error")}
            if self.sent and self.jobs and self.jobs[0] is self.sent[0] and self.sent[1] <= done:
                self.jobs[0].pop(0)
            self.jobs = [j for j in self.jobs if j]
            for b in last:
                t = b.get("text", "")
                if t in self.seen or not t.startswith(("[יום", "[תוך")):
                    continue
                self.seen.add(t)
                if t.startswith("[יום"):
                    self.jobs = []
                note("claude", t.replace("\n", " "))
                job = next((list(steps) for words, steps in JOBS if re.search(words, t)), None)
                if job and t.startswith("[תוך כדי] לא"):
                    self.jobs[:1] = [job]
                elif job:
                    self.jobs.append(job)
                elif t.startswith("[יום"):
                    self.jobs = [["לא הבנתי, מה לעשות?"]]
            self.n += 1
            step = self.jobs[0][0] if self.jobs else "OK"
            if isinstance(step, str):
                self.jobs, self.sent = self.jobs[1:], None
                return self.n, step
            self.sent = self.jobs[0], {f"tu{self.n}_{i}" for i in range(len(step))}
            return self.n, step


class Server(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    claude, events = Claude(), []

    def log_message(self, *a):
        pass

    def send(self, kind, body):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/v1/models"):
            return self.send("application/json", json.dumps({"id": "m", "type": "model", "display_name": "m", "created_at": "2026-01-01T00:00:00Z"}).encode())
        self.send("text/html; charset=utf-8", (HERE / "whole.html").read_bytes())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/event":
            self.events.append((time.time(), body["what"], body["id"], body.get("v"), body["n"]))
            if body["what"] == "click":
                note("page", f"click {body['id']}")
            return self.send("text/plain", b"")
        if not body.get("stream"):                              # the quick mind
            q = body["messages"][0]["content"]
            new = q.split("New sentence: ")[1].split("\n")[0]
            line = "OTHER" if re.search("אחי|אמא", new) else "TYPE " + SAY["free"] if "ימים" in new and "cursor: none" not in q else \
                "PRESS שמור" if "לשמור" in new and "שמור" in q.split("Can be pressed: ")[1].split("\n")[0].split(" ; ") else "SIGI"
            note("quick", f"{line} | " + " | ".join(x[:160] for x in q.split("\n") if x.startswith(("Window", "Field", "Can", "New"))))
            time.sleep(0.45)
            return self.send("application/json", json.dumps({"id": "q", "type": "message", "role": "assistant", "model": body["model"],
                "content": [{"type": "text", "text": line}], "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 900, "output_tokens": 3}}).encode())
        n, step = self.claude.next(body)
        note("asked", f"#{n}")
        time.sleep(random.uniform(1.0, 1.9))
        note("answers", f"#{n} " + (step if isinstance(step, str) else ", ".join(s[0] for s in step)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def event(kind, **v):
            self.wfile.write(f"event: {kind}\ndata: {json.dumps(dict(type=kind, **v))}\n\n".encode())
            self.wfile.flush()
        with contextlib.suppress(OSError):
            event("message_start", message={"id": "m", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                                            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 100, "output_tokens": 1}})
            for i, s in enumerate([step] if isinstance(step, str) else step):
                if isinstance(s, str):
                    block, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": s}
                else:
                    block = {"type": "tool_use", "id": f"tu{n}_{i}", "name": s[0], "input": {}, **({"toolset_name": "computer"} if s[2] else {})}
                    delta = {"type": "input_json_delta", "partial_json": json.dumps(s[1], ensure_ascii=False)}
                event("content_block_start", index=i, content_block=block)
                event("content_block_delta", index=i, delta=delta)
                event("content_block_stop", index=i)
                time.sleep(0.25)
            event("message_delta", delta={"stop_reason": "end_turn" if isinstance(step, str) else "tool_use", "stop_sequence": None}, usage={"output_tokens": 30})
            event("message_stop")


# ---------------------------------------------------------------- what he sees
WATCH = """(() => { if (window.seen) return; window.seen = []; let last = '';
const own = q => [...document.querySelectorAll(q)].filter(e => !e.closest('.ghost')).map(e => e.textContent).join(' ').replace(/\\s+/g, ' ').trim();
const look = () => { const now = [own('#words'), own('#sub'), kind, state, open ? 'open' : 'shut'], s = JSON.stringify(now);
  if (s !== last) { last = s; seen.push([Date.now() / 1000, ...now]); } };
new MutationObserver(look).observe(document.body, {subtree: true, childList: true, attributes: true, characterData: true}); setInterval(look, 50); look(); })()"""


def seen():
    """[time, words, line beneath, whose words, state, open/shut], every change on the page so far."""
    from sigi.ui import ui
    new = ui.window.evaluate_js("seen.splice(0)") or []
    page.extend(new)
    return page


def photo(name, box=True):
    """The box is left out of screen captures; for this one moment it isn't."""
    from PIL import ImageGrab
    from sigi.ui import ui
    with ui._lock:
        ui.u32().SetWindowDisplayAffinity(ui.hwnd(), 0)
        time.sleep(0.06)
        img = ImageGrab.grab()
        ui.u32().SetWindowDisplayAffinity(ui.hwnd(), 0x11 if ui.unseen else 0)
    mid = img.width // 2
    img = img.crop((mid - 460, 0, mid + 460, 300)) if box else img.resize((img.width // 2, img.height // 2))
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=82)
    print(f"PHOTO {name} {base64.b64encode(out.getvalue()).decode()}")
    if box:                                                     # never black, whatever is behind it
        a = np.asarray(img.convert("L"))[14:70, 170:750]
        if (a < 12).mean() > 0.5:
            results.append((f"{name}: black box", False))
            print(f"FAIL {name}: the box is black")


# ---------------------------------------------------------------- the talk
def play(app, room, clips):
    from sigi.ui import ui
    until = W.until
    kind = re.compile(r"[^\w ]")

    def say(name, loud=1.0, wait=0.0, hold=True):
        end = room.say(name, clips[name], loud, wait)[1]
        if hold:
            time.sleep(max(0.0, end - time.time()))
        return end

    def bare(t):
        return " ".join(kind.sub("", str(t).replace("\n", " ").replace("\r", " ")).split())

    def rest(limit=12):
        """Nothing is on its way or being done."""
        time.sleep(0.4)
        assert until(lambda: not (app.said or app.tasks or app.working or app.ears._holding), True, limit), "still busy"

    def events(since, what="click"):
        return [e[2] for e in sorted(Server.events, key=lambda e: e[4]) if e[0] >= since and e[1] == what]

    def value(name):
        return max([(e[4], e[3]) for e in Server.events if e[1] == "input" and e[2] == name], default=(0, ""))[1]

    def shown(text, since, limit=5):
        return until(lambda: any(e[0] >= since and text in bare(e[1] + " " + e[2]) for e in seen()), True, limit)

    subprocess.Popen(["notepad.exe"])
    pad = W.wait_front({"Notepad"}, 20)

    def pad_text():
        def ask(auto):
            for c, _ in auto.WalkControl(auto.ControlFromHandle(pad), True, 8):
                if c.ControlTypeName in ("EditControl", "DocumentControl"):
                    with contextlib.suppress(Exception):
                        return c.GetValuePattern().Value
                    return c.GetTextPattern().DocumentRange.GetText(-1)
        return (W.uia(ask) or "").replace("\r\n", "\n").replace("\r", "\n")
    exe = next(p for p in (Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists())
    subprocess.Popen([str(exe), f"--user-data-dir={W.TMP / 'edge'}", "--no-first-run", "--no-default-browser-check", "--do-not-de-elevate",
                      "--start-maximized", "--disable-features=msEdgeSyncPromo", os.environ["ANTHROPIC_BASE_URL"] + "/"])
    edge = W.wait_front({"Chrome_WidgetWin_1"}, 40)
    time.sleep(4)
    W.bring(pad)
    assert until(lambda: bool(app.ears and not app.starting), True, 60), "the program did not come up"
    ready = getattr(app.ears, "writer", None)
    if ready:
        print("speech model on this PC:", bool(until(lambda: bool(ready.model), True, 120)))
    assert until(lambda: ui.clear is not None, True, 20), "the glass was not checked"
    print("glass: see-through", ui.clear, "live", ui.unseen)
    ui.window.evaluate_js(WATCH)
    time.sleep(3)

    def check(name):
        def run(fn):
            t = time.time()
            try:
                more = fn()
                results.append((name, True))
                print(f"PASS {name} [{time.time() - t:.1f}s] {more or ''}")
            except Exception as e:
                results.append((name, False))
                print(f"FAIL {name} [{time.time() - t:.1f}s] {type(e).__name__}: {str(e)[:400]}")
                print("   ", " < ".join(str(f.lineno) for f in reversed(traceback.extract_tb(e.__traceback__))))
                with contextlib.suppress(Exception):
                    photo("fail-" + re.sub(r"\W+", "-", name), False)
        return run

    @check("wake")
    def _():
        end = say("call")
        assert until(lambda: app.live, True, 5), "not awake"
        assert until(lambda: ui.shape_now, "strip", 2) == "strip", "no box"
        took = time.time() - end
        time.sleep(0.7)
        photo("1-called")
        return f"box {took * 1000:.0f} ms after his word"

    @check("type word for word")
    def _():
        end = say("type", wait=0.3, hold=False)
        time.sleep(max(0, end - 0.25 - time.time()))
        photo("2-while-he-talks")
        want = "שלום מה שלומך היום"
        got = until(pad_text, lambda t: bare(t) == want, 6)      # (a comma more or less is the ear's)
        assert bare(got) == want, f"{got!r}"
        photo("3-typed", False)
        rest()

    @check("press a button by name")
    def _():
        W.bring(edge)
        time.sleep(0.8)
        t = time.time()
        say("save")
        assert until(lambda: events(t), ["save"], 6) == ["save"], events(t)
        photo("4-pressed")
        rest()

    @check("types without being told to")
    def _():
        W.bring(pad)
        W.act("key", text="ctrl+a")
        W.act("key", text="Delete")
        time.sleep(0.3)
        end = say("free")
        got = until(pad_text, lambda t: bare(t) == SAY["free"], 6)
        assert bare(got) == SAY["free"], f"{got!r}"
        rest()
        return f"seen {(time.time() - end) * 1000:.0f} ms after his word"

    @check("presses what he means")
    def _():
        W.bring(edge)
        time.sleep(0.8)
        t = time.time()
        end = say("wish")
        assert until(lambda: events(t), ["save"], 6) == ["save"], events(t)
        took = [e[0] for e in Server.events if e[0] >= t and e[1] == "click"][0] - end
        rest()
        return f"clicked {took * 1000:.0f} ms after his word"

    @check("a word to a friend")
    def _():
        t = time.time()
        say("aside")
        time.sleep(3)
        assert not [e for e in story if e[0] >= t and e[1] in ("route", "claude", "asked")] and not events(t), "it was taken for an order"
        photo("4b-friend")

    @check("dictation, three sentences")
    def _():
        W.bring(pad)
        W.act("key", text="ctrl+a")
        W.act("key", text="Delete")
        say("dictate")
        assert until(app.dictating, True, 5), "not in dictation"
        time.sleep(0.5)
        photo("5-dictation")
        for n in ("d1", "d2", "d3"):
            say(n, wait=0.1)
            time.sleep(1.25)
        photo("6-dictated", False)
        say("enough", wait=0.3)
        assert until(app.dictating, False, 6) is False, "still in dictation"
        want = " ".join(SAY[n] for n in ("d1", "d2", "d3"))
        got = until(pad_text, lambda t: bare(t) == want, 3)
        assert bare(got) == want, f"{got!r}"
        rest()

    @check("a task, and two more while it runs")
    def _():
        W.bring(edge)
        time.sleep(0.5)
        t = time.time()
        say("form")
        assert until(lambda: any(e[1] == "asked" and e[0] >= t for e in story), True, 6), "Claude was not asked"
        a = say("add1", wait=0.3)
        photo("7-working")
        b = say("add2", wait=1.2)
        assert shown("מסכים", a - 1), "the first addition was not shown"
        assert shown("כחול", b - 1), "the second addition was not shown"
        photo("8-two-more")
        order = until(lambda: events(t), lambda e: "blue" in e, 25)
        assert (value("name"), value("city")) == ("דנה כהן", "חיפה"), (value("name"), value("city"))
        assert order == ["name", "city", "agree", "blue"], order
        rest(20)

    @check("a correction in the middle")
    def _():
        t = time.time()
        say("notes")
        assert until(lambda: "notes" in events(t), True, 10), "the field was not clicked"
        time.sleep(1.2)
        say("fix")
        assert until(lambda: value("notes"), "רועי", 12) == "רועי", value("notes")
        photo("9-corrected")
        rest(20)
        assert not [e for e in Server.events if e[0] >= t and e[3] == "משה"], "the old plan still ran"

    @check("stop")
    def _():
        t = time.time()
        say("long")
        assert until(lambda: any(e[1] == "answers" and e[0] >= t for e in story), True, 9), "it did not start"
        time.sleep(0.8)
        end = say("stop")
        assert until(lambda: app.working, False, 4) is False, "still working"
        took = time.time() - end
        time.sleep(0.4)
        photo("10-stopped")
        time.sleep(3)
        assert "red" not in events(t), "it went on"
        assert app.live, "the talk is over too"
        return f"stopped {took * 1000:.0f} ms after his word"

    @check("he talks over an answer")
    def _():
        t = time.time()
        say("ask")
        assert shown("אימבר", t, 12), "no answer"
        time.sleep(0.5)
        photo("11-answer")
        b = say("ask2", hold=False)
        time.sleep(max(0, b - 0.15 - time.time()))
        photo("12-talks-over-it")
        assert shown("1856", b, 12), "no second answer"
        time.sleep(0.4)
        photo("13-second-answer")
        rest()

    @check("talk that is not for Sigi")
    def _():
        time.sleep(3)
        t = time.time()
        say("tv", loud=0.12)
        time.sleep(2)
        assert not [e for e in story if e[0] >= t and e[1] in ("route", "claude")], "the television was taken for him"
        say("other")
        time.sleep(3)
        assert not [e for e in story if e[0] >= t and e[1] in ("route", "claude", "asked")], "it was taken for an order"
        rest()
        time.sleep(1)
        photo("14-not-for-him")
        assert not shown("IGNORE", t, 0.3) and not events(t)
        assert not any(e[0] > t + 1 and "לאכול" in e[1] for e in seen()[-1:]), "their words stayed"

    @check("quiet: the box leaves by itself")
    def _():
        t = time.time()
        assert until(lambda: ui.shape_now, "off", 45) == "off", "the box stayed"
        assert not app.live
        took = time.time() - t
        photo("15-gone")
        return f"after {took:.0f} s"

    @check("called again, all in one breath")
    def _():
        time.sleep(1)
        end = say("once")
        assert until(lambda: any(e[1] == "done" and e[0] >= end for e in story), True, 12), "nothing was done"
        found = until(lambda: W.u.FindWindowW(None, "Calculator") or W.u.FindWindowW(None, "מחשבון"), bool, 8)
        photo("16-again", False)
        assert found, "no calculator"
        rest()

    @check("thanks")
    def _():
        end = say("thanks")
        assert until(lambda: app.live, False, 5) is False, "still listening"
        assert until(lambda: ui.shape_now, "off", 6) == "off", "the box stayed"
        return f"gone {time.time() - end:.1f} s after his word"


# ---------------------------------------------------------------- start
def report():
    seen()
    rows = sorted([(t, k, w) for t, k, w in story] + [(b, "HE SAYS", f"{n}: {SAY[n]} ({e - b:.1f} s)") for n, (b, e) in utterances.items()]
                  + [(e, "end", n) for n, (b, e) in utterances.items()]
                  + [(e[0], "BOX", f"[{e[1]}] ({e[2]}) {e[3]} {e[4]} {e[5]}") for e in page], key=lambda r: r[0])
    for t, k, w in rows:
        print(f"{t - began:8.2f} {k:8} {w}")
    print("\nms after the end of his word:       shown   routed     done")
    for n, (b, e) in utterances.items():
        later = min([x for x, _ in utterances.values() if x > b], default=1e12)
        routed = next(((t, w) for t, k, w in story if k == "route" and e - 0.6 <= t <= e + 6 and (t < later + 1.5)), None)
        if not routed:
            print(f"  {n:10} {SAY[n]:36} not routed")
            continue
        words = routed[1].split("|")[0]
        final = next((x[0] for x in page if x[0] >= b and x[1] == words), None)
        done = next((t for t, k, w in story if k == "done" and t >= routed[0]), None)
        ms = lambda t: f"{(t - e) * 1000:8.0f}" if t else "       -"
        print(f"  {n:10} {SAY[n]:36}{ms(final)} {ms(routed[0])} {ms(done)}   heard: {routed[1]}")
    bad = [n for n, ok in results if not ok]
    print(f"\nRESULT {len(results) - len(bad)}/{len(results)}" + ("" if not bad else "  FAILED: " + "; ".join(bad)))
    return 1 if bad else 0


def main():
    clips = voices()
    print(f"voices ready, {time.time() - began:.0f} s")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
    from sigi import app as A
    from sigi import core
    core.CFG.update(anthropic_api_key="sk-ant-test-not-a-real-key", start_with_windows=False)
    core.save_config()
    room = Room()
    fake_mic(room)
    W.imports()
    size = W.u.GetSystemMetrics(0), W.u.GetSystemMetrics(1)
    W.resolution(1920, 1080)

    class Watched(A.Assistant):
        def route(self, text, alternatives=(), how="typed", at=None, *more):
            note("route", f"{text}|{how}|{' / '.join(alternatives)}")
            super().route(text, alternatives, how, at, *more)

        def do(self, task):
            try:
                return super().do(task)
            finally:
                note("done", task.text)

        def start(self):
            threading.Thread(target=talk, args=(self,), daemon=True).start()
            super().start()

    def talk(app):
        code = 1
        try:
            play(app, room, clips)
        except BaseException:
            results.append(("setup", False))
            traceback.print_exc()
        try:
            code = report()
            W.resolution(*size)
        except BaseException:
            traceback.print_exc()
        sys.stdout.flush()
        os._exit(code)
    A.Assistant = Watched
    dog = threading.Timer(480, lambda: (print("RESULT gave up after 8 minutes", flush=True), os._exit(2)))
    dog.daemon = True
    dog.start()
    sys.argv = sys.argv[:1]
    A.run()


if __name__ == "__main__":
    main()
