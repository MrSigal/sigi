"""A whole live session, simulated: scripted sound goes through the real ears, app and brain. Only the microphone, the speech
detector, Google and Claude are fake. Everything runs 10 times faster than life; times in the scripts are seconds of real life."""
import sys
import threading
import time
import types

import numpy as np
import pytest

from sigi import app as A, brain as B, ears as E
from sigi.core import CFG, DEFAULTS
from test_threads import Block, Quiet, run, until

FAST = 10.0
HIM, SECOND, TV = 2000, 900, 400                  # loudness of him, of somebody beside him and of a television


class Mic:
    """Gives the scripted sound, a chunk each 80 ms (of that life). In a chunk every sample is ±(loudness + number of the sentence)."""
    alive, changed, closed = True, 1, False

    def __init__(self):
        self.script, self.t0, self.n, self.back = [], time.monotonic(), 0, []

    def read(self):
        if self.back:
            return self.back.pop(0)
        left = self.t0 + (self.n + 1) * E.STEP / FAST - time.monotonic()
        if left > 0:
            time.sleep(left)
        now, self.n = self.n * E.STEP, self.n + 1
        x = np.zeros(E.CHUNK, np.int16)
        for k, (at, _, long, loud) in enumerate(self.script):
            if at <= now < at + long and loud > abs(int(x[0])):
                x[::2], x[1::2] = loud + k, -(loud + k)
        return x

    def unread(self, chunks): self.back = list(chunks) + self.back
    def clear(self): self.back = []
    def close(self): pass


class Claude:
    """plan(his words) -> [(kind, value)]; ("think", sec) = still writing. Remembers when each request came and with which words."""
    def __init__(self, sim):
        self.sim, self.asked, self.messages, self.plan = sim, [], self, lambda words, n: [("x", "OK")]

    def stream(self, **k):
        import contextlib
        new = [b["text"].split("\n")[-1] for b in k["messages"][-1]["content"] if b["type"] == "text" and "[" in b["text"]]
        self.asked.append((self.sim.now(), new))
        N, blocks, n = types.SimpleNamespace, self.plan(new, len(self.asked)), len(self.asked)

        def events():
            yield N(type="message_start", message=N(usage=N(input_tokens=10, output_tokens=1)))
            for i, (kind, v) in enumerate(blocks):
                if kind == "think":
                    time.sleep(v / FAST)
                    continue
                d = {"type": "text", "text": v} if kind == "x" else {"type": "tool_use", "id": f"t{n}_{i}", "name": "key", "input": {"text": v},
                                                                    "toolset_name": "computer"}
                yield N(type="content_block_stop", index=i, content_block=Block(d))
            yield N(type="message_delta", usage=N(output_tokens=5), delta=N(stop_reason="end_turn"))
        return contextlib.nullcontext(events())


class Sim:
    def __init__(self):
        self.mic, self.net, self.typed, self.sent = Mic(), 0.35, [], []

    def now(self): return (time.monotonic() - self.mic.t0) * FAST

    def google(self, pcm):
        """Writes down the sentence that is loudest in this sound; a part of it when it is not over yet."""
        x = np.abs(np.frombuffer(pcm, np.int16)[::E.CHUNK].astype(int))
        time.sleep(self.net / FAST)
        for k, (_, text, long, loud) in enumerate(self.mic.script):
            part = np.count_nonzero(x == loud + k) * E.STEP / long
            if part > 0.2:
                words = text.split()
                said = " ".join(words[:max(1, round(len(words) * min(1, part + 0.12)))])
                self.sent.append(said)
                return [{"transcript": said, "confidence": 0.9}]
        return []


