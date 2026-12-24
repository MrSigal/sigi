"""The live session with fake ears and a fake brain: no Windows, sound or network."""
import threading
import time
import types

import pytest

from sigi import app as A
from sigi.brain import Consent
from sigi.core import CFG, DEFAULTS
from sigi.ears import Ears
from sigi.voiceid import DENIED
from test_threads import Room, run, said, until


class FakeBrain:
    """ask() takes as long as `gate` is closed."""
    def __init__(self):
        self.asked, self.answers, self.added, self.how = [], [], [], []
        self.error, self.ignored, self.guiding, self.busy, self.heard = "", False, False, False, ("", ())
        self.marks, self.click_next, self.leaving = [], False, 0.0
        self.stops, self.gate, self.paused = 0, None, threading.Event()
        self.consent, self.on_answer = Consent(), None

    def ask(self, text, off=None):
        self.asked.append(text)
        self.how.append(self.heard)
        self.ignored, self.busy = False, True
        if self.gate:
            self.gate.wait(5)
        self.busy = False
        a = self.answers.pop(0) if self.answers else ""
        if isinstance(a, Exception):
            raise a
        if a == "IGNORE":
            self.ignored = True
            return ""
        return a

    def correct(self, text, now=True, alternatives=()):
        if self.busy:
            self.added.append((text, now))
        return self.busy

    def pause(self):
        if self.busy:
            self.paused.set()
        return self.busy

    def resume(self): self.paused.clear()

    def stop(self):
        self.stops += 1
        if self.gate:
            self.gate.set()

    def warm(self): pass
    def look(self): pass


@pytest.fixture
def ui(monkeypatch):
    calls = []

    class Rec:
        def __getattr__(self, name):
            return lambda *a, **k: calls.append((name, *a))
    rec = Rec()
    rec.calls = calls
    monkeypatch.setattr(A, "ui", rec)
    monkeypatch.setattr(A, "save_config", lambda: True)
    monkeypatch.setattr(A.apps, "instant", lambda t: (lambda: "הגברתי.") if t == "תגביר" else None)
    CFG.update(DEFAULTS, session_seconds=1.0)
    monkeypatch.setattr(A, "reading", lambda t: 0.0)
    yield rec
    CFG.update(DEFAULTS)


@pytest.fixture
def app(ui):
    a = A.Assistant()
    a.use_ears(Room())
    a.brain, a.page, a.starting = FakeBrain(), ui, False
    end = run(a)
    yield a
    end()


def talk(app, *script, how="wake"):
    app.ears.script = list(script)
    if how == "wake":
        app.ears.wakes = [None, ""]
    else:
        app.call()
    assert until(lambda: not app.ears.script)


def over(app):
    return until(lambda: not app.live and not app.working)


def answers(ui):
    return [c[2] for c in ui.calls if c[0] == "say"]


def test_he_calls_talks_and_the_box_leaves(app, ui):
    app.brain.answers = ["כתוב שלום"]
    talk(app, said("היי סיגי, מה כתוב פה", called=True, others=("מה כתוב פו",)))
    assert over(app) and app.brain.asked == ["מה כתוב פה"] and answers(ui) == ["כתוב שלום"]
    assert app.brain.how == [("called", ["מה כתוב פו"])] and app.ears.shown == ["מה כתוב פה"]
    assert [c for c in ui.calls if c[0] == "js" and c[1] == "conversation"] == [("js", "conversation", True), ("js", "conversation", False)]
    assert [c for c in ui.calls if c[0] == "state"][-1] == ("state", "idle")


def test_exact_commands_need_no_brain(app, ui, monkeypatch):
    app.typed("תגביר")
    assert until(lambda: answers(ui) == ["הגברתי."]) and app.brain.asked == []
    monkeypatch.setattr(A.apps, "instant", lambda t: lambda: None)       # did not work out
    app.typed("תפתח משהו")
    assert until(lambda: [q.split("\n")[0] for q in app.brain.asked] == ["תפתח משהו"])


