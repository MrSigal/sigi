"""Writing down what he says. Two listeners work together: a small Hebrew speech model on this PC, and Google's free one.
They fail on different words, so the reading that both sides support best wins, and the rest are kept as other guesses.

The model is zipformer2-66m-streaming-he by Yakov Kolani, trained on ivrit.ai speech (CC BY 4.0). It is fetched once, in the
background (72 MB), and runs on plain onnxruntime; until it is there, or on a slow PC, Google works alone."""
import functools
import hashlib
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait

import numpy as np

from sigi.core import DATA_DIR, log

RATE = 16000


# What people say to a computer. While two readings sound alike, the one made of these words is preferred.
WORDS = frozenset("""
תפתח פתח תסגור סגור תלחץ לחץ תקליד הקלד תכתוב כתוב תרשום תחפש חפש תשלח שלח תגלול גלול תעבור עבור תחזור תגביר תנמיך תמזער תגדיל תקטין
תעתיק תדביק תמחק תוסיף תסמן תבחר תשנה תשמור שמור תוריד תעלה תעביר תגרור תנגן תעצור עצור תמשיך תפעיל תכבה תריץ תראה תתרגם תסכם תענה
תצלם תבטל ביטול בטל אישור מחק הדבק העתק שלח שליחה הבא הקודם סיום המשך חיפוש הגדרות קליק ימני שמאלי פעמיים
כרום קרום גוגל יוטיוב וואטסאפ דיסקורד סטים ספוטיפיי ג'ימייל טלגרם אקסל וורד פאוורפוינט פוטושופ אינסטגרם פייסבוק טיקטוק נטפליקס מחשבון
טאב הטאב הטאבים טאבים לשונית חלון החלון חלונות המסך מסך כפתור הכפתור קישור הקישור תיקייה התיקייה תיקיית קובץ הקובץ קבצים איקס האיקס
הודעה הודעות תיבת מקלדת עכבר סמן גופן הגופן הטקסט המסומן שורה השורה מסמך דפדפן אתר עמוד למטה למעלה ווליום הווליום עוצמה אנטר רווח
שולחן העבודה מייל המייל במייל קיבוץ צילום הדפסה""".split())
_PARTS = frozenset(w[:i] for w in WORDS for i in range(1, len(w)))


def _banks(n=80, nfft=512, low=20.0, high=RATE / 2 - 400):
    mel = lambda f: 1127.0 * np.log(1 + np.asarray(f) / 700.0)
    pts = np.linspace(mel(low), mel(high), n + 2)[:, None]
    f = mel(np.arange(nfft // 2 + 1) * RATE / nfft)[None]
    lo, mid, hi = pts[:-2], pts[1:-1], pts[2:]
    return np.maximum(0, np.minimum((f - lo) / (mid - lo), (hi - f) / (hi - mid))).T.astype(np.float32)


BANKS = _banks()
WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)).astype(np.float32) ** 0.85


def fbank(x, first, last):
    """Kaldi log-mel frames first..last-1 of float sound x (-1..1); the sound is mirrored before its start, silent after its end."""
    at = np.arange(first, last)[:, None] * 160 - 120 + np.arange(400)[None]
    at = np.where(at < 0, -at - 1, at)
    fr = np.where(at < len(x), x[np.minimum(at, len(x) - 1)], 0).astype(np.float32)
    fr -= fr.mean(axis=1, keepdims=True)
    fr = np.concatenate([fr[:, :1] * 0.03, fr[:, 1:] - 0.97 * fr[:, :-1]], axis=1) * WINDOW
    return np.log(np.maximum((np.abs(np.fft.rfft(fr, 512)) ** 2).astype(np.float32) @ BANKS, 1.1920929e-07))


def _log_softmax(x):
    x = x - x.max(axis=-1, keepdims=True)
    return x - np.log(np.exp(x).sum(axis=-1, keepdims=True))


