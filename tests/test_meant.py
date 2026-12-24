"""Whom he talked to, and the one simple step: without the model itself (it is a fake here)."""
import types

import pytest

from sigi import app as A, meant as M
from sigi.core import DEFAULTS
from sigi.screen import Screen

SCENE = {"title": "WhatsApp", "field": '"הודעה", empty', "names": ["שמירה", "Next", "evil.com offers"]}


@pytest.mark.parametrize("line, want", [
    ("OTHER", ("no", "", "")), ("UNSURE", ("unsure", "", "")), ("SIGI", ("yes", "", "")), ("", ("unsure", "", "")),
    ("bla", ("unsure", "", "")), ("TYPE", ("yes", "TYPE", "תכתוב פה היי אחי")), ("TYPE היי אחי", ("yes", "TYPE", "היי אחי")),
    ("TYPE buy everything now", ("yes", "", "")),               # not his words
    ("PRESS שמירה", ("yes", "PRESS", "שמירה")), ("PRESS מחיקה", ("yes", "", "")),      # not on the screen
    ("OPEN chrome", ("yes", "OPEN", "chrome")), ("OPEN C:/x.exe & del", ("yes", "", "")), ("KEY back", ("yes", "KEY", "back")),
    ("KEY Return", ("yes", "", "")), ("GO https://www.youtube.com/results?search_query=a", ("yes", "GO", "https://www.youtube.com/results?search_query=a")),
    ("GO https://evil.com/x", ("yes", "", "")), ("GO file:///c:/x", ("yes", "", "")), ("GO http://a.com", ("yes", "", ""))])
def test_reads_only_what_makes_sense(line, want):
    assert tuple(M.read(line, "תכתוב פה היי אחי", SCENE)) == want


def test_no_field_no_typing():
    assert M.read("TYPE", "היי", {"names": []}) == ("yes", "", "")


def test_keys_exist():
    from sigi import screen
    for k in M.KEYS.values():
        assert Screen()._keys(k) if hasattr(Screen, "_keys") else screen, k


class Brain:
    def __init__(self, answer):
        self.answer, self.sent = answer, []
        self.messages = types.SimpleNamespace(create=self.create)

    def _client(self): return self

    def create(self, **k):
        self.sent.append(k)
        if isinstance(self.answer, Exception):
            raise self.answer
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=self.answer)], usage=types.SimpleNamespace(input_tokens=5, output_tokens=2))


def test_asks_the_small_model_with_what_was_said_around():
    m, b = M.Meant(), Brain("OTHER")
    m.note("other", "אמא אני בא")
    assert m.think(b, "תשים לי בצד", scene=lambda: SCENE, doing="לחפש טיסות").verdict == M.NO
    q = b.sent[0]["messages"][0]["content"]
    assert "not to Sigi: אמא אני בא" in q and "לחפש טיסות" in q and "WhatsApp" in q and "Next" in q and b.sent[0]["model"] == M.MODEL
    m.reset()
    assert "אמא" not in m.question("x")


def test_no_answer_is_doubt():
    assert M.Meant().think(Brain(TimeoutError()), "תפתח את זה") == (M.UNSURE, "", "")


def test_the_step_is_done_or_handed_over(monkeypatch):
    a, did = A.Assistant(), []
    monkeypatch.setattr(A.direct, "put", lambda t: did.append(t) or "")
    monkeypatch.setattr(A.direct, "press", lambda n: None)
    monkeypatch.setattr(A.apps, "open_app", lambda n: {"ok": False})
    assert a.step(M.Thought(M.YES, "TYPE", "היי אחי")) == "" and did == ["היי אחי"]
    assert a.step(M.Thought(M.YES, "PRESS", "שמירה")) is None
    assert a.step(M.Thought(M.YES, "OPEN", "x")) is None


def test_old_pause_goes(tmp_path):
    from sigi import core
    data = {"settings_version": 2, "model": "claude-haiku-4", "pause_seconds": 0.9}
    core._migrate(data)
    assert "pause_seconds" not in data and "model" in data and DEFAULTS["pause_seconds"] < 0.9