@pytest.fixture
def sim(monkeypatch, tmp_path):
    s = Sim()
    monkeypatch.setitem(sys.modules, "speech_recognition", types.SimpleNamespace(Recognizer=lambda: types.SimpleNamespace()))
    monkeypatch.setattr(E, "Mic", lambda: s.mic)
    monkeypatch.setattr(E, "keep_line_open", lambda: None)

    def models(self):
        self.ww, self.vad = types.SimpleNamespace(reset=lambda: None), None
    monkeypatch.setattr(E.Ears, "_load_models", models)
    monkeypatch.setattr(E.Ears, "speech_prob", lambda self, c: float(abs(int(c[0])) > 100))
    monkeypatch.setattr(E.Ears, "_score", lambda self, c: 0.95 if any(
        abs(int(c[0])) == loud + k and text.startswith("היי סיגי") for k, (_, text, _, loud) in enumerate(s.mic.script)) else 0.0)
    monkeypatch.setattr(E.Ears, "_ask", lambda self, pcm: s.google(pcm))
    s.page = Quiet()
    for m in (A, B, E):
        monkeypatch.setattr(m, "ui", s.page)
    monkeypatch.setattr(A, "overlay", Quiet())
    monkeypatch.setattr(B, "overlay", Quiet())
    monkeypatch.setattr(B, "apps", Quiet())
    monkeypatch.setattr(A.apps, "instant", lambda t: None)
    monkeypatch.setattr(E.apps, "instant", lambda t: None)
    clock = types.SimpleNamespace(monotonic=lambda: time.monotonic() * FAST, sleep=lambda sec: time.sleep(sec / FAST))
    monkeypatch.setattr(A, "time", clock)
    monkeypatch.setattr(E, "time", clock)
    monkeypatch.setattr(A, "reading", lambda t: 3.0)
    monkeypatch.setattr(B.Spend, "FILE", tmp_path / "spend.json")
    monkeypatch.setattr(B, "SPEND", B.Spend())
    pic = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAAA"}}

    def act(name, a):
        s.typed.append(a["text"])
        return "OK"
    monkeypatch.setattr(B, "screen", types.SimpleNamespace(held=False, picture=lambda *a: dict(pic), settle=lambda *a: None, act=act))
    CFG.update(DEFAULTS, anthropic_api_key="sk-test", session_seconds=25.0)
    app = s.app = A.Assistant()
    app.load_brain()
    s.claude = Claude(s)
    app.brain._client = lambda: s.claude
    app.warm = lambda: None
    app.use_ears(E.Ears())
    app.starting, app.page = False, s.page
    routed, real = [], app.route

    def route(text, *a, **k):
        routed.append((s.now(), text))
        t = time.perf_counter()
        real(text, *a, **k)
        s.slowest = max(getattr(s, "slowest", 0), time.perf_counter() - t)
    app.route, s.routed = route, routed

    def play(*script, plan=None):
        """script: (second, words, how long he says it[, loudness])"""
        if plan:
            s.claude.plan = plan
        s.mic.script = [(*x, HIM)[:4] for x in script]
        s.mic.t0, s.mic.n = time.monotonic(), 0
        s.end = end = run(app)
        return end
    s.play = play
    yield s
    s.end()
    B.STOP.set()
    CFG.update(DEFAULTS)


def texts(sim): return [t for _, t in sim.routed]
def answers(sim): return [c[2] for c in sim.page.calls if c[0] == "say"]
def idle(sim): return lambda: not sim.app.live and not sim.app.working


def test_four_things_in_six_seconds_while_the_first_still_runs(sim):
    done = []

    def plan(words, n):
        done.append(words)
        return [("think", 9.0), ("x", "פתחתי")] if n == 1 else [("x", "הכול מוכן")]
    say = [(1.0, "היי סיגי תפתח את המייל", 1.8), (4.2, "תפתח גם את היומן", 1.0), (6.1, "תחפש טיסות לרומא", 1.0), (8.0, "וכמה מעלות בחוץ", 1.0)]
    sim.play(*say, plan=plan)
    assert until(lambda: len(sim.routed) == 4, 3)
    assert texts(sim) == ["תפתח את המייל", "תפתח גם את היומן", "תחפש טיסות לרומא", "וכמה מעלות בחוץ"]
    late = [t - (at + long) for (t, _), (at, _, long) in zip(sim.routed, say)]
    assert max(late) < 1.6                                         # his pause (0.9 s) and the end of the chunk; Google runs beside it
    assert sim.slowest < 0.05 and sim.app.working and len(done) == 1
    assert ("js", "waiting", 3) in sim.page.calls
    assert until(lambda: len(done) == 2, 3)                        # and when the first is done Claude gets the whole list, in his order
    assert [w for w in done[1] if "תוך כדי" in w] == ["[תוך כדי] תפתח גם את היומן", "[תוך כדי] תחפש טיסות לרומא", "[תוך כדי] וכמה מעלות בחוץ"]
    assert until(lambda: answers(sim) == ["פתחתי", "הכול מוכן"], 2)      # nothing of it is lost
    assert until(idle(sim), 6)


