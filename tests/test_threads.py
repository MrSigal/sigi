"""Threads: stops, clicks and words that arrive at the worst moment, and hundreds of random turns that must not hang."""
import contextlib
import faulthandler
import random
import sys
import threading
import time
import types
from concurrent.futures import Future

import numpy as np
import pytest

from sigi import app as A, brain as B, ears as E, ui as U
from sigi.core import CFG, DEFAULTS

LOUD = np.full(16000, 1000, np.int16)


def until(check, limit=4.0):
    end = time.monotonic() + limit
    while not check() and time.monotonic() < end:
        time.sleep(0.003)
    return check()


def aside(fn, *a):
    t = threading.Thread(target=fn, args=a, daemon=True)
    t.start()
    return t


class Block:
    def __init__(self, d): self.d = d
    def model_dump(self, **_): return dict(self.d)


class Claude:
    """A client whose answers take a few ms. plan(text) -> list of blocks."""
    def __init__(self):
        self.asked, self.plan, self.n = [], lambda text: [("x", "תשובה")], 0
        self.messages = self.models = self

    def retrieve(self, *_): pass

    @contextlib.contextmanager
    def stream(self, **k):
        last = k["messages"][-1]["content"]
        text = next((b["text"] for b in last if b["type"] == "text" and b["text"].startswith("[יום")), "").split("\n")[-1]
        self.asked.append(text)
        self.n += 1
        yield self.events(self.plan(text), self.n)

    @staticmethod
    def events(blocks, n):
        N = types.SimpleNamespace
        yield N(type="message_start", message=N(usage=N(input_tokens=10, output_tokens=1)))
        for i, (kind, v) in enumerate(blocks):
            if isinstance(v, float):
                time.sleep(v)
                continue
            if kind == "boom":
                raise RuntimeError(v)
            yield N(type="content_block_stop", index=i, content_block=Block(
                {"type": "text", "text": v} if kind == "x" else
                {"type": "tool_use", "id": f"t{n}_{i}", "name": kind, "input": v}))
        yield N(type="message_delta", usage=N(output_tokens=5), delta=N(stop_reason="end_turn"))


class Quiet:
    def __init__(self): self.calls = []
    def __getattr__(self, name): return lambda *a, **k: (self.calls.append((name, *a)), {"ok": True})[1]


def said(text, level=1000.0, called=False, others=()):
    """A sentence whose words are already known."""
    job = Future()
    job.set_result((text, others))
    return E.Sentence(1, time.monotonic(), LOUD, level, called, job)


class Room:
    """Ears without sound: script = what he says, each a text or (when it is time, text). Notices two threads that read at once."""
    strip_name, NAME_RE, FAR = E.Ears.strip_name, E.Ears.NAME_RE, E.Ears.FAR

    def __init__(self, rnd=None):
        self.rnd, self.one, self.torn, self.on_flush = rnd, threading.Lock(), 0, None
        self.script, self.wakes, self.shown, self.levels, self.closed = [], [], [], [], False
        self.mic_ok, self.halt = True, threading.Event()

    def luck(self, p): return self.rnd is not None and self.rnd.random() < p
    def _ref(self): return 1000.0
    def heard_him(self, level): self.levels.append(level)
    def show(self, said, words): self.shown.append(words)
    def beep(self): pass
    def close(self): self.closed = True

    def read(self):
        if not self.one.acquire(blocking=False):
            self.torn += 1
            return b""
        try:
            time.sleep(0.001)
        finally:
            self.one.release()
        if self.luck(0.0005):
            raise OSError("the driver fell")
        return b""

    def flush(self):
        if self.on_flush:
            self.on_flush()

    def wait_wake(self, _):
        if self.wakes:
            w = self.wakes.pop(0)
            if isinstance(w, Exception):
                raise w
            return w
        if self.luck(0.03):
            return self.rnd.choice(["", E.voice_id.DENIED])

    def sentence(self, alive):
        while alive() and not self.halt.is_set():
            self.read()
            if self.luck(0.03):
                return said(self.rnd.choice(["בקשה בקול", "סיגי עוד משהו", "לא, השני", "עצור", "רגע", "תמשיך", "כן", "תודה", None]),
                            self.rnd.choice([100.0, 1000.0]))
            if self.script:
                when, x = self.script[0] if isinstance(self.script[0], tuple) else (None, self.script[0])
                if not when or when():
                    self.script.pop(0)
                    return x if isinstance(x, E.Sentence) else said(x)
        return None