def test_typing_needs_no_ears(app):
    app._later = lambda: None
    app.ears, app._ears_at = None, time.monotonic() + 99
    app.typed("  open chrome ")
    assert until(lambda: app.brain.asked == ["open chrome"])


def test_everything_said_while_he_works_arrives_at_once(app, ui):
    app.brain.gate = threading.Event()
    busy = lambda: app.brain.busy                                         # noqa: E731
    talk(app, "תפתח את המייל", (busy, "תפתח גם ספוטיפיי"), "לא, את הטאב השני", "וכמה זה 12 כפול 12", "תגביר")
    assert until(lambda: answers(ui) == ["הגברתי."])                      # that one needn't wait
    assert app.brain.added == [("תפתח גם ספוטיפיי", False), ("לא, את הטאב השני", True), ("וכמה זה 12 כפול 12", False)]
    assert ("js", "waiting", 2) in ui.calls and app.brain.asked == ["תפתח את המייל"]
    app.brain.gate.set()
    assert over(app) and [c for c in ui.calls if c[1:2] == ("waiting",)][-1] == ("js", "waiting", 0)


def test_what_came_a_moment_too_late_for_the_task_is_the_next_one(app):
    app.brain.correct = lambda *a, **k: False
    app.brain.gate = threading.Event()
    talk(app, "אחת", (lambda: app.brain.busy, "לא, שתיים"), "תפתח שלוש", how="hotkey")
    assert until(lambda: len(app.tasks) == 2)
    app.brain.gate.set()
    assert over(app) and app.brain.asked == ["אחת", "לא, שתיים", "תפתח שלוש"]


def test_stop_by_voice_goes_on_listening(app, ui):
    app.brain.gate, app.brain.answers = threading.Event(), ["לא אמור להופיע"]
    talk(app, "תעשה משהו ארוך", (lambda: app.brain.busy, "עצור"), (lambda: not app.working, "ועכשיו משהו אחר"))
    assert over(app) and app.brain.asked == ["תעשה משהו ארוך", "ועכשיו משהו אחר"] and app.brain.stops == 1
    assert ("toast", "עצרתי") in ui.calls and "לא אמור להופיע" not in answers(ui)


def test_hotkey_ends_everything(app, ui):
    app.brain.gate = threading.Event()
    talk(app, "תעשה משהו ארוך")
    assert until(lambda: app.brain.busy)
    app.call()
    assert until(lambda: not app.live and not app.working, 0.3) and ("toast", "עצרתי") in ui.calls


@pytest.mark.parametrize("word", ["תודה", "זהו, תודה.", "לא משנה", "עצור", "תודה סיגי"])
def test_goodbye_ends_it(app, word):
    CFG["session_seconds"] = 30.0
    talk(app, "שאלה", (lambda: app.brain.asked and not app.working, word))
    assert over(app) and app.brain.asked == ["שאלה"] and app.brain.stops == 1


def test_thanks_in_the_middle_lets_him_finish(app, ui):
    CFG["session_seconds"] = 30.0
    app.brain.gate, app.brain.answers = threading.Event(), ["מצאתי"]
    talk(app, "תחפש", (lambda: app.brain.busy, "תודה"))
    assert until(lambda: app.bye) and app.live and app.brain.stops == 0
    app.brain.gate.set()
    assert over(app) and answers(ui) == ["מצאתי"]


@pytest.mark.parametrize("word,off", [("תודה", True), ("עצור", False)])
def test_thanks_does_not_call_off_a_shutdown(app, word, off):
    app.brain.leaving = 5.0
    app.typed(word)
    assert (app.brain.leaving == 0.0) is off and app.brain.stops == 1


