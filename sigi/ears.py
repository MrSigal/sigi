"""Hearing: the wake name (on this PC), and then one sentence after the other without a gap (see sentence()).

Sound leaves the PC only after a call, or as the ~3 seconds around an unsure "היי סיגי" that needs a second opinion."""
import contextlib
import ctypes
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from sigi import apps, direct
from sigi.core import CFG, HERE, OS, log
from sigi.stt import Writer, tidy
from sigi.ui import ui
from sigi.voiceid import voice_id

RATE = 16000
CALL = "היי סיגי"
CHUNK = 1280                    # 80 ms, what the wake model expects
STEP = CHUNK / RATE
HUSH = bytes(int(0.5 * RATE) * 2)       # Google drops the last syllable of a recording that ends right after it


def rms(x):
    return float(np.sqrt(np.mean(np.asarray(x, dtype=np.float32) ** 2))) if len(x) else 0.0


def default_mic():
    """Name of the microphone Windows prefers right now (None = unknown). Cheap, and doesn't touch the open stream."""
    if OS != "Windows":
        return None
    try:
        class Caps(ctypes.Structure):
            _pack_ = 1
            _fields_ = [("mid", ctypes.c_uint16), ("pid", ctypes.c_uint16), ("ver", ctypes.c_uint32),
                        ("name", ctypes.c_wchar * 32), ("formats", ctypes.c_uint32),
                        ("channels", ctypes.c_uint16), ("reserved", ctypes.c_uint16)]
        mm = ctypes.WinDLL("winmm")
        mm.waveInMessage.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        mm.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint]
        dev, flags, caps = ctypes.c_uint32(0), ctypes.c_uint32(0), Caps()
        # WAVE_MAPPER, DRVM_MAPPER_PREFERRED_GET
        if mm.waveInMessage(0xFFFFFFFF, 0x2015, ctypes.addressof(dev), ctypes.addressof(flags)):
            return None
        if mm.waveInGetDevCapsW(dev.value, ctypes.byref(caps), ctypes.sizeof(caps)):
            return None
        return caps.name
    except Exception:
        return None


def keep_line_open():
    """SpeechRecognition opens a new unencrypted connection for every piece of speech. This one is encrypted and stays open,
    so the words come back sooner. If it doesn't work, the library does it its own way."""
    try:
        import httpx
        from speech_recognition.recognizers import google
        line = httpx.Client(timeout=httpx.Timeout(8, connect=4), limits=httpx.Limits(keepalive_expiry=60))
    except Exception as e:
        log.warning(f"speech connection: {type(e).__name__}")
        return
    theirs = google.obtain_transcription
    if theirs.__module__ == __name__:                # the ears were opened again
        return

    def send(request, timeout):
        try:
            r = line.post(request.full_url.replace("http:", "https:", 1), content=request.data, headers=dict(request.header_items()))
            if r.status_code == 200:
                return r.content.decode("utf-8")
            log.warning(f"speech connection: {r.status_code}")
        except httpx.TimeoutException:
            raise
        except httpx.HTTPError as e:
            log.info(f"speech connection: {type(e).__name__}")
        return theirs(request, timeout)
    google.obtain_transcription = send


