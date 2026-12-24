"""Writing down: the download, the search over a tiny stand-in model, and the choice between the two listeners."""
import hashlib
import http.server
import importlib.util
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from sigi import stt as S

REAL_FETCH = importlib.util.spec_from_file_location("stt_fresh", S.__file__)


def said(*texts):
    return lambda pcm: [{"transcript": t} for t in texts]


class Listener:
    """In place of the model: always the same readings."""
    def __init__(self, *readings, wait=0.0):
        self.readings, self.wait = readings, wait

    def begin(self):
        s = type("Said", (), {})()
        s.used, s.start = 0, np.zeros(0, np.int16)
        s.finish = lambda x: (time.sleep(self.wait), list(self.readings))[1]
        return s


def writer(google, *readings, **k):
    w = S.Writer(google, start=False)
    w.model = Listener(*readings, **k) if readings or k else None
    return w


PCM = bytes(32000)


# ---------------------------------------------------------------- the choice
def test_the_reading_that_makes_sense_wins_and_the_rest_are_kept():
    w = writer(said("תלחץ על שמו", "תלחץ על שמור"), ("תלחץ על שמור.", 0.8))
    text, others = w.transcribe(PCM)
    assert text == "תלחץ על שמור" and "תלחץ על שמו" in others and len(others) <= 3


def test_english_is_taken_from_google():
    assert writer(said("תקליד hello world"), ("תקליד הלאו וורד", 0.7), ("תקליד הלא וורד", 0.6)).transcribe(PCM)[0] == "תקליד hello world"


def test_guesses_differ_by_more_than_commas():
    assert writer(said("כן תמשיך"), ("כן, תמשיך.", 0.9), ("כן, תמשיך?", 0.8)).transcribe(PCM)[1] == ()


def test_each_listener_works_alone():
    def offline(pcm):
        raise OSError
    assert writer(said("מה השעה")).transcribe(PCM) == ("מה השעה", ())
    assert writer(offline, ("מה השעה?", 0.9)).transcribe(PCM)[0] == "מה השעה?"
    assert writer(offline, ("מה השעה?", 0.9)).draft(PCM) == "מה השעה?"
    with pytest.raises(OSError):
        writer(offline).transcribe(PCM)
    with pytest.raises(OSError):
        writer(offline).draft(PCM)


def test_a_slow_google_is_not_waited_for(monkeypatch):
    monkeypatch.setattr(S.Writer, "PATIENCE", 0.1)
    gate = threading.Event()
    w = writer(lambda pcm: gate.wait(5) and [], ("תפתח כרום", 0.9))
    t0 = time.monotonic()
    assert w.transcribe(PCM)[0] == "תפתח כרום" and time.monotonic() - t0 < 1
    gate.set()


def test_nothing_reliable_is_none():
    assert writer(said()).transcribe(PCM) == (None, ())
    assert writer(said(), ("בה", 0.3)).transcribe(PCM) == (None, ())
    assert writer(said("Привет как дела")).transcribe(PCM) == (None, ())
    assert writer(said("\u200fthe weather tomorrow will be sunny")).transcribe(PCM) == (None, ())
    assert writer(said(), ("אממ...", 0.9)).transcribe(PCM) == (None, ())
    assert writer(said("\u200fgoogle maps")).transcribe(PCM)[0] == "google maps"
    assert writer(said("ש")).transcribe(PCM) == (None, ())


@pytest.mark.parametrize("text", ["YouTube", "2026", "פתח Visual Studio Code", "כן"])
def test_names_and_numbers_are_words_too(text):
    assert writer(said(text)).transcribe(PCM)[0] == text


@pytest.mark.parametrize("heard,meant", [("תקליט שלום.", "תקליד שלום"), ("ותקליט שלום", "ותקליד שלום"), ("תקליט את המסך", "תקליט את המסך"),
                                         ("תפתח תקליט", "תפתח תקליט"), ("תקליט", "תקליד"),
                                         ("תפתח את הוצאפ", "תפתח את וואטסאפ"), ("תפתח את ווטסאפ", "תפתח את וואטסאפ"), ("ההוצאה שלי", "ההוצאה שלי"),
                                         ("תפתח קרום", "תפתח כרום"), ("תקליד, שלום, מה נשמע?", "תקליד שלום, מה נשמע?")])