def test_others_in_the_room(app, ui):
    app.brain.answers = ["", "IGNORE", ""]
    talk(app, "בקשה", (lambda: not app.working, said("מישהו רחוק", 100.0)), said("אמא מה יש לאכול", 600.0), (lambda: not app.working, "ועוד בקשה"))
    assert over(app) and app.brain.asked == ["בקשה", "אמא מה יש לאכול", "ועוד בקשה"]
    assert ("js", "forgetLast") in ui.calls and "מישהו רחוק" not in app.ears.shown


def test_talk_of_others_does_not_keep_the_session_open(app):
    app.brain.answers, app.brain.asked = ["", *["IGNORE"] * 40], []
    app.ears.script = ["בקשה"]
    app.ears.wakes = [""]
    assert until(lambda: app.brain.asked and not app.working)
    end = time.monotonic() + 1.0 + 0.5
    app.ears.script = [(lambda at=time.monotonic() + n * 0.1: time.monotonic() > at, "דיבורים של אחרים") for n in range(40)]
    assert over(app) and time.monotonic() < end


def test_only_my_voice(app, monkeypatch):
    monkeypatch.setattr(A.voice_id, "allowed", lambda pcm, wake=False: False)
    talk(app, "אני לא הוא")
    assert over(app) and app.brain.asked == []


def test_error_in_one_task_does_not_end_the_loop(app, ui):
    app.brain.answers = [RuntimeError("x"), "טוב"]
    app.typed("א א")
    app.typed("ב ב")
    assert until(lambda: answers(ui) == ["טוב"]) and ("toast", A.OOPS, "error") in ui.calls


def test_broken_ears_are_replaced(app, monkeypatch):
    old, new = app.ears, Room()
    new.wakes, new.script = [""], ["אני כאן"]
    monkeypatch.setattr(A, "Ears", type("New", (), {"__new__": lambda c: new, "is_stop": Ears.is_stop, "FAR": Ears.FAR, "NAME_RE": Ears.NAME_RE}))
    app._ears_wait = 0.01
    old.wakes = [OSError("gone")]
    assert until(lambda: app.brain.asked == ["אני כאן"]) and old.closed and app.ears is new


def test_no_microphone_opens_the_writing_box(app, ui):
    app.ears.mic_ok = False
    app.call()
    assert until(lambda: ("write",) in ui.calls)


def test_stranger_is_told_once(app, ui):
    app.ears.wakes = [DENIED, DENIED]
    assert until(lambda: not app.ears.wakes)
    time.sleep(0.02)
    assert sum(c[0] == "toast" for c in ui.calls) == 1


def test_no_key_opens_settings(app, ui):
    app.brain.error, app.brain.answers = "no_key", ["חסר מפתח"]
    app.typed("מה זה")
    assert until(lambda: ("settings",) in ui.calls)


def test_no_internet_is_said_and_unclear_words_too(app, ui):
    from concurrent.futures import Future
    lost = said("")
    lost.job = Future()
    lost.job.set_exception(OSError())
    talk(app, lost, said(None))
    assert until(lambda: sum(c[0] == "toast" for c in ui.calls) == 2) and app.brain.asked == []


# ------------------------------------------------------------------ the page
def test_settings_never_show_the_key(app):
    CFG["anthropic_api_key"] = "sk-ant-secret-123"
    s = A.Api(app).get_settings()
    assert "sk-ant-secret-123" not in str(s) and s["has_key"] is True
    assert {"version", "spent_today", "voice_enrolled", "mic_ok"} <= set(s)