def test_a_correction_cuts_what_is_being_written(sim):
    sim.play((1.0, "היי סיגי תסגור את הטאב", 1.6), (5.0, "לא את הטאב השני", 1.2),
             plan=lambda w, n: [("key", "a"), ("think", 6.0), ("key", "wrong")] if n == 1 else [("key", "right"), ("x", "OK")] if n == 2 else [("x", "OK")])
    assert until(lambda: len(sim.claude.asked) >= 2, 2)
    assert sim.claude.asked[1][0] - 6.2 < 1.8 and sim.claude.asked[1][1][-1] == "[תוך כדי] לא את הטאב השני"
    assert until(idle(sim), 6) and sim.typed == ["a", "right"]     # what was done stays done, the wrong step never came


def test_stop_in_the_middle_and_then_something_new(sim):
    sim.play((1.0, "היי סיגי תכתוב לו מכתב", 1.6), (5.0, "עצור", 0.5), (7.0, "תפתח במקום זה מחשבון", 1.4),
             plan=lambda w, n: [("think", 1.0), ("key", "a"), ("think", 9.0), ("key", "b")] if n == 1 else [("x", "OK")])
    assert until(lambda: ("toast", "עצרתי") in sim.page.calls, 2)
    assert sim.now() - 5.5 < 1.3                                   # including 0.35 s of Google
    assert until(lambda: len(sim.claude.asked) == 2, 2) and until(idle(sim), 6) and sim.typed == ["a"]


def test_a_stop_overtakes_a_sentence_google_is_still_busy_with(sim):
    real = sim.google
    sim.google = lambda pcm: (np.max(np.abs(np.frombuffer(pcm, np.int16))) == HIM + 1 and time.sleep(5 / FAST), real(pcm))[1]
    sim.play((1.0, "היי סיגי תכתוב לו מכתב", 1.6), (4.5, "תמחק את כל הקבצים", 1.2), (7.8, "עצור", 0.5), plan=lambda w, n: [("think", 9.0)])
    assert until(lambda: "עצור" in texts(sim), 3)
    time.sleep(0.6)
    assert texts(sim) == ["תכתוב לו מכתב", "עצור"] and len(sim.claude.asked) == 1


def test_wait_and_go_on(sim):
    sim.play((1.0, "היי סיגי תמלא את הטופס", 1.6), (4.2, "רגע", 0.5), (9.0, "תמשיך", 0.6),
             plan=lambda w, n: [("think", 4.0), ("key", "a"), ("x", "OK")] if n == 1 else [("x", "OK")])
    assert until(lambda: ("action", "מחכה לך") in sim.page.calls, 2)
    assert not sim.typed
    assert until(lambda: sim.typed == ["a"], 2) and sim.now() > 9.0
    assert until(idle(sim), 6) and len(sim.claude.asked) == 2


def test_long_quiet_ends_it_and_a_pause_does_not(sim):
    sim.play((1.0, "היי סיגי תפתח את המייל", 1.8), (17.0, "ועכשיו את היומן", 1.2))
    assert until(lambda: len(sim.claude.asked) == 2, 4)            # 14 seconds of quiet, and no name needed
    assert until(idle(sim), 5) and 41 < sim.now() < 50
    assert [c for c in sim.page.calls if c[0] == "state"][-1] == ("state", "idle")