def run(app):
    """The three threads of the real program; returns what ends the one that reads the microphone."""
    over = threading.Event()

    def listen():
        while not over.is_set():
            try:
                app.listen_once()
            except Exception as e:
                app.faults.append(e)
                if app.ears:
                    app.drop_ears()
    app.faults = []
    t = [aside(f) for f in (listen, app.follow, app.work)][0]

    def end():
        over.set()
        app.stop()
        t.join(5)
        assert not t.is_alive()
    return end


def answers(app):
    return [c[2] for c in app.page.calls if c[0] == "say"]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    page = Quiet()
    monkeypatch.setattr(A, "ui", page)
    monkeypatch.setattr(A, "save_config", lambda: True)
    monkeypatch.setattr(A, "check_key", lambda k: (True, None))
    monkeypatch.setattr(A.apps, "instant", lambda t: (lambda: "הגברתי.") if t == "תגביר" else None)
    monkeypatch.setattr(B.Spend, "FILE", tmp_path / "spend.json")
    monkeypatch.setattr(B, "SPEND", B.Spend())
    monkeypatch.setattr(A, "overlay", Quiet())
    for name in ("apps", "overlay", "ui"):
        monkeypatch.setattr(B, name, Quiet())
    pic = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAAA"}}
    monkeypatch.setattr(B, "screen", types.SimpleNamespace(held=False, picture=lambda *a: dict(pic), settle=lambda: None,
                                                           at=lambda c: c, act=lambda *a: "OK"))
    CFG.update(DEFAULTS, anthropic_api_key="sk-test", session_seconds=1.0)
    monkeypatch.setattr(A, "reading", lambda t: 0.0)
    app = A.Assistant()
    app.claude, app.page = Claude(), page
    app.load_brain()
    app.brain._client = lambda: app.claude
    app.use_ears(Room())
    app.starting = False
    end = run(app)
    yield app
    end()
    B.STOP.set()
    CFG.update(DEFAULTS)


# ------------------------------------------------------------------ the worst moment
def test_stop_just_before_the_brain_starts(lab):
    real = lab.do
    lab.do = lambda task: (lab.stop(), real(task))[1]
    lab.typed("תמחק הכול")
    assert until(lambda: lab.stopped.is_set() and not lab.working)
    assert lab.claude.asked == [] and answers(lab) == []


def test_stop_drops_what_was_waiting(lab):
    lab.claude.plan = lambda t: [("wait", 5.0)]
    for t in ("אחת", "תפתח שתיים", "תפתח שלוש"):
        lab.typed(t)
    assert until(lambda: lab.claude.asked)
    lab.stop()
    assert until(lambda: not lab.working, 0.5) and not lab.tasks and not lab.brain.steer
    time.sleep(0.05)
    assert len(lab.claude.asked) == 1


def test_a_sentence_on_its_way_does_not_start_after_a_stop(lab):
    late = E.Sentence(1, time.monotonic(), LOUD, 1000.0, False, Future())
    real = lab.ears.strip_name
    lab.ears.strip_name = lambda *a: (lab.stop(), real(*a))[1]        # stopped while this sentence is looked at
    lab.ears.script = [late]
    lab.call()
    assert until(lambda: lab.said)
    late.job.set_result(("תמחק הכול", ()))
    assert until(lambda: not lab.said and not lab.live)
    time.sleep(0.05)
    assert lab.claude.asked == [] and not lab.tasks


def test_a_question_that_was_stopped_cannot_be_approved(lab):
    brain, real = lab.brain, lab.brain.consent.ask_for
    lab.claude.plan = lambda t: [("power", {"action": "shutdown"})]
    brain.consent.ask_for = lambda *a: (brain.stop(), real(*a))[1]
    assert brain.ask("כבה") == "" and brain.consent.answer("כן") is None


def test_nothing_runs_after_stop(lab):
    ran = []
    B.STOP.set()
    with pytest.raises(B.Stopped):
        B._aside(lambda: ran.append(1))
    assert not ran


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_reading_thread_always_reports(lab, monkeypatch):
    monkeypatch.setattr(B.SPEND, "add", lambda *a: 1 / 0)
    lab.claude.plan = lambda t: [("x", "כן")]
    out = []
    t = aside(lambda: out.append(lab.brain.ask("שאלה")))
    t.join(4)
    assert out


def test_learning_that_took_too_long_ends(lab):
    go = threading.Event()
    seen = []

    def slow():
        seen.append(lab.over.wait(3))
        go.set()
    with pytest.raises(TimeoutError):
        lab.in_loop(slow, 0.2)
    assert until(lambda: seen == [True])