def test_save_settings(app, monkeypatch):
    api = A.Api(app)
    app.hotkey = types.SimpleNamespace(set=lambda c: c != "ctrl+alt+x")
    monkeypatch.setattr(A, "check_key", lambda k: (True, None) if "good" in k else ("poor" in k, "לא"))
    assert api.save_settings({"daily_cap": 3})["ok"] and CFG["daily_cap"] == 3
    assert not api.save_settings({"model": "gpt"})["ok"]
    assert not api.save_settings({"hotkey": "ctrl+alt+x"})["ok"] and CFG["hotkey"] == DEFAULTS["hotkey"]
    assert not api.save_settings({"anthropic_api_key": "sk-ant-bad"})["ok"] and not CFG["anthropic_api_key"]
    assert api.save_settings({"anthropic_api_key": "sk-ant-poor"}) == {"ok": False, "error": "לא"}        # no credit yet
    assert CFG["anthropic_api_key"] == "sk-ant-poor"
    assert api.save_settings({"anthropic_api_key": "sk-ant-good"})["ok"]
    monkeypatch.setattr(A, "save_config", lambda: False)
    assert not api.save_settings({"daily_cap": 9})["ok"] and CFG["daily_cap"] == 3
    assert not api.save_settings({"only_my_voice": True})["ok"]


def test_enroll_runs_on_the_thread_of_the_microphone(app, monkeypatch):
    got = []
    monkeypatch.setattr(A.voice_id, "enroll", lambda clips: got.append(len(clips)) or (True, ""))
    app.ears.script = ["היי סיגי"] * 4
    assert A.Api(app).enroll_voice() == {"ok": True}
    assert got == [4] and app.brain.asked == [] and not app.learning


def test_update_answer_fits_the_page(app, monkeypatch):
    monkeypatch.setattr(A.system, "check_update", lambda: {"ok": True, "latest": "11.2", "available": True})
    r = A.Api(app).check_update()
    assert (r["ok"], r["available"], r["latest"]) == (True, True, "11.2")      # the names hud.html reads


def test_public_api_is_the_contract(app):
    names = {n for n in dir(A.Api(app)) if not n.startswith("_")}
    assert names == {"ui_ready", "shape", "push_to_talk", "stop", "send_text", "get_settings", "save_settings",
                     "enroll_voice", "forget_voice", "check_update", "update_now", "open_link", "quit"}


def test_real_signatures_match():
    """Everything the loop uses exists in the real modules."""
    import inspect
    from sigi import brain, system, ui as page
    for cls, names in ((Ears, "wait_wake read flush sentence show heard_him strip_name _ref level_of beep close mic_ok is_stop FAR last_alternatives"),
                       (brain.Brain, "ask stop correct pause resume warm"),
                       (page.UI, "state say toast js hearing settings write shape flush create start")):
        for n in names.split():
            assert hasattr(cls, n), (cls, n)
    from sigi.screen import screen, uia_call                                     # noqa: F401
    assert all(hasattr(screen, n) for n in ("picture", "at", "act", "release"))
    inspect.signature(brain.Brain.correct).bind(None, "", now=False, alternatives=())
    inspect.signature(system.start_tray).bind(None, None, None)


# ------------------------------------------------------------------ permission
def test_a_yes_from_the_television_is_not_his(app):
    assert not app.his(said("כן", 420.0), "כן", 1000.0) and app.his(said("כן"), "כן", 1000.0)
    assert app.his(said("ועכשיו", 420.0), "ועכשיו תפתח את הקובץ", 1000.0)


def test_a_yes_from_before_the_question_is_no_answer(app, ui):
    app.brain.gate, app.brain.answers = threading.Event(), ["לכבות את המחשב?"]
    early = said("כן")                                                    # he began to say it before the question was there
    talk(app, "תכבה", (lambda: app.brain.busy, "כן"))
    app.brain.gate.set()
    assert until(lambda: app.asked)
    app.ears.script.append(early)
    time.sleep(0.1)
    assert app.brain.asked == ["תכבה"] and app.brain.added == []
    app.ears.script.append("כן")
    assert until(lambda: app.brain.asked == ["תכבה", "כן"])


def test_another_command_cancels_the_question(app):
    app.brain.consent.ask_for("run_powershell", {"command": "del x", "explain": "ימחק"})
    app.typed("תגביר")
    assert until(lambda: app.brain.consent.pending is None)