def test_two_people_and_a_television(sim):
    """The one beside him is heard, and Claude finds that it isn't for Sigi; the television isn't even sent to be written down."""
    def plan(words, n):
        return [("x", "IGNORE")] if "אמא" in words[-1] else [("x", "OK")]
    sim.play((1.0, "היי סיגי תפתח את המייל", 1.8), (4.0, "חדשות הערב עם יונית", 9.0, TV), (6.0, "תענה לו שאני מגיע", 1.4),
             (14.0, "אמא איפה המפתחות שלי", 1.4, SECOND), (17.0, "ותפתח את היומן", 1.2), plan=plan)
    assert until(lambda: len(sim.claude.asked) == 4, 5)
    assert texts(sim) == ["תפתח את המייל", "תענה לו שאני מגיע", "אמא איפה המפתחות שלי", "ותפתח את היומן"]
    assert not any("חדשות" in t for t in sim.sent) and "אמא" not in str(sim.app.brain.history)


def test_his_words_and_the_work_are_on_the_screen_together(sim):
    sim.play((1.0, "היי סיגי תפתח את המייל", 1.8), (5.0, "ותגיד לי מה יש ביומן של מחר", 2.5),
             plan=lambda w, n: [("key", "a"), ("think", 2.0), ("key", "b"), ("think", 6.0), ("x", "OK")] if n == 1 else [("x", "OK")])
    assert until(lambda: len(sim.routed) == 2, 3)
    calls = sim.page.calls
    first = calls.index(("action", "לוחץ על מקש"))
    live = [c for c in calls[first:] if c[0] == "hearing" and c[1].startswith("ותגיד")]
    assert len(live) >= 2 and sum(c[0] == "action" for c in calls[first:]) == 2
    assert not any(c in (("state", "idle"), ("state", "listening")) for c in calls[first:calls.index(live[-1])])


def quick(sim, rule):
    """A quick mind that answers after 0.5 s (of that life): rule(new sentence) -> its line."""
    def create(**k):
        q = k["messages"][0]["content"]
        time.sleep(0.5 / FAST)
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=rule(q.split("New sentence: ")[1].split("\n")[0]))],
                                     usage=types.SimpleNamespace(input_tokens=1, output_tokens=1))
    sim.claude.create = create


def test_talk_with_others_never_reaches_the_work(sim):
    quick(sim, lambda t: "SIGI" if "תפתח" in t else "OTHER")
    sim.play((1.0, "היי סיגי תפתח את המייל", 1.8), (4.5, "אחי אני כבר בא אליך", 1.4), (7.5, "ותפתח גם את היומן", 1.4), (11.0, "איזה יום ארוך היה", 1.4),
             plan=lambda w, n: [("think", 6.0), ("x", "OK")] if n == 1 else [("x", "OK")])
    assert until(lambda: len(sim.claude.asked) == 2, 4) and until(idle(sim), 6)
    assert texts(sim) == ["תפתח את המייל", "ותפתח גם את היומן"] and len(sim.claude.asked) == 2
    assert not any("אחי" in str(c) or "ארוך" in str(c) for c in sim.claude.asked) and ("js", "waiting", 2) not in sim.page.calls


def test_a_simple_step_is_done_without_the_brain_and_sooner(sim, monkeypatch):
    done = []
    monkeypatch.setattr(A.direct, "scene", lambda: {"field": "x", "names": []})
    monkeypatch.setattr(A.direct, "put", lambda t: done.append((sim.now(), t)) or "")
    quick(sim, lambda t: "TYPE" if "קורה" in t else "OPEN discord")
    monkeypatch.setattr(A.apps, "open_app", lambda n: done.append((sim.now(), n)) or {"ok": True})
    sim.play((1.0, "היי סיגי היי אחי מה קורה", 1.8), (5.0, "אני רוצה לדבר עם החברים", 1.5))
    assert until(lambda: len(done) == 2, 3), (done, sim.routed, sim.claude.asked)
    assert [d for _, d in done] == ["היי אחי מה קורה", "discord"] and not sim.claude.asked
    assert done[0][0] - 2.8 < 1.4 and done[1][0] - 6.5 < 1.4