class Mic:
    """80 ms chunks from the default microphone. Unplugged or replaced: it reopens by itself in the background, and
    meanwhile read() returns silence in real time, so nobody crashes, hangs or spins."""
    STALL = 1.0                 # no sound data for this long = the device is gone
    CHECK = 3.0                 # how often to look for a new default microphone

    def __init__(self):
        import sounddevice
        self.sd = sounddevice
        self.lock = threading.Lock()                 # PortAudio may not be restarted while something plays through it
        self.buf = deque(maxlen=int(10 / STEP))      # if nobody reads, the oldest sound is dropped
        self.cond = threading.Condition()
        self.stream, self.alive, self.closed = None, False, False
        self.name, self.got, self.changed = None, False, 0
        self.wanted, self.trouble = threading.Event(), ""
        self._open(first=True)
        threading.Thread(target=self._keep, name="mic", daemon=True).start()

    def _data(self, indata, frames, _time, _status):
        with self.cond:
            self.buf.append(indata[:, 0].copy())
            self.got = True
            self.cond.notify()

    def _open(self, first=False):
        with self.lock:
            old, self.stream = self.stream, None
            for end in ("abort", "close"):
                try:
                    if old:
                        getattr(old, end)()
                except Exception:
                    pass
            if self.closed:
                return False
            try:
                if not first:                        # PortAudio only sees new devices after a restart
                    self.sd._terminate()
                    self.sd._initialize()
                self.got, self.name = False, default_mic()
                st = self.sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=self._data)
                st.start()
                self.stream, self.alive, self.trouble = st, True, ""
                self.changed += 1
                log.info(f"microphone open: {self.name or 'default'}")
            except Exception as e:
                self.alive = False
                if str(e) != self.trouble:           # without a microphone this repeats every few seconds, for weeks
                    log.warning(f"microphone unavailable: {e}")
                self.trouble = str(e)
        return self.alive

    def _keep(self):
        delay = 0.5
        while not self.closed:
            self.wanted.wait(self.CHECK)
            self.wanted.clear()
            if self.closed:
                break
            if self.alive:
                now = default_mic()
                if not now or now == self.name:
                    continue
                log.info("the default microphone changed")
            delay = 0.5 if self.got else min(8.0, delay * 2)     # keeps failing: try less and less often
            self._open()
            if not self.alive or not self.got:
                time.sleep(delay)
            if not self.alive:
                self.wanted.set()
        self._open()                                 # closed: this only lets go of the device

    def read(self):
        with self.cond:
            if not self.buf:
                self.cond.wait_for(lambda: self.buf, self.STALL if self.alive else STEP)
            if self.buf:
                return self.buf.popleft()
            if self.alive:
                log.warning("microphone stopped sending sound")
                self.alive = False
                self.wanted.set()
        return np.zeros(CHUNK, dtype=np.int16)

    def unread(self, chunks):
        """Put chunks back, to be read again first."""
        with self.cond:
            self.buf.extendleft(reversed(chunks))

    def clear(self):
        with self.cond:
            self.buf.clear()

    def close(self):
        """The mic thread lets go of the device: a stuck driver must not hold the caller."""
        self.closed = True
        self.wanted.set()


class Sentence:
    """One thing he said: its sound at once; .job (a Future) gives (text or None, other guesses) a moment later."""

    def __init__(self, no, at, pcm, level, called, job):
        self.no, self.at, self.pcm, self.level = no, at, pcm, level     # at = when he started to say it
        self.called, self.job = called, job                             # called = it came right after "היי סיגי"