def test_sounds_the_same(heard, meant):
    assert S.tidy(heard) == meant


def test_many_sentences_at_once():
    w = writer(lambda pcm: [{"transcript": f"משפט {len(pcm)}"}])
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda n: w.transcribe(bytes(n))[0], range(1000, 1080, 2)))
    assert got == [f"משפט {n}" for n in range(1000, 1080, 2)]


# ---------------------------------------------------------------- the model's own work
class Tiny(S.Hebrew):
    """Hears token 1+k while the sound's level is k: enough to follow the frames, the search and the going on."""
    T, hop, HOT = 141, 128, 0.0

    def __init__(self, words):
        self.words, self.start, self.calls, self.hot = words, {}, 0, self._hot

    def encode(self, feats, state):
        self.calls += 1
        return feats[:self.hop:32, 40:41], state

    def search(self, enc, hyps):
        (k, v), = hyps.items()
        return {k + tuple(3 if e > 0 else 0 for e in enc[:, 0]): v}


def test_a_growing_sentence_is_not_done_twice():
    x = np.random.default_rng(1).normal(0, 3000, 16000 * 6).astype(np.int16)
    m = Tiny({3: "\u2581הי", 0: ""})
    whole, calls = m.begin().finish(x), m.calls
    s = m.begin()
    for n in range(8000, len(x), 9000):
        s.hear(x[:n])
        assert s.used <= n
    m.calls = 0
    assert s.finish(x) == whole and s.finish(x) == whole and m.calls <= 4 < calls
    w = S.Writer(said(), start=False)
    w.model = m
    w.heard(x[:40000])
    m.calls = 0
    w.heard(x[:60000])
    assert m.calls <= 3 and len(w.recent) == 1
    w.heard(x[5000:60000])
    assert len(w.recent) == 2                           # another sentence starts from its own beginning


def test_bonus_only_for_whole_words():
    m = Tiny({})
    m.HOT = 1.0

    def total(*pieces):
        word, all_ = "", 0.0
        for p in pieces:
            word, plus = m._hot(word, p)
            all_ += plus
        return all_
    assert total("\u2581תק", "ליד", "\u2581ש") == 5 + m._like("ש")
    assert total("\u2581תק", "ליט", "\u2581") == 0
    assert total("\u2581תקלי", "\u2581") == 0


# ---------------------------------------------------------------- the download
def test_download_goes_on_and_is_checked(tmp_path, monkeypatch):
    fresh = importlib.util.module_from_spec(REAL_FETCH)
    REAL_FETCH.loader.exec_module(fresh)
    data, asked = np.random.default_rng(1).bytes(700_000), []

    class Web(http.server.BaseHTTPRequestHandler):
        body = data

        def do_GET(self):
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            asked.append(start)
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(self.body) - start))
            self.end_headers()
            self.wfile.write(self.body[start:])

        def log_message(self, *a):
            pass
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(fresh, "FILES", {"a.bin": (len(data), hashlib.sha256(data).hexdigest())})
    src = f"http://127.0.0.1:{web.server_port}/"
    (tmp_path / "a.bin.part").write_bytes(data[:300_000])
    assert fresh.fetch(tmp_path, src) and asked == [300_000] and (tmp_path / "a.bin").read_bytes() == data
    assert fresh.fetch(tmp_path, src) and asked == [300_000]                  # nothing to do
    (tmp_path / "a.bin").write_bytes(data[:-1] + b"x")
    Web.body = data[:-1] + b"x"
    with pytest.raises(OSError):
        fresh.fetch(tmp_path, src)
    assert not list(tmp_path.glob("*.part"))                                   # a wrong file is thrown away
    web.shutdown()


def test_his_name_and_the_dictation_orders_are_put_right():
    assert stt.tidy("היי סיגאי, תפתח מחשבון.") == "היי סיגי, תפתח מחשבון"
    assert stt.tidy("תתחיל להקלים") == "תתחיל להקליד" and stt.tidy("סיימתי לאקלים") == "סיימתי להקליד"
    assert stt.tidy("סיגאית יפה") == "סיגאית יפה"