class Hebrew:
    """The model. begin() starts a sentence."""
    BEAM = 4
    HOT = 0.8                   # per letter of a word from WORDS

    def __init__(self, folder, threads=4):
        import onnxruntime as ort

        def load(name, n):
            o = ort.SessionOptions()
            o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = n, 1, 3
            o.add_session_config_entry("session.intra_op.allow_spinning", "0")       # no busy cores between sentences
            return ort.InferenceSession(str(folder / name), o, providers=["CPUExecutionProvider"])
        self.enc, self.dec, self.join = load("encoder.int8.onnx", threads), load("decoder.int8.onnx", 1), load("joiner.int8.onnx", 1)
        info = self.enc.get_modelmeta().custom_metadata_map
        self.T, self.hop = int(info["T"]), int(info["decode_chunk_len"])
        self.xname, *states = self.enc.get_inputs()
        kinds = {"tensor(float)": np.float32, "tensor(int64)": np.int64}
        self.start = {s.name: np.zeros([d if isinstance(d, int) else 1 for d in s.shape], kinds[s.type]) for s in states}
        self.names = [s.name for s in states]
        self.jin = [i.name for i in self.join.get_inputs()]
        self.din = self.dec.get_inputs()[0].name
        self.words = {}
        for line in (folder / "tokens.txt").read_text(encoding="utf-8").splitlines():
            t, _, i = line.rstrip().rpartition(" ")
            self.words[int(i)] = t
        self._ctx, self.hot = {}, functools.lru_cache(20000)(self._hot)

    def encode(self, feats, state):
        out = self.enc.run(None, {self.xname.name: feats[None], **state})
        return out[0][0], dict(zip(self.names, out[1:]))

    def context(self, last2):
        c = self._ctx.get(last2)
        if c is None:
            if len(self._ctx) > 20000:
                self._ctx.clear()
            c = self._ctx[last2] = self.dec.run(None, {self.din: np.array([last2], np.int64)})[0].reshape(-1)
        return c

    def _hot(self, word, piece):
        """(the word being written after this piece, how much the search likes that more than before)."""
        now, plus = word, 0.0
        for ch in piece.replace("\u2581", " "):
            if ch.isalpha() or ch in "'\"" and now:
                new = now + ch
            else:                                           # the word is over: only a whole one keeps its bonus
                if now not in WORDS:
                    plus -= self._like(now)
                new = ""
                now = ""
            if new:
                plus += self._like(new) - self._like(now)
                now = new
        return now, plus

    def _like(self, word):
        return self.HOT * len(word) if word in _PARTS or word in WORDS else 0.0

    def search(self, enc, hyps):
        """Beam search over encoder frames. hyps: {tokens: (log probability, the tokens' own part of it, bonus, word being written)}."""
        for f in enc:
            keys = list(hyps)
            ctx = np.stack([self.context(k[-2:]) for k in keys])
            lp = _log_softmax(self.join.run(None, {self.jin[0]: np.repeat(f[None], len(keys), 0), self.jin[1]: ctx})[0])
            near, new = min(3 * self.BEAM, lp.shape[1]), {}
            for h, k in enumerate(keys):
                p, own, bonus, word = hyps[k]
                for t in np.argpartition(lp[h], -near)[-near:]:
                    t, q = int(t), float(lp[h, t])
                    piece = self.words.get(t, "")
                    if t == 0 or piece == "<unk>":
                        key, got = k, (p + q, own, bonus, word)
                    else:
                        w, plus = self.hot(word, piece)
                        key, got = k + (t,), (p + q, own + q, bonus + plus, w)
                    if key in new:
                        o = new[key]
                        got = (float(np.logaddexp(o[0], got[0])), max(o[1], got[1]), got[2], got[3])
                    new[key] = got
            hyps = dict(sorted(new.items(), key=lambda x: -x[1][0] - x[1][2])[:self.BEAM])
        return hyps

    def begin(self):
        return Sentence(self)

    def write(self, pcm):
        return [t for t, _ in self.begin().finish(pcm)]


class Sentence:
    """One sentence being said. hear() whatever was recorded so far (always from its start); finish() doesn't end it."""

    def __init__(self, model):
        self.m, self.n = model, 0
        self.start = np.zeros(0, np.int16)                  # the sound that was already worked on
        self.state, self.hyps = dict(model.start), {(-1, 0): (0.0, 0.0, 0.0, "")}

    def hear(self, pcm):
        """Take in what is new. Each piece of the sound is worked on once."""
        m = self.m
        x = None
        while (self.n * m.hop + m.T - 1) * 160 + 280 <= len(pcm):
            x = np.asarray(pcm, np.float32) / 32768 if x is None else x
            out, self.state = m.encode(fbank(x, self.n * m.hop, self.n * m.hop + m.T), self.state)
            self.hyps = m.search(out, self.hyps)
            self.n += 1
        if x is not None:
            self.start = np.array(pcm[:(self.n - 1) * m.hop * 160 + (m.T - 1) * 160 + 280], np.int16)

    @property
    def used(self):
        return len(self.start)

    def finish(self, pcm):
        """[(text, how sure 0..1)], best first."""
        self.hear(pcm)
        m, n, state, hyps = self.m, self.n, self.state, self.hyps
        x = np.asarray(pcm, np.float32) / 32768
        while n * m.hop * 160 < len(x) + 3200:              # (a little silence after the last word lets it come out)
            out, state = m.encode(fbank(x, n * m.hop, n * m.hop + m.T), state)
            hyps, n = m.search(out, hyps), n + 1
        return self._texts(hyps)

    def text(self):
        t = self._texts(self.hyps)
        return t[0][0] if t else ""

    def _rank(self, item):
        p, _, bonus, word = item[1]
        return -p - bonus + (0 if word in WORDS else self.m._like(word))

    def _texts(self, hyps):
        got = []
        for k, (_, own, _, _) in sorted(hyps.items(), key=self._rank):
            t = " ".join("".join(self.m.words.get(i, "") for i in k[2:]).replace("\u2581", " ").split())
            if t and t not in [g[0] for g in got]:
                got.append((t, float(np.exp(own / max(1, len(k) - 2)))))
        return got[:4]