class Ears:
    FAR = 0.35                  # quieter than this part of his own voice = someone else, a phone or a TV
    SURE = 0.9                  # at this score the name was clear enough to skip the second check
    MAYBE = 0.25                # from this part of the threshold on, the speech model on this PC looks for the name in the words
    CHECK_WAIT = 4.0            # an unsure call that Google can't confirm by then is dropped

    # how Google writes the name
    NAME_RE = re.compile(r"(?:^|[\s,.!?])(?:(?:היי|הי|הַי|אי|hey|hi)[\s,]*)?(סי ?גיי?|ציגי|זיגי|sigi|siggy|siggi|ziggy)(?=$|[\s,.!?])", re.I)
    CALL_RE = re.compile(r"(?<!\S)(?:היי|הי|איי|אי)[\s,]+(?:סי ?גיי?|ציגי|זיגי)(?=$|[\s,.!?])")
    _STOP = r"(?:עצור|תעצור|עצרי|תעצרי|די|מספיק|סטופ|stop|תפסיק|תפסיקי|הפסק|חכה|תחכה|בטל|תבטל|עזוב|תעזוב|לא משנה|לא צריך)"
    STOP_NOW = re.compile(rf"(?:(?:לא|רגע|אוקיי|טוב) )*{_STOP}(?: {_STOP}| עכשיו| הכול| הכל| רגע)*", re.I)

    # the sentence can't end here: keep listening
    UNFINISHED = re.compile(r"(?:^|\s)(ו|ב|ל|ה|ש|מ|כ|אז|ואז|גם|וגם|את|ואת|של|עם|על|אל|או|כי|אם|אבל|בגלל|בשביל|כמו|לא|בלי|בתוך|"
                            r"לתוך|מתוך|בין|ליד|אחרי|לפני|עד|תפתח|פתח|תסגור|תחפש|חפש|תכתוב|כתוב|תשלח|תגיד|תלחץ|תעבור|תראה|"
                            r"תמצא|תוסיף|תשנה|אני|אני רוצה|לי|איפה|איך|אממ?|אהה?)$")
    # a whole short command or answer: no need to wait for more
    COMPLETE = re.compile(
        r"(?:כן|לא|בטח|ברור|אישור|מאשר|אוקיי|אוקי|יאללה|קדימה|זהו|תודה|די|מספיק|עצור|תעצור|תפסיק|בטל|תבטל|לא תודה|כן תודה|"
        r"(?:תגביר|הגבר|תנמיך|הנמך|תחליש|תשתיק|השתק)(?: (?:את )?ה?(?:ווליום|עוצמה|קול|מוזיקה|שיר|סאונד))?(?: קצת| עוד| עוד קצת)?|"
        r"(?:תעצור|עצור|תמשיך|המשך|תנגן|נגן|תשהה) (?:את )?ה?(?:מוזיקה|שיר|סרטון|וידאו)|"
        r"(?:שיר|סרטון) (?:הבא|קודם)|(?:תעביר|תחליף) (?:את ה)?שיר|"
        r"(?:תגלול|גלול) (?:קצת )?(?:למטה|למעלה)(?: קצת)?|(?:תמזער|תגדיל|תסגור|סגור) (?:את )?(?:זה|הכול|הכל|ה?חלון|ה?טאב|ה?לשונית)|"
        r"(?:תפתח|פתח|תסגור|סגור|תפעיל|הפעל) (?:לי )?(?:את )?ה?(?:כרום|דפדפן|גוגל|יוטיוב|ספוטיפיי|וואטסאפ|ווטסאפ|ג'ימייל|"
        r"ג׳ימייל|מחשבון|פנקס רשימות|וורד|אקסל|פאוורפוינט|דיסקורד|טלגרם|סטים|הגדרות|סייר קבצים|פייסבוק|אינסטגרם|נטפליקס|טיקטוק|צייר))")

    def __init__(self):
        import speech_recognition as sr
        self.sr = sr
        self.rec = sr.Recognizer()
        self.rec.operation_timeout = 8
        keep_line_open()
        self.on_words = lambda job: None             # a sentence is written down (a Future); maybe he goes on with it
        self.on_speech = lambda: None                # he is talking to Sigi: time to open connections. Must return at once
        self.halt = threading.Event()                # ends a sentence in the middle: stopped by hand
        self.ww = self.vad = None
        self._load_models()
        self.noise = None                            # the room's loudness when nobody talks
        self._history = deque(maxlen=63)             # loudness of the last 5 seconds
        self._idle = deque(maxlen=88)                # loudness of the room in the 7 seconds before a call
        self.last_rms, self._n = 0.0, 0
        self.ref_level, self._ref_at = 0.0, 0.0      # how loud he himself sounds from where he sits
        self._ring, self._fresh, self._holding = deque(maxlen=26), 0, False
        self._maybe = None                           # a faint call: [chunks until it is checked, the check]
        self._begin, self._tail = None, []           # sound that already belongs to the next sentence
        self._talk, self._shown, self._draft_gap = 0, 0, 0.0         # number of the sentence being said, and of the one on the screen
        self._guesses = threading.local()
        self._words_lock = threading.Lock()
        self._stt = ThreadPoolExecutor(max_workers=4, thread_name_prefix="stt")
        self.writer = Writer(lambda pcm: self._ask(pcm))
        self.mic = Mic()
        self._mic_no = self.mic.changed

    def _load_models(self):
        """Both run on this PC. Without the wake model he is called with the hotkey only; the room is never streamed out."""
        try:
            import openwakeword
            from openwakeword.model import Model
            try:
                openwakeword.utils.download_models(model_names=["none"])     # only the small shared files, once
            except Exception as e:
                log.warning(f"wake word support files: {e}")
            self.ww = Model(wakeword_models=[str(HERE / "assets" / "hey_sigi.onnx")], inference_framework="onnx")
        except Exception as e:
            log.error(f"wake word unavailable, hotkey only: {e}")
        try:
            from openwakeword.vad import VAD
            self.vad = VAD()
            self.vad.predict(np.zeros(CHUNK, dtype=np.int16), frame_size=640)
        except Exception as e:
            self.vad = None
            log.warning(f"neural speech detector unavailable, using volume: {e}")

    # ------------------------------------------------------------------ sound
    @property
    def mic_ok(self):
        return self.mic.alive

    def read(self):
        c = self.mic.read()
        self.last_rms = rms(c)
        if self._mic_no != self.mic.changed:         # another microphone: old loudness means nothing
            self._mic_no, self.noise, self.ref_level = self.mic.changed, None, 0.0
            self._history.clear()
        if self.mic.alive and not self._holding:
            self._learn_noise()
        self._n += 1
        if self._n % 2 == 0:
            ui.level(min(1.0, self.last_rms / 4000))
        return c

    def _learn_noise(self):
        """The quiet moments of the last seconds are the room. Drops at once, rises slowly so talking isn't learnt."""
        self._history.append(self.last_rms)
        low = max(20.0, float(np.percentile(self._history, 20)))
        self.noise = low if self.noise is None or low < self.noise else self.noise + 0.01 * (low - self.noise)

    def flush(self):
        """Forget everything heard so far."""
        self.mic.clear()
        if self.ww:
            self.ww.reset()
        self._ring.clear()
        self._fresh, self._maybe, self._begin, self._tail = 0, None, None, []

    def close(self):
        self.mic.close()
        self.writer.close()
        self._stt.shutdown(wait=False, cancel_futures=True)

    def _louder(self, chunk):
        """The speech detector is deaf to a quiet microphone: give it the loudness it knows."""
        now = rms(chunk)
        gain = 1200 / max(now, 8 * (self.noise or 40.0), float(np.percentile(self._history, 90)) if self._history else 0.0, 1.0)
        return chunk if gain <= 1.2 else (chunk * min(gain, 10.0)).astype(np.int16)

    def speech_prob(self, chunk):
        """0..1: is this chunk human speech?"""
        if self.vad is not None:
            try:
                p = float(self.vad.predict(self._louder(chunk), frame_size=640))
                if 0.1 <= p < 0.5 and rms(chunk) > 6 * max(self.noise or 1e9, 10.0):      # it doubts some voices; far above
                    p = max(p, 0.5 if p >= 0.2 else 0.4)                                # the room's noise its doubt is enough
                return p
            except Exception:
                pass
        return 1.0 if rms(chunk) > max(350.0, (self.noise or 0.0) * 2.5) else 0.0

    @staticmethod
    def level_of(pcm):
        """How loud the talking itself was, without its pauses: one short word counts like a long sentence."""
        x = np.asarray(pcm, dtype=np.float32)
        n = len(x) // CHUNK
        if not n:
            return 0.0
        loud = np.sqrt((x[: n * CHUNK].reshape(n, CHUNK) ** 2).mean(axis=1))
        return float(np.percentile(loud[loud >= 0.25 * loud.max()], 60))

    def _ref(self):
        return self.ref_level if time.monotonic() - self._ref_at < 300 else 0.0

    def heard_him(self, level, fresh=False):
        old = 0.0 if fresh else self._ref()
        self.ref_level = 0.7 * old + 0.3 * level if old else level
        self._ref_at = time.monotonic()

    def _room(self):
        """How loud a TV or people already were before he called (the last 1.6 seconds may be the call itself)."""
        before = list(self._idle)[:-20]
        return float(np.percentile(before, 90)) if len(before) >= 12 else 0.0

    def _near(self, level):
        """Loud enough to be him at the desk, not a TV or someone across the room."""
        ref, floor = self._ref(), 1.6 * (self.noise or 0.0)
        return level >= (max(0.25 * ref, min(floor, 0.5 * ref)) if ref else floor)

    def beep(self, freq=1046, dur=0.09):
        t = np.linspace(0, dur, int(22050 * dur), False)
        tone = (np.sin(2 * np.pi * freq * t) * 0.22 * np.hanning(t.size)).astype(np.float32)
        try:
            with self.mic.lock:
                self.mic.sd.play(tone, 22050)
                self.mic.sd.wait()
        except Exception:
            pass

    # ------------------------------------------------------------------ the name
    def _score(self, chunk):
        return float(max(self.ww.predict(chunk).values()))

    def wait_wake(self, chunk):
        """Feed one chunk from read(). None = nobody called; "" = he did, and what he goes on to say is the first sentence();
        voice_id.DENIED when only his voice is allowed and it was someone else."""
        if not self.ww:
            return None
        self._idle.append(rms(chunk))
        self._ring.append(chunk)                     # the last two seconds, so the name itself is in the recording
        self._fresh += 1
        score = self._score(chunk)
        least = float(CFG.get("wake_threshold", 0.6))
        if self._fresh < 6 or score < least:
            return self._faint(score >= self.MAYBE * least and self._fresh >= 6)
        self._maybe = None
        private = bool(CFG.get("only_my_voice"))
        if score >= self.SURE and not private:
            ui.state("listening")                    # react right away; an unsure call shows nothing until it is checked
        peak, frames, after, quiet = score, list(self._ring), 0, 0
        for _ in range(9):                           # does the sentence go on, or was it only the name?
            c = self.read()
            frames.append(c)
            before, peak = peak, max(peak, self._score(c))
            if before < self.SURE <= peak and not private:
                ui.state("listening")                # sure only now: don't wait for the rest to show it
            if self.speech_prob(c) >= 0.4:
                after, quiet = after + 1, 0
            else:
                quiet += 1
            if quiet >= 4 or after >= 5:
                break
        self.flush_wake()
        audio, sure, extra = np.concatenate(frames), peak >= self.SURE, []
        mine = voice_id.allowed(audio, True)         # on this PC, so a stranger's unsure call is never sent out
        if not mine:
            if sure and not private:
                ui.state("idle")
            return voice_id.DENIED if sure else None
        if not sure:
            job, t0 = self._stt.submit(self._wake_text, audio.tobytes()), time.monotonic()
            while not job.done() and time.monotonic() - t0 < self.CHECK_WAIT:
                extra.append(self.read())            # keep recording, nothing is lost
            if not (job.done() and self.NAME_RE.search(job.result() or "")):
                log.info(f"wake: not confirmed ({peak:.2f})")
                self.mic.unread(extra)
                return None
        self.heard_him(self.level_of(audio), fresh=True)
        ui.state("listening")
        self.on_speech()
        going = after >= 5 or quiet < 3 or sum(self.speech_prob(c) >= 0.5 for c in extra) >= 3
        self.mic.unread(extra)                       # what he starts saying next is in there
        self._begin = frames if going else None
        log.info(f"wake ({peak:.2f}){'' if going else ', name only'}")
        return ""

    def _faint(self, maybe):
        """The name said together with the order, or quickly, gets a low score. Then the speech model on this PC reads the last
        two seconds, while the listening goes on: nothing is sent out, shown or lost. Returns what wait_wake() returns."""
        if maybe and not self._maybe and self.writer.model:
            self._maybe = [4, None]                  # the end of the name is still to come
        if not self._maybe:
            return None
        wait, job = self._maybe
        if wait:
            self._maybe[0] -= 1
        elif not job:
            self._maybe[1] = self._stt.submit(self._named, np.concatenate(self._ring).tobytes())
        elif job.done():
            self._maybe = None
            if not job.exception() and job.result():
                frames = list(self._ring)
                self.flush_wake()
                audio = np.concatenate(frames)
                if voice_id.allowed(audio, True):
                    self.heard_him(self.level_of(audio), fresh=True)
                    ui.state("listening")
                    self.on_speech()
                    self._begin = frames             # (only the name in it: that sentence is empty, and he goes on)
                    log.info("wake (by its words)")
                    return ""
        return None

    def flush_wake(self):
        self.ww.reset()
        self._ring.clear()
        self._fresh = 0

    def _named(self, pcm):
        """Did the model on this PC hear the call in it?"""
        return any(self.CALL_RE.search(tidy(t)) for t, _ in self.writer.heard(pcm))

    def strip_name(self, text, called=False):
        """The words after the name; the text itself when there is no name in it."""
        m = self.NAME_RE.search(text)
        if m and len(text[:m.start()].split()) <= 3:
            after = text[m.end():].strip(" ,.!?")
            text = after if after or called else text[:m.start()]      # "עצור, סיגי" is the whole order
        elif called:                                 # the name was clear but written down wrong ("היי שיגי")
            text = re.sub(r"^\s*(היי|הי|אי|hey)[\s,]+\S+", "", text, flags=re.I)
        return text.strip(" ,.!?")

    @classmethod
    def is_stop(cls, text):
        bare = re.sub(r"[.,!?]", " ", cls.NAME_RE.sub(" ", text or ""))          # "סיגי, עצור!" however it was written
        return bool(cls.STOP_NOW.fullmatch(" ".join(bare.split())))

    # ------------------------------------------------------------------ one sentence after the other
    def sentence(self, alive):
        """The next thing he says, as soon as he finished it; None when alive() says that it is over or he was stopped.
        Starts only on real speech near the microphone. Call it again at once: nothing between two sentences is lost."""
        begin, self._begin = self._begin, None
        if begin:
            return self._capture(begin, voiced=8, called=True)
        pre, self._tail = deque(self._tail, maxlen=6), []
        recent = deque(maxlen=3)
        while alive() and not self.halt.is_set():
            c = self.read()
            pre.append(c)
            recent.append(self.speech_prob(c) >= 0.5 and self._near(self.last_rms))
            if sum(recent) >= 2:                     # speech in 2 of the last 3 chunks
                self.on_speech()
                if said := self._capture(list(pre), voiced=2):
                    return said
                pre, self._tail = deque(self._tail, maxlen=6), []
                recent.clear()
        return None

    def pause_needed(self, text):
        """Seconds of silence that mean "I finished", judged by the words so far."""
        pause = float(CFG.get("pause_seconds", 0.9))
        t = self.strip_name(text or "")
        if t and direct.goes_on(t):
            return pause
        if t and self.is_stop(t):
            return min(pause, 0.3)                   # as soon as the words are known
        if self.COMPLETE.fullmatch(t) or apps.instant(t) or direct.mine(t) or (text and not t):    # (only the name: go back to listening, nothing is lost)
            return min(pause, 0.6)
        if not t or self.UNFINISHED.search(t):
            return max(1.8, 2 * pause)
        return pause

    def _capture(self, frames, voiced=0, called=False, max_seconds=40.0):
        """Record until the sentence is over. It is written down already in the first short pause, so when the sentence
        really is over the words are ready, or on their way while the next sentence is recorded."""
        at = time.monotonic() - len(frames) * STEP
        with self._words_lock:
            self._talk += 1                          # drafts of the sentence before are out of date
        self._holding = True
        try:
            return self._capture_now(frames, voiced, called, at, max_seconds)
        finally:
            self._holding, self._tail = False, frames[-2:]
            with self._words_lock:
                self._talk += 1

    def _capture_now(self, frames, voiced, called, at, max_seconds):
        no, pause = self._talk, float(CFG.get("pause_seconds", 0.9))
        longest = max(1.8, 2 * pause)
        silent, total, early, draft, draft_at = 0, 0, None, None, 0.0
        loud = self.level_of(np.concatenate(frames))                        # how loud the speaker himself is
        self._draft_gap, room, far = 0.6, 1.2 * self._room(), self.FAR * self._ref()
        near = not far                               # once it was surely him, a TV behind him can't take the sentence away
        while total * STEP < max_seconds:
            if self.halt.is_set():
                return None
            c = self.read()
            frames.append(c)
            total += 1
            share = 0.2 if silent < 4 else 0.3       # a TV behind him neither keeps the sentence open nor reopens it
            if self.speech_prob(c) >= 0.35 and self.last_rms >= max(share * loud, min(room, 0.33 * loud), 0.7 * far):
                loud = max(self.last_rms, 0.98 * loud)
                if early is not None:                # still talking: the early text is out of date
                    early.cancel()
                    early = None
                silent, voiced = 0, voiced + 1
            else:
                silent += 1
            quiet, now = (silent + 0.5) * STEP, time.monotonic()               # (he stopped inside a chunk, not at its end)
            near = near or self.level_of(np.concatenate(frames)) >= far
            if not near:
                if voiced >= 8 or silent >= 3:
                    return None                      # not him: never sent out, and he can start a sentence over it at once
                continue
            if voiced >= 5 and silent < 4 and early is None and (draft is None or draft.done()) \
                    and now - draft_at >= max(self._draft_gap, total * STEP / 15):
                draft_at = now                       # one draft at a time, further apart when the net or sentence is long
                draft = self._stt.submit(self._draft, np.concatenate(frames).tobytes(), no)
            if early is None and voiced >= 3 and silent >= 3:       # Google is often slower than the pause itself
                early = self._stt.submit(self._write, np.concatenate(frames).tobytes())
                early.add_done_callback(self.on_words)                          # he may already be understood in the pause
            if early is not None and early.done():
                need = pause if early.exception() else self.pause_needed(early.result()[0])
                thought = getattr(early, "thought", None)
                if need == pause and thought and thought.done() and thought.result().verdict == "yes" and thought.result().act != "TYPE":
                    need = min(pause, 0.5)           # a whole order, and it is understood: nothing to wait for
                if quiet >= need:
                    break
            elif voiced < 3 and quiet >= pause:      # a cough or a click
                return None
            if quiet >= longest:
                break
        tail = max(0, silent - 3)                    # the recording without the long pause at its end
        pcm = np.concatenate(frames[:len(frames) - tail] if tail else frames)
        return Sentence(no, at, pcm, self.level_of(pcm), called, early or self._stt.submit(self._write, pcm.tobytes()))

    def show(self, said, words):
        """The final words on the screen, unless he is already seen saying the next sentence."""
        with self._words_lock:
            if said.no >= self._shown:
                ui.hearing(words, final=True)

    # ------------------------------------------------------------------ writing down (Google, free)
    def _ask(self, pcm):
        """[{transcript, confidence?}], best first. The only place where sound leaves the PC. Raises when offline."""
        try:
            res = self.rec.recognize_google(self.sr.AudioData(pcm + HUSH, RATE, 2), language="he-IL", show_all=True)
        except self.sr.UnknownValueError:
            return []
        alts = res.get("alternative") if isinstance(res, dict) else None
        return [a for a in alts or [] if a.get("transcript")]

    @property
    def last_alternatives(self):
        """The other guesses for the sentence that this thread wrote down last, best first (sentences are written down in parallel)."""
        return getattr(self._guesses, "of", ())

    @last_alternatives.setter
    def last_alternatives(self, texts):
        self._guesses.of = tuple(texts)

    def _google(self, pcm):
        """The text, or None when nothing reliable was heard."""
        text, self.last_alternatives = self.writer.transcribe(pcm)
        return text

    def _write(self, pcm):
        """(text or None, other guesses). Raises when it failed twice."""
        for last in (False, True):
            self.last_alternatives = ()
            try:
                return self._google(pcm), self.last_alternatives
            except Exception as e:
                log.warning(f"speech recognition: {type(e).__name__}")
                if last:
                    raise

    def _wake_text(self, pcm):
        """What was said, preferring a guess that has the name in it. Only what this PC can't confirm goes to Google."""
        with contextlib.suppress(Exception):
            if self.writer.model and self._named(pcm):
                return CALL
        try:
            texts = [a["transcript"] for a in self._ask(pcm)]
        except Exception as e:
            log.warning(f"wake check: {e}")
            return ""
        return next((t for t in texts if self.NAME_RE.search(t)), texts[0] if texts else "")

    def _draft(self, pcm, talk):
        """The words so far, only for his eyes."""
        t0 = time.monotonic()
        try:
            t = self.strip_name(self.writer.draft(pcm))
        except Exception:
            self._draft_gap = 3.0                    # offline or blocked: don't hammer
            return
        self._draft_gap = min(3.0, max(0.6, time.monotonic() - t0))
        with self._words_lock:
            if t and talk == self._talk:
                self._shown = talk
                ui.hearing(t)