def test_the_real_command_is_shown(app, ui):
    app.brain.answers = ["אבדוק משהו. להמשיך?"]
    app.brain.consent.ask_for("run_powershell", {"command": "del \u202e  x" + "y" * 400, "explain": "אבדוק"})
    app.typed("תבדוק")
    assert until(lambda: answers(ui))
    assert "del x" in answers(ui)[0] and "\u202e" not in answers(ui)[0] and "ועוד" in answers(ui)[0] and app.asked


def steps(app, monkeypatch, what, click_next=True):
    """The first answer draws; watch() says what happened to that mark."""
    from sigi.screen import screen
    ask = app.brain.ask

    def draws(text, off=None):
        a, first = ask(text), len(app.brain.asked) == 1
        app.brain.marks, app.brain.click_next, app.brain.guiding = [{"kind": "circle"}] if first else [], click_next, first
        return a
    monkeypatch.setattr(app.brain, "ask", draws)
    monkeypatch.setattr(screen, "watch", lambda marks, alive, sec: time.sleep(0.1) or what)


def test_his_click_brings_the_next_step(app, ui, monkeypatch):
    from sigi.brain import CLICKED
    steps(app, monkeypatch, "click")
    app.brain.answers = ["לחץ כאן.", "זהו."]
    talk(app, "איך מחליפים סיסמה")
    assert until(lambda: answers(ui) == ["לחץ כאן.", "זהו."]) and app.brain.asked == ["איך מחליפים סיסמה", CLICKED]


@pytest.mark.parametrize("what, click_next", [("moved", True), ("click", False), (None, True)])
def test_marks_leave_without_a_next_step(app, monkeypatch, what, click_next):
    steps(app, monkeypatch, what, click_next)
    app.typed("איפה ההגדרות")
    time.sleep(0.9)
    assert len(app.brain.asked) == 1 and bool(app.brain.marks) == (what is None)


# ------------------------------------------------------------------ dictation and buttons (sigi/direct.py)
def test_direct_comes_first_and_dictation_takes_every_word(app, ui, monkeypatch):
    got, mode = [], threading.Event()

    def handle(text):
        got.append(text)
        if text == "סיימתי להקליד":
            mode.clear()
        return "מקליד כל מה שתגיד" if mode.is_set() else None if text == "תלחץ על משהו" else ""
    monkeypatch.setattr(A, "direct", types.SimpleNamespace(
        mode=mode, mine=lambda t: t.startswith("תלחץ"), handle=handle, note=lambda: " [לא נמצא]", stop=mode.clear, warm=lambda: None))
    app.typed("תלחץ על שמור")
    app.typed("תלחץ על משהו")
    assert until(lambda: [q.split("\n")[0] for q in app.brain.asked] == ["תלחץ על משהו [לא נמצא]"] and not app.working)
    mode.set()
    for t in ("די", "רגע", "לא משנה", "סיימתי להקליד"):
        app.typed(t)
    assert until(lambda: got[2:] == ["די", "רגע", "לא משנה", "סיימתי להקליד"]) and app.brain.stops == 0


@pytest.mark.parametrize("text,steer", [
    ("לא, הטאב השני", 1), ("בעצם תפתח אדג'", 1), ("אל תשלח", 1), ("עצור, תפתח משהו אחר", 1), ("התכוונתי לשני", 1), ("קודם תשמור", 1),
    ("תפתח ספוטיפיי", 0), ("ואחרי זה תסגור את החלון", 0), ("לאן נוסעים", 0), ("אלי שלח לי מייל, תפתח", 0), ("ובאדום", 0)])
def test_what_changes_the_plan(text, steer):
    assert bool(A.STEER.match(A.plain(text))) == bool(steer)


@pytest.mark.parametrize("text,wait", [("רגע", 1), ("רגע אחד", 1), ("חכה רגע", 1), ("סיגי, רגע", 1), ("רק שנייה", 1), ("רגע לא זה", 0), ("עצור", 0)])
def test_what_means_wait(text, wait):
    assert bool(A.WAIT.fullmatch(A.plain(text))) == bool(wait)