# ---------------------------------------------------------------- getting the model
SOURCE = "https://huggingface.co/ivrit-ai/zipformer2-66m-streaming-he/resolve/ee769a2a13b887f91572eec349458bfb0fe79e7a/sherpa-onnx/"
FILES = {                       # size, sha256
    "tokens.txt": (17086, "e4ebb5e72a6aeef47437a55fa2308ebbedb7c51c557de7a89bf965c23ea9af4a"),
    "decoder.int8.onnx": (1049105, "feb03e7c8aa761593a9284a6fa1e91259be3702de75f630062256c1a59c5a906"),
    "joiner.int8.onnx": (771805, "1d2c6d8e6dabc5eb52de52e95718e9bdfbffbfe7ead3808fb5ffd74e83bd9cae"),
    "encoder.int8.onnx": (70478964, "6c6febcb74a09435315a1d872a6539f6e7fc2c333533f14c74edc0e85c49ffcd"),
}
FOLDER = DATA_DIR / "models" / "hebrew-66m"


def _good(path, size, sha):
    try:
        if path.stat().st_size != size:
            return False
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while part := f.read(1 << 20):
                h.update(part)
        return h.hexdigest() == sha
    except OSError:
        return False


def fetch(folder=FOLDER, source=SOURCE, stop=None):
    """Download what is missing; goes on where it was cut off. Raises when it didn't work out."""
    import httpx
    folder.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=30, follow_redirects=True) as web:
        for name, (size, sha) in FILES.items():
            path, part = folder / name, folder / (name + ".part")
            if _good(path, size, sha):
                continue
            have = part.stat().st_size if part.exists() else 0
            if have >= size:
                part.unlink()
                have = 0
            with web.stream("GET", source + name, headers={"Range": f"bytes={have}-"} if have else {}) as r:
                r.raise_for_status()
                with open(part, "ab" if r.status_code == 206 else "wb") as f:
                    for block in r.iter_bytes(1 << 18):
                        if stop is not None and stop.is_set():
                            return False
                        f.write(block)
                        if f.tell() > size:
                            break
            if not _good(part, size, sha):
                if part.stat().st_size >= size:
                    part.unlink()                           # not our file: start over next time
                raise OSError(f"{name}: download incomplete")
            part.replace(path)
    return True


# ---------------------------------------------------------------- the two together
def _bare(text):
    return " ".join(re.sub(r"[^\w\s'\"]", " ", text).split())


def _alike(a, b):
    """0..1: how much of two readings is the same, letter by letter."""
    a, b = _bare(a), _bare(b)
    if a == b:
        return 1.0
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return 1 - row[-1] / max(len(a), len(b))


def _computer_words(text):
    return sum(w in WORDS or len(w) > 3 and w[1:] in WORDS for w in _bare(text).split())


def choose(google, local):
    """All readings of both listeners (each list best first) -> the same readings, the most believable first."""
    marks = {}
    for texts, weight in ((google, 1.0), (local, 1.1)):
        for n, t in enumerate(texts):
            if t:
                marks[t] = marks.get(t, 0) + weight * (0.25 / n if n else 1)
    everything = list(marks.items())
    best = {t: sum(w * _alike(t, u) for u, w in everything) + 0.1 * _computer_words(t) + 0.02 * m for t, m in everything}
    for t in google:                                        # the model can't spell English; when Google does, it heard it
        if t in best and re.search(r"[A-Za-z]{3}", t):
            best[t] += 0.7
    return sorted(best, key=best.get, reverse=True)


# one sound, two spellings: the one that makes sense in an order
_FIXES = [(re.compile(rx), to) for rx, to in (
    (r"(?<![א-ת])סי ?גאי(?![א-ת])", "סיגי"),                # how the model writes his name
    (r"((?:תתחילי?|להתחיל|סיימתי|גמרתי|תפסיקי?|תמשיכי?) )ל[הא]קלי[א-ת](?![א-ת])", r"\1להקליד"),
    (r"^((?:ו|עכשיו |אז |ואז )?תקלי)ט(?=[ ,]|$)(?!,? (?:לי |את |ה)*(?:מסך|וידאו|סרטון|אותי|קול|שיר))", r"\1ד"),
    (r"(?<!\S)([בלוש]?)(?:ה?ו?ו?[או]?וצאפ|ו?ואצאפ|ו?ווטסאפ|ואטסאפ)(?![א-ת])", r"\1וואטסאפ"),
    (r"((?:פתח|סגור|אל|ל)(?: לי)?(?: את)? )קרום(?![א-ת])", r"\1כרום"),
    (r"^((?:ו|עכשיו |אז |ואז )?(?:תקליד|תכתוב|תרשום|תחפש)),(?= )", r"\1"))]