def test_quit_even_when_something_is_stuck(lab, monkeypatch):
    left = threading.Event()
    monkeypatch.setattr(A.os, "_exit", lambda code: left.set())
    go = threading.Event()
    lab.stop = lambda: go.wait(20)
    t = aside(lab.quit)
    try:
        assert left.wait(5)
    finally:                                      # it must end while _exit is still the fake one, or it ends pytest
        go.set()
        t.join(5)


def test_a_stuck_sound_driver_does_not_hold_the_loop(monkeypatch):
    class Stream:
        def __init__(self, **_): self.open = True
        def start(self): pass
        def close(self): self.open = False
        abort = close
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(InputStream=Stream, _terminate=lambda: 0, _initialize=lambda: 0))
    mic = E.Mic()
    stream = mic.stream
    mic.lock.acquire()                            # a restart that doesn't come back
    t = aside(mic.close)
    t.join(4)
    assert not t.is_alive()
    mic.lock.release()
    assert until(lambda: not stream.open)         # and once it does, the microphone is let go


def test_the_last_shape_wins(monkeypatch):
    page, seen = U.UI(), []
    monkeypatch.setattr(U, "OS", "Windows")
    page.hwnd, page._physical, page._shape = lambda: 1, contextlib.nullcontext, lambda mode, h: seen.append(mode)
    with page._lock:
        a = aside(page.shape, "strip")
        time.sleep(0.05)
        b = aside(page.shape, "off")
        time.sleep(0.05)
    a.join(2), b.join(2)
    assert seen[-1] == "off" and len(seen) == 1


# ------------------------------------------------------------------ everything at once
@pytest.mark.parametrize("seed", [1, 2])
def test_a_wild_conversation(lab, monkeypatch, seed):
    rnd, rooms, api = random.Random(seed), [], A.Api(lab)
    broken, faults = [], []
    monkeypatch.setattr(A.voice_id, "enroll", lambda clips: (True, ""))
    monkeypatch.setattr(threading, "excepthook", lambda a: broken.append(a))
    monkeypatch.setattr(A.log, "exception", lambda *a: faults.append(sys.exc_info()[1]))

    def ears():
        rooms.append(Room(random.Random(rnd.random())))
        return rooms[-1]
    ears.is_stop, ears.FAR, ears.NAME_RE = E.Ears.is_stop, E.Ears.FAR, E.Ears.NAME_RE
    monkeypatch.setattr(A, "Ears", ears)
    lab._later = lambda: None
    lab.ears = None
    lab.claude.plan = lambda t: rnd.choice([
        [("x", "תשובה קצרה")], [("x", "OK")], [("x", "IGNORE")], [("boom", "x")], [("wait", 0.02), ("x", "זה לקח זמן")],
        [("open_app", {"name": "chrome"}), ("wait", 0.01)], [("draw_on_screen", {"kind": "circle", "x": 5, "y": 5}), ("x", "כאן")],
        [("power", {"action": "sleep"})]])
    acts = [lambda: lab.typed("בקשה"), lambda: lab.typed("בקשה"), lambda: lab.typed("עצור"), lambda: lab.typed("תגביר"), lab.call, lab.call,
            lab.stop, lambda: lab.typed("כן"), lambda: lab.typed("רגע"), lambda: lab.typed("לא, השני"), api.get_settings,
            lambda: api.save_settings({"daily_cap": 2}), lambda: api.save_settings({"anthropic_api_key": "sk-test"}), api.enroll_voice]
    try:
        faulthandler.dump_traceback_later(25, exit=False)
        n, end = 0, time.monotonic() + 7          # (a busy build server gets fewer rounds, not a failure)
        while n < 300 and time.monotonic() < end:
            n += 1
            helpers = [aside(rnd.choice(acts)) for _ in range(rnd.randint(1, 4))]
            time.sleep(rnd.random() * 0.02)
            if n % 15:
                continue
            for h in helpers:
                h.join(12)
                assert not h.is_alive(), "a page call or the hotkey is stuck"
            lab.stop()                            # after a stop a new request must always get through, and soon
            text = f"בדיקה {n}"
            time.sleep(0.02)
            for _ in range(3):                    # (a spoken "עצור" may still end one of them)
                lab.typed(text)
                if until(lambda: text in str(lab.claude.asked) or text in str(lab.brain.history), 3):
                    break
            else:
                raise AssertionError(f"stuck: live {lab.live} working {lab.working} paused {lab.brain.paused.is_set()}")
        assert n >= 30 and len(lab.claude.asked) >= 15
        assert not broken and sum(r.torn for r in rooms) == 0
        assert {type(e) for e in faults + lab.faults} <= {OSError}, faults
        lab.stop()
        assert until(lambda: not lab.working and not lab.live)
    finally:
        faulthandler.cancel_dump_traceback_later()