def tidy(text):
    """The reading as an order: without the model's full stop and the comma after "תקליד"."""
    text = re.sub(r"[\u200e\u200f\u202a-\u202e]", "", text or "")       # (Google marks the direction of English)
    text = re.sub(r"[\s.,]+$", "", " ".join(text.split()))
    for rx, to in _FIXES:
        text = rx.sub(to, text)
    return text


def readable(text):
    """Is this something he could have said: Hebrew, English names, numbers. Not another alphabet, a lone letter, a hum,
    or a whole English sentence (a film)."""
    if re.search(r"[\u0400-\u04ff\u0600-\u06ff]", text) or re.fullmatch(r"(?:א[המ]+[ ,.]*)+", text):
        return False
    if len(text.split()) > 3 and not re.search(r"[\u05d0-\u05ea]", text):
        return False
    return len(re.findall(r"[\u05d0-\u05eaA-Za-z]", text)) >= 2 or bool(re.search(r"\d", text))


class Writer:
    """transcribe() and draft() may be called from any threads at once. google(pcm bytes) -> [{transcript, confidence?}],
    raises when offline."""
    PATIENCE = 0.6              # how long the model's words wait for Google's
    SLOW = 0.7                  # seconds for 4 seconds of speech: a PC slower than this leaves it to Google
    UNSURE = 0.45               # the model alone, less sure than this: nothing reliable was heard

    def __init__(self, google, start=True):
        self.google, self.model = google, None
        self.lock, self.recent, self.stop = threading.Lock(), deque(maxlen=3), threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="google")
        if start:
            threading.Thread(target=self._prepare, name="speech model", daemon=True).start()

    def close(self):
        self.stop.set()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _prepare(self):
        delay = 15
        while not self.stop.is_set():
            try:
                if fetch(stop=self.stop):
                    self.load(FOLDER)
                return
            except Exception as e:
                log.warning(f"speech model: {type(e).__name__}, again in {delay} s")
            self.stop.wait(delay)
            delay = min(1800, delay * 2)

    def load(self, folder):
        model = Hebrew(folder)
        sound, took = np.random.default_rng(1).normal(0, 500, 4 * RATE).astype(np.int16), 9.0
        for _ in range(3):
            t0 = time.perf_counter()
            model.write(sound)
            took = min(took, time.perf_counter() - t0)
        log.info(f"speech model ready, {took:.2f} s for 4 s{', too slow' if took > self.SLOW else ''}")
        if took <= self.SLOW:
            self.model = model

    def heard(self, pcm):
        """The model's readings [(text, sure)]. A sentence that grew since the last call is continued, not done again."""
        x = np.frombuffer(pcm, np.int16) if isinstance(pcm, (bytes, bytearray)) else np.asarray(pcm, np.int16)
        with self.lock:
            for s in self.recent:
                if s.used <= len(x) and np.array_equal(s.start, x[:s.used]):
                    break
            else:
                s = self.model.begin()
                self.recent.append(s)
            return s.finish(x)

    def draft(self, pcm):
        """The words so far, only for his eyes. Raises when offline without the model."""
        if self.model:
            got = self.heard(pcm)
            return tidy(got[0][0]) if got else ""
        alts = self.google(pcm)
        return tidy(alts[0]["transcript"]) if alts else ""

    def transcribe(self, pcm):
        """(text, up to 3 other guesses), best first. (None, ()) = nothing reliable was heard: ask him to say it again.
        Raises only when nobody could listen (no internet and no model)."""
        web = self.pool.submit(self.google, bytes(pcm) if not isinstance(pcm, np.ndarray) else pcm.tobytes())
        local, t0 = [], time.monotonic()
        if self.model:
            try:
                local = self.heard(pcm)
            except Exception as e:
                log.warning(f"speech model: {type(e).__name__}")
            if local:
                wait([web], max(0.0, self.PATIENCE - time.monotonic() + t0))
        try:
            google = [a["transcript"].strip() for a in (web.result() if web.done() or not local else [])][:4]
            silent = web.done() and not google
        except Exception:
            if not local:
                raise
            google, silent = [], False
        if not google and local and local[0][1] < (self.UNSURE + 0.15 if silent else self.UNSURE):
            local = []
        texts = {}
        for t in map(tidy, choose(google, [t for t, _ in local])):
            if readable(t):
                texts.setdefault(_bare(t), t)
        texts = list(texts.values())
        return (texts[0], tuple(texts[1:4])) if texts else (None, ())
