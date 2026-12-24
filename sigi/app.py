# -*- coding: utf-8 -*-
"""The live session. Called (name or hotkey), he talks and Sigi listens without a gap until it has been quiet for a while,
also while it works and while an answer is on the screen.

Three threads, and none waits for another:
  listen()  owns the microphone: the name, and in a session sentence after sentence
  follow()  takes the sentences in the order he said them, as soon as each is written down, and hands them to route()
  work()    does the tasks, one after the other
route() is the one place where every sentence, spoken or typed, finds its way: stop, wait, goodbye, into the running task,
or a task of its own."""
import contextlib
import os
import queue
import re
import sys
import threading
import time
from collections import deque, namedtuple
from concurrent.futures import Future, ThreadPoolExecutor

from sigi import apps, core, direct, system          # direct = dictation and pressing a named button, without Claude
from sigi.core import BACKGROUND_START, CFG, HERE, OS, VERSION, clean_value, log, save_config
from sigi.ears import Ears
from sigi.meant import KEYS, NO, UNSURE, Meant, Thought, orders
from sigi.overlay import HOLD, overlay
from sigi.ui import ui
from sigi.voiceid import voice_id

NAME = r"(?:(?:היי )?סיגי )?"
BYE = re.compile(NAME + r"(?:זהו|זהו זה|זה הכו?ל|תודה|תודה רבה|לא תודה|זהו תודה|תודה זהו|עזוב|לא משנה|לא צריך|לך לישון)"
                 r"(?: תודה)?(?: סיגי)?(?: זהו)?")
_WAIT = r"(?:רגע|רק רגע|שנייה|רק שנייה|חכה|תחכה|חכי|תחכי)"
WAIT = re.compile(rf"{NAME}{_WAIT}(?: {_WAIT}| אחד| אחת| סיגי)*")              # hold what you do, and hear what comes next
GO_ON = re.compile(NAME + r"(?:אוקיי |אוקי |טוב |כן )?(?:תמשיך|המשך|אפשר להמשיך)(?: הלאה| סיגי)?")
YES = re.compile(NAME + r"(?:כן|בטח|תמשיך|מאשר|קדימה|יאללה|אוקיי|בסדר|תשלח|שלח|תמחק|תאשר)(?: (?:כן|בטח|תמשיך|בבקשה|סיגי|קדימה|תעשה את זה))*")
AGREES = re.compile(r"(?:כן|בטח|תמשיך|מאשר|קדימה|יאללה|אוקיי|בסדר|תשלח|שלח|תמחק|תאשר)(?= |$)")       # may permit something
# said while he works, these change what he is doing: don't wait for the step he is at. Everything else joins the list
STEER = re.compile(NAME + r"(?:(?:לא|אל|בעצם|אבל|רגע|חכה|שנייה|עצור|תעצור|תפסיק|די|עזוב|תעזוב|בטל|תבטל|טעות|טעית|במקום|דווקא|קודם|לפני זה|תתקן|תחליף|תשנה)(?= )"
                   r"|.*(?<!\S)(?:התכוונתי|לא את זה|לא זה|לא ככה|לא שם|במקום זה)(?!\S))")
SOUND = re.compile(r"ווליום|עוצמה|סאונד|מוזיקה|שיר|פאוז|תגביר|הגבר|תנמיך|הנמך|תחליש|תשתיק|השתק")          # these disturb no task
NEXT = re.compile(NAME + r"(?:הבא|עשיתי|סיימתי|לחצתי|פתחתי|בחרתי)(?: (?:את זה|זה|עכשיו|הבא))?")            # the answer to a mark
GUIDE = 60.0                                      # seconds of quiet that are fine while he follows a mark on the screen
DICTATING = 90.0                                  # the same, while he dictates
SURELY = 0.5                                      # a "yes" that is quieter than this part of his own voice may be the television's
SLOW = 14.0                                       # seconds until words that still aren't written down are given up
OOPS = "משהו השתבש. נסה שוב."

Task = namedtuple("Task", "text alternatives how at was thought", defaults=(Thought(UNSURE),))    # how: called | overheard (nobody said the name) | typed


def plain(text):
    return " ".join(re.sub(r"[.,!?]", " ", text or "").split())


def reading(text):
    """Seconds to read it. (hud.html counts the same)"""
    return min(20.0, 3.0 + 0.065 * len(text))


class Assistant:
    def __init__(self):
        self.ears = self.brain = self.hotkey = None
        self.starting, self.learning = True, False
        self.live = False                         # a session is open: he is heard without the name
        self.fresh = False                        # its first sentence is still to come: that one is surely for Sigi
        self.working = False                      # work() has something to do
        self.last = 0.0                           # when something was last said, done or read: the quiet is counted from here
        self.asked = 0.0                          # since when a question of Sigi is on the screen (0 = none)
        self.bye = False                          # he said thanks: the session ends with the work
        self.extra = 0                            # what he added to the running task
        self.drops = 0                            # a sentence that is on its way while he stops everything is off too
        self.tasks, self.turn = deque(), threading.Condition(threading.RLock())
        self.said, self.news = deque(), threading.Condition()
        self.meant, self.judges = Meant(), ThreadPoolExecutor(3, "meant")     # was it said to Sigi, and what is simple?
        self.doing = ""                           # the task that runs, in his words
        self.did = []                             # done without the brain since it was last asked
        self.view = None                          # (when, Future): window, field and buttons, looked up while he talks
        self.jobs = queue.Queue()
        self.called = threading.Event()           # hotkey or a click: open a session
        self.over = threading.Event()             # stopped by hand: the session ends in the middle of a word
        self.stopped = threading.Event()          # the running task was stopped
        self._ears_at, self._ears_wait, self._denied, self._warm_at = 0.0, 5.0, -99.0, -99.0

    # ------------------------------------------------------------------ from other threads
    def call(self):
        """Hotkey, or a click on the box: opens a session; when one is open or he works, ends everything."""
        if self.live or self.working or self.learning:
            self.stop()
        else:
            self.called.set()

    def stop(self):
        """By hand: everything ends now, also the session."""
        busy = self.working
        self.over.set()
        self.called.clear()
        self.drop()
        ui.state("idle")
        if busy:
            ui.toast("עצרתי")

    def drop(self):
        """What he does and what waits its turn is off, and so is what he said before."""
        with self.turn, self.news:
            self.said.clear()
            self.tasks.clear()
            self.stopped.set()                    # (also for a task that begins in this moment, see work)
            self.asked, self.extra, self.drops = 0.0, 0, self.drops + 1
        direct.stop()
        if self.brain:
            self.brain.stop()
        overlay.clear()

    def typed(self, text):
        if text := str(text or "").strip()[:4000]:
            self.route(text, how="typed")

    def in_loop(self, fn, timeout):
        """Run fn on the thread that owns the microphone and return its result."""
        job = Future()
        self.jobs.put((job, fn))
        try:
            return job.result(timeout)
        finally:
            if not job.cancel() and not job.done():     # not started by now: don't surprise him later
                self.over.set()                   # still listening, but nobody waits for the answer

    def quit(self):
        log.info("quit")
        dog = threading.Timer(3, os._exit, (0,))  # a stuck sound driver must not keep him from leaving
        dog.daemon = True
        dog.start()
        try:
            self.stop()
            from sigi.screen import screen
            screen.release()                      # never leave a mouse button held down
            screen.give_clipboard_back()          # nor a pasted text in place of what he had copied
        except Exception as e:
            log.warning(f"quit: {e}")
        finally:
            system.remove_tray()
            os._exit(0)

    # ------------------------------------------------------------------ parts
    def load_brain(self):
        from sigi.brain import Brain
        brain = Brain()
        brain.on_answer = self.answer             # an answer on the way, while it goes on with what he added
        self.brain = brain

    def open_ears(self):
        """Also called again later when it failed. A microphone that comes and goes is handled inside Ears."""
        try:
            self.use_ears(Ears())
        except Exception as e:
            log.warning(f"no ears yet: {type(e).__name__}: {e}")
            self._later()

    def use_ears(self, ears):
        ears.halt = self.over
        ears.on_words = self.think
        ears.on_speech = self.talks               # before his sentence ends, so the first request finds an open connection
        self.ears, self._ears_wait = ears, 5.0

    def drop_ears(self):
        ears, self.ears = self.ears, None
        self._later()
        with contextlib.suppress(Exception):
            ears.close()

    def _later(self):
        self._ears_at = time.monotonic() + self._ears_wait
        self._ears_wait = min(60.0, self._ears_wait * 2)

    def talks(self):
        """He started a sentence: connection and picture are ready before it ends."""
        self.warm()
        self.view = self.judges.submit(direct.scene)
        if self.brain:
            self.brain.look()

    def warm(self):
        """Open the connection while he is still talking."""
        direct.warm()
        if self.brain and CFG.get("anthropic_api_key") and time.monotonic() - self._warm_at > 60:
            self._warm_at = time.monotonic()
            threading.Thread(target=self.brain.warm, daemon=True, name="warm").start()

    def settle(self):
        """What the box shows when nothing is being done."""
        with self.turn:
            if not self.working:
                ui.state("listening" if self.live and not self.over.is_set() else "idle")

    # ------------------------------------------------------------------ listen(): the microphone
    def listen(self):
        while True:
            try:
                self.listen_once()
            except Exception:
                log.exception("listening")        # typing and the hotkey go on; the microphone is tried again soon
                if self.ears:
                    self.drop_ears()

    def listen_once(self):
        """One piece of sound at rest; a whole session when he calls."""
        self.over.clear()
        self.run_job()
        if self.called.is_set():
            self.called.clear()
            self.session()
        elif not self.ears:
            if time.monotonic() >= self._ears_at:
                self.open_ears()
            time.sleep(0.05)
        else:
            heard = self.ears.wait_wake(self.ears.read())
            if heard == voice_id.DENIED:
                self.denied()
            elif heard is not None and not self.over.is_set():
                self.session()

    def session(self):
        """From the call until it has been quiet for a while."""
        if not (self.ears and self.ears.mic_ok):
            ui.toast("לא מוצא מיקרופון. אפשר לכתוב לי.", "warn")
            ui.write()
            return
        self.last, self.bye, self.fresh, self.live = time.monotonic(), False, True, True
        self.meant.reset()
        self.did = []
        ui.js("conversation", True)
        self.settle()
        self.warm()
        try:
            while said := self.ears.sentence(self.alive):
                with self.news:
                    if self.over.is_set():
                        break
                    said.sure, said.verdict = self.fresh and not self.said, None
                    said.ready = False
                    self.said.append(said)
                said.job.add_done_callback(lambda _, said=said: self._ring(said))
        finally:
            self.live = False
            if self.brain_waits():
                self.drop()                       # he left it waiting
            ui.js("conversation", False)
            self.settle()
        if not self.ears.mic_ok:
            ui.toast("לא מוצא מיקרופון. בדוק שהוא מחובר.", "warn")
        self.ears.flush()

    def alive(self):
        """Between two sentences: does the session go on?"""
        if not self.ears.mic_ok:
            return False
        if self.said or self.working and not self.brain_waits():
            return True
        quiet = DICTATING if self.dictating() else GUIDE if self.brain and self.brain.guiding else CFG["session_seconds"]
        return not self.bye and time.monotonic() - self.last < quiet

    @staticmethod
    def dictating():
        return direct.mode.is_set()

    def brain_waits(self):
        return bool(self.brain and self.brain.paused.is_set())

    def denied(self):
        self.settle()
        if time.monotonic() - self._denied > 20:  # once, not for every sentence on TV
            self._denied = time.monotonic()
            ui.toast("אני מגיב רק לקול שאני מכיר.", "warn")

    # ------------------------------------------------------------------ follow(): from sound to words, in his order
    def think(self, job):
        """The words of a sentence are there, maybe before it is surely over: find out beside everything else what he means.
        A job whose sentence went on is simply forgotten."""
        try:
            if job.cancelled() or job.exception() or getattr(job, "thought", None):
                return
            text, others = job.result()
            if not text:
                return
            called = self.fresh and not self.said or bool(Ears.NAME_RE.search(text))
            words, view = self.ears.strip_name(text, called), self.view
            if len(re.findall(r"\w", words)) < 2 or self.surely(words):
                return

            def scene():
                try:
                    return view.result(0.4) if view else {}
                except Exception:
                    return {}
            asked = bool(self.asked or self.brain and self.brain.expects)
            job.thought = self.judges.submit(self.meant.think, self.brain, words, others, scene, self.doing, asked, called)
        except Exception as e:                    # take() goes on without it
            log.info(f"think: {type(e).__name__}")

    def _ring(self, said):
        self.think(said.job)                      # (usually done already, in the pause)
        said.verdict = getattr(said.job, "thought", None)
        with self.news:
            said.ready = True
            self.news.notify_all()
        if said.verdict:
            said.verdict.add_done_callback(self._notify)

    def _notify(self, _):
        with self.news:
            self.news.notify_all()

    def surely(self, text):
        """What nobody says by the way: exact orders for the computer, and the short answers Sigi waits for."""
        bare, brain = plain(text), self.brain
        if not brain or self.dictating() or Ears.is_stop(text) or WAIT.fullmatch(bare) or BYE.fullmatch(bare):
            return True
        if YES.fullmatch(bare) or GO_ON.fullmatch(bare):
            return bool(self.asked or self.brain_waits() or brain.consent.pending or brain.expects)
        if brain.guiding and NEXT.fullmatch(bare):
            return True
        return bool(direct.mine(text) or apps.instant(text))

    def _next(self):
        """The first sentence, once its words are known; only a stop overtakes the ones before it."""
        for i, said in enumerate(self.said):
            done = said.job.done()
            if i == 0 and (said.ready and (not said.verdict or said.verdict.done()) or time.monotonic() - said.at > SLOW + len(said.pcm) / 16000):
                return said
            if done and not self.dictating() and not said.job.exception() and Ears.is_stop(said.job.result()[0]):
                return said

    def follow(self):
        while True:
            with self.news:
                self.news.wait_for(self._next, 0.5)
                drops = self.drops
                if said := self._next():
                    while self.said.popleft() is not said:
                        pass
            if said:
                try:
                    self.take(said, drops)
                except Exception:
                    log.exception("a sentence")

    def take(self, said, drops):
        """One sentence whose words are known: was it him, and did he talk to Sigi?"""
        try:
            text, others = said.job.result(0)
        except Exception as e:                    # not his fault: he isn't asked to say it again
            log.warning(f"no words: {type(e).__name__}")
            ui.toast("אני לא מצליח להבין דיבור. בדוק את האינטרנט.", "warn")
            return
        ears, ref = self.ears, self.ears._ref() if self.ears else 0.0
        if not ears or not self.his(said, text or "", ref):
            ui.js("forgetLast")
            return
        if not text:
            ui.js("forgetLast")
            if not self.working and said.level >= SURELY * ref:
                ui.toast("לא הבנתי. תגיד שוב?", "warn")
            return
        if said.level >= SURELY * ref:
            ears.heard_him(said.level)
        words = ears.strip_name(text, said.called) if not self.dictating() else text      # ("סיגי, ..." ends the dictation)
        if len(re.findall(r"\w", words)) < 2:
            self.last = time.monotonic()          # only the name: he goes on in a moment
            return
        if drops != self.drops:
            return
        thought = said.verdict.result() if said.verdict and said.verdict.done() else Thought(UNSURE)
        sure = said.sure or said.called or bool(Ears.NAME_RE.search(text))
        if said.verdict and not sure:
            verdict = thought.verdict
            if verdict == UNSURE and self.working and not (orders(words) or STEER.match(plain(words))):
                verdict = NO                      # in doubt the work isn't disturbed; at rest the brain looks at it once more
            if verdict == NO:
                self.meant.note("other", words)   # he sees his words leave, and nothing happens
                ui.js("forgetLast")
                return
        ears.show(said, words)
        how = "called" if self.fresh or Ears.NAME_RE.search(text) else "overheard"
        self.fresh = False
        self.route(words, others, how, said.at, thought)

    def his(self, said, text, ref):
        """Cheap checks on this PC; the brain decides about the rest (IGNORE)."""
        if said.level < ref * Ears.FAR:
            log.info("not for me: too far")
            return False
        # a "yes" can send, pay or run something: the television must not say it for him
        if AGREES.match(plain(text)) and said.level < ref * SURELY:
            log.info("a yes, but not surely his")
            return False
        return voice_id.allowed(said.pcm, True)   # (always true unless he asked for only his voice)

    # ------------------------------------------------------------------ the one place where a sentence finds its way
    def route(self, text, alternatives=(), how="typed", at=None, thought=Thought(UNSURE)):
        """text: what he said, without the name; alternatives: other guesses of the recognition; at: when he began to say it.
        Takes a few ms and never waits. Order matters: what must be immediate comes first."""
        self.meant.note("typed" if thought.act == "TYPE" else "to", text)
        bare, now, was = plain(text), time.monotonic(), self.last
        at, self.last, self.bye = at or now, now, False
        brain, busy = self.brain, self.working
        if self.dictating():                      # every word is text now, also "רגע" or "די"
            self.begin(Task(text, alternatives, how, now, was, thought))
            return
        if WAIT.fullmatch(bare):                  # hold it where it is
            if busy and brain and brain.pause():
                ui.action("מחכה לך")
            return
        if Ears.is_stop(text) or BYE.fullmatch(bare):
            if not Ears.is_stop(text):
                if busy:
                    self.bye = True               # "תודה" in the middle: finish, and then go
                    return
                if brain:
                    brain.leaving = 0.0           # and after an approved shutdown it doesn't call it off
            self.drop()                           # also a question that waits for a yes, and the marks
            if busy:
                ui.toast("עצרתי")                 # the session goes on
            else:
                self.bye = True
            return
        if self.brain_waits() and (GO_ON.fullmatch(bare) or YES.fullmatch(bare)):
            brain.resume()
            ui.action("ממשיך")
            return
        if YES.fullmatch(bare) and (at < self.asked or busy and not self.asked):
            log.info("said before the question was seen")        # so it is no answer to it
            return
        self.asked = 0.0
        if busy:
            if SOUND.search(bare) and (act := apps.instant(text)):
                threading.Thread(target=self.aside, args=(act,), daemon=True, name="aside").start()
                return
            steer = self.brain_waits() or bool(STEER.match(bare))
            hint = " [כנראה התכוון שזה יוקלד]" if thought.act == "TYPE" else ""
            if brain and brain.correct(text + hint, now=steer, alternatives=alternatives):
                self.extra += not steer
                ui.js("waiting", self.extra + len(self.tasks))
                return
        self.begin(Task(text, alternatives, how, now, was, thought))

    def begin(self, task):
        with self.turn:
            self.tasks.append(task)
            self.turn.notify_all()
            if self.working:
                ui.js("waiting", self.extra + len(self.tasks))

    def aside(self, act):
        """Thread: louder, quieter, the next song, while he goes on with his work."""
        try:
            if answer := act():
                self.answer(answer)
        except Exception:
            log.exception("instant")

    # ------------------------------------------------------------------ work()
    def work(self):
        while True:
            with self.turn:
                self.turn.wait_for(lambda: self.tasks)
                task = self.tasks.popleft()
                self.stopped.clear()
                self.working, self.extra = True, 0
                ui.js("waiting", len(self.tasks))
                ui.state("thinking")
            mine, self.doing = True, task.text
            try:
                mine = self.do(task)
            except Exception:
                log.exception("task")
                ui.toast(OOPS, "error")
            with self.turn:
                self.extra, self.doing = 0, ""
                if mine:
                    self.last = max(self.last, time.monotonic())
                elif self.last == task.at:
                    self.last = task.was          # somebody else talked: that doesn't keep the session open
                if self.tasks:
                    continue
                self.working = False
                ui.js("waiting", 0)
                if not mine and not self.said:
                    ui.js("forgetLast")
                self.settle()

    def do(self, task):
        """False if it wasn't meant for Sigi. First what needs no brain: exact typing and buttons, everyday commands, and the
        one simple step that the quick mind already understood."""
        text = task.text
        try:
            if self.dictating() or not (self.brain and self.brain.consent.pending) and direct.mine(text):
                from sigi.screen import STOP
                with self.turn:
                    if self.stopped.is_set():
                        return True
                    STOP.clear()                  # of an older stop
                ui.state("working")
                overlay.clear()
                answer = direct.handle(text)
                if answer is not None:
                    if not self.stopped.is_set():
                        self.answer(answer)
                    self.did.append(task.text)
                    return True
                text += direct.note()
            act = apps.instant(task.text)
            if act and not self.stopped.is_set():
                if self.brain:
                    self.brain.consent.pending = None         # he went on to something else
                    self.brain.marks = []
                ui.state("working")
                overlay.clear()
                answer = act()
                if answer is not None:
                    self.answer(answer)
                    self.did.append(task.text)
                    return True
            if task.thought.act and not self.stopped.is_set() and not (self.brain and self.brain.consent.pending):
                answer = self.step(task.thought)
                if answer is not None:
                    self.answer(answer)
                    self.did.append(task.text)
                    return True
                text += direct.note()
        except Exception:
            log.exception("instant")
        if self.stopped.is_set():
            return True
        if self.did:                              # or "לא, את השני" would mean nothing to it
            text += "\n[המערכת: מאז הפעם הקודמת כבר בוצע בלעדיך, לפי מה שאמר: " + " | ".join(d[:120] for d in self.did[-5:]) + "]"
            self.did = []
        if not self.brain:
            self.load_brain()
        brain = self.brain
        brain.heard = task.how, list(task.alternatives)
        answer = brain.ask(text, self.stopped.is_set)
        if brain.error == "no_key":
            ui.settings()
        if brain.marks:
            threading.Thread(target=self.guide, args=(brain.marks,), daemon=True, name="guide").start()
        if brain.ignored:
            return False
        if not self.stopped.is_set():
            self.answer(answer)
        return True

    def step(self, thought):
        """One simple step. None = it didn't work out: the brain takes over."""
        from sigi.screen import STOP, screen
        with self.turn:
            if self.stopped.is_set():
                return ""
            STOP.clear()                          # of an older stop
        act, arg = thought.act, thought.arg
        ui.state("working")
        overlay.clear()
        if self.brain:
            self.brain.marks = []
        if act == "TYPE":
            return direct.put(arg)
        if act == "PRESS":
            return direct.press(arg)
        if act == "KEY":
            screen.act("key", {"text": KEYS[arg]})
            return ""
        return "" if (apps.open_app if act == "OPEN" else apps.open_website)(arg).get("ok") else None

    def answer(self, text):
        """Written in the box, long enough to be read. Nobody waits for it: he can talk over it."""
        if not text:
            return
        command = self.brain.consent.command() if self.brain else ""
        text = f"{text} {command}".strip()        # he approves the command itself, not its description
        ui.say("sigi", text)
        self.meant.note("sigi", text)
        now = time.monotonic()
        self.last = max(self.last, now + reading(text))
        self.asked = now if text.endswith("?") or command or self.brain and self.brain.consent.pending else 0.0

    def guide(self, marks):
        """Thread: marks leave when he clicked one or they no longer fit the screen; after his click the next step comes."""
        from sigi.brain import CLICKED
        from sigi.screen import screen
        brain = self.brain

        def current():
            return brain.marks is marks
        try:
            what = screen.watch(marks, current, HOLD)
            if not what or not current():
                return
            overlay.clear()
            if what == "click" and brain.click_next:
                time.sleep(0.6)                   # his click opens something
                if not current():
                    return                        # he said "הבא" himself, or stopped
                self.begin(Task(CLICKED, (), "called", time.monotonic(), self.last))
            brain.marks = []
        except Exception:
            log.exception("guide")

    # ------------------------------------------------------------------ learning his voice
    def run_job(self):
        with contextlib.suppress(queue.Empty):
            job, fn = self.jobs.get_nowait()
            if job.set_running_or_notify_cancel():
                try:
                    job.set_result(fn())
                except Exception as e:
                    job.set_exception(e)

    def learn_voice(self):
        """On the microphone's thread: four short recordings -> the voice print."""
        if not (self.ears and self.ears.mic_ok):
            return {"ok": False, "error": "לא מוצא מיקרופון. בדוק שהוא מחובר."}
        clips, self.learning = [], True
        try:
            for _ in range(6):
                self.ears.beep()
                time.sleep(0.15)                  # let the beep die out
                self.ears.flush()
                end = time.monotonic() + 6
                said = self.ears.sentence(lambda: time.monotonic() < end)
                if self.over.is_set():
                    return {"ok": False, "error": "עצרתי. אפשר לנסות שוב."}
                if said and len(said.pcm) >= 0.7 * 16000:
                    clips.append(said.pcm)
                if len(clips) == 4:
                    break
        finally:
            self.learning = False
            ui.state("idle")
        ok, why = voice_id.enroll(clips) if len(clips) >= 3 else (False, "few")
        if ok:
            return {"ok": True}
        return {"ok": False, "error": {"noisy": "היה רעש. נסה שוב במקום שקט.", "few": "לא שמעתי מספיק. נסה שוב, קרוב למיקרופון."}
                .get(why, "לא הצלחתי ללמוד את הקול שלך. נסה שוב.")}

    # ------------------------------------------------------------------ life
    def updates(self):
        told = None
        time.sleep(20)
        while True:
            info = system.check_update()
            if info.get("available") and info["latest"] != told:
                told = info["latest"]
                ui.js("updateAvailable", told)
            time.sleep(12 * 3600)

    def start(self):
        """Starts silently: nothing is shown until he calls."""
        if not ui.ready.wait(60):
            log.error("the page did not load")
        self.hotkey = system.Hotkey(CFG.get("hotkey", ""), self.call)
        for name, load in (("brain", self.load_brain), ("hotkey", self.hotkey.start), ("apps", apps.warm)):
            try:                                  # whatever fails, the rest goes on
                load()
            except Exception:
                log.exception(name)
        jobs = [lambda: system.set_start_with_windows(bool(CFG.get("start_with_windows", True))), self.updates, self.follow, self.work]
        if CFG.get("only_my_voice"):
            jobs.append(voice_id.ready)
        for job in jobs:
            threading.Thread(target=job, daemon=True).start()
        self.warm()
        self.open_ears()
        self.starting = False
        log.info(f"Sigi {VERSION} is ready")
        self.listen()


# ---------------------------------------------------------------- the page's calls
def check_key(key):
    """(key is right, what to tell him or None). Asks for one word: only a real request shows that there is no credit."""
    from sigi import brain
    try:
        import anthropic
        anthropic.Anthropic(api_key=key, max_retries=0, timeout=12).messages.create(
            model=core.MODELS[0], max_tokens=1, messages=[{"role": "user", "content": "hi"}])
    except Exception as e:
        kind = brain.trouble(e)
        log.info(f"key check: {kind}")
        if kind == "bad_key":
            return False, "Claude לא קיבל את המפתח. העתק אותו שוב מהאתר והדבק כאן."
        if kind == "credit":
            return True, "המפתח נכון, אבל אין קרדיט בחשבון. הוסף קרדיט באתר, בעמוד Billing, ונסה שוב."
        if kind in ("offline", "slow"):
            return False, "אין חיבור ל-Claude. בדוק את האינטרנט ונסה שוב."
    return True, None


class Api:
    """Each call comes on its own thread. pywebview publishes every public name here, so the rest is private."""

    def __init__(self, app):
        self._app, self._lock = app, threading.Lock()

    def ui_ready(self):
        ui.flush()
        return True

    def shape(self, mode, height=100):
        ui.shape(mode, height)

    def push_to_talk(self):
        self._app.call()

    def stop(self):
        self._app.stop()

    def send_text(self, text):
        self._app.typed(text)

    def get_settings(self):
        try:
            from sigi.brain import SPEND
            spent = round(SPEND.today(), 4)
        except Exception as e:
            log.warning(f"spend: {e}")
            spent = 0.0
        app = self._app
        return {**{k: v for k, v in CFG.items() if k != "anthropic_api_key"},
                "has_key": bool(CFG.get("anthropic_api_key")), "version": VERSION, "spent_today": spent,
                "voice_enrolled": voice_id.enrolled,
                "mic_ok": app.starting or bool(app.ears and app.ears.mic_ok)}

    def save_settings(self, changes):
        with self._lock:
            try:
                return self._save(changes or {})
            except Exception:
                log.exception("settings")
                return {"ok": False, "error": "לא נשמר. נסה שוב."}

    def _save(self, changes):
        new = {}
        for k, v in changes.items():
            v = clean_value(k, v)
            if v is None or (k == "anthropic_api_key" and not v):
                return {"ok": False, "error": "זה לא נשמר. נסה שוב."}
            new[k] = v
        if new.get("only_my_voice") and not voice_id.enrolled:
            return {"ok": False, "error": "קודם אני צריך ללמוד את הקול שלך."}
        error = None
        if "anthropic_api_key" in new:
            good, error = check_key(new["anthropic_api_key"])
            if not good:
                return {"ok": False, "error": error}
        hotkey = self._app.hotkey
        if "hotkey" in new and hotkey and not hotkey.set(new["hotkey"]):
            hotkey.set(CFG.get("hotkey", ""))
            return {"ok": False, "error": "תוכנה אחרת משתמשת בקיצור הזה. סגור אותה ונסה שוב."}
        was = {k: CFG[k] for k in new}
        CFG.update(new)
        if not save_config():
            CFG.update(was)                       # the page goes back to it too
            if "hotkey" in new and hotkey:
                hotkey.set(was["hotkey"])
            return {"ok": False, "error": "לא הצלחתי לשמור. בדוק שיש מקום פנוי במחשב."}
        if "start_with_windows" in new:
            threading.Thread(target=system.set_start_with_windows, args=(new["start_with_windows"],), daemon=True).start()
        if "anthropic_api_key" in new:
            self._app._warm_at = -99.0
            self._app.warm()
        return {"ok": False, "error": error} if error else {"ok": True}      # no credit: saved, but he has to know

    def enroll_voice(self):
        if self._app.live or self._app.working or self._app.learning:
            return {"ok": False, "error": "אני באמצע משהו. נסה עוד רגע."}
        try:
            return self._app.in_loop(self._app.learn_voice, 90)
        except Exception:
            log.exception("learning the voice")
            return {"ok": False, "error": "לא הצלחתי ללמוד את הקול שלך. נסה שוב."}

    def forget_voice(self):
        if not voice_id.forget():
            raise OSError("not deleted")
        CFG["only_my_voice"] = False
        save_config()
        return {"ok": True}

    def check_update(self):
        info = system.check_update()
        return {"ok": info["ok"], "available": info["available"], "latest": info["latest"], "error": info.get("error", "")}

    def update_now(self):
        return system.update_now()

    def open_link(self, url):
        if re.match(r"https://(console\.anthropic\.com|platform\.claude\.com|github\.com)(/|$)", str(url)):
            import webbrowser
            webbrowser.open(url)

    def quit(self):
        self._app.quit()


# ---------------------------------------------------------------- start
def run():
    if "--selftest" in sys.argv:
        code = selftest()
        os._exit(code)                            # helper threads must not keep the build server waiting
    try:
        if system.already_running():
            if not BACKGROUND_START:
                system.signal_first()
            return
        if OS == "Windows":
            import ctypes
            with contextlib.suppress(Exception):  # own icon and group on the taskbar
                ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(core.APP_ID))
        app = Assistant()
        ui.create(Api(app))
        if os.environ.get("SIGI_DEMO") == "1":    # build server: only show the pictures
            from sigi import demo
            ui.start(demo.run)
            os._exit(0)
        system.start_tray(ui.settings, ui.write, app.quit)
        system.watch_signal(ui.settings)
        ui.start(app.start)
    except Exception as e:
        log.exception("fatal")
        if OS == "Windows" and os.environ.get("SIGI_DEMO") != "1":              # never disappear without a word
            import ctypes
            why = "חסר רכיב של Windows בשם WebView2 Runtime. מתקינים אותו מהאתר של Microsoft ומפעילים את סיגי שוב." \
                if "WebView2" in str(e) else "סיגי לא הצליח לעלות. כדאי להפעיל את המחשב מחדש ולנסות שוב."
            ctypes.WinDLL("user32").MessageBoxW(None, ctypes.c_wchar_p(why), ctypes.c_wchar_p("Sigi"), 0x50030)
        os._exit(1)
    app.quit()


def selftest():
    """Build server: can the packaged program load and use everything? One OK/FAIL line each; 0 = all good."""
    from pathlib import Path
    out = Path(os.environ.get("SIGI_SELFTEST_OUT") or core.DATA_DIR / "selftest.txt")
    lines, now = [], ["start"]

    def write(result):
        out.write_text("\n".join([*lines, f"VERSION {VERSION}  FROZEN {core.FROZEN}  RESULT {result}"]), encoding="utf-8")

    def too_long():
        lines.append(f"FAIL {now[0]}: still running after 4 minutes")
        write("FAIL")
        os._exit(1)
    dog = threading.Timer(240, too_long)
    dog.daemon = True
    dog.start()

    def step(name, fn):
        now[0] = name
        try:
            note = fn()
            lines.append(f"OK   {name}" + (f" ({note})" if isinstance(note, str) and note else ""))
        except Exception as e:
            lines.append(f"FAIL {name}: {type(e).__name__}: {e}")

    def peaks():
        import wave
        import numpy as np
        from openwakeword.model import Model
        from sigi.ears import CHUNK
        m = Model(wakeword_models=[str(HERE / "assets" / "hey_sigi.onnx")], inference_framework="onnx")

        def peak(name):
            with wave.open(str(HERE / "assets" / name)) as w:
                x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            m.reset()
            return max(float(max(m.predict(x[i:i + CHUNK]).values())) for i in range(0, len(x) - CHUNK, CHUNK))
        yes, no = peak("test_call.wav"), peak("test_other.wav")
        assert yes >= 0.5 > no, (yes, no)
        return f"call {yes:.2f}, other speech {no:.2f}"

    def ears():
        e = Ears()
        try:
            assert e.ww and e.vad, "models missing"
            return "microphone found" if e.mic_ok else "no microphone here, fine"
        finally:
            e.close()

    def speaker_model():
        import numpy as np
        v = voice_id.embed(np.random.default_rng(1).normal(0, 3000, 32000).astype(np.int16))
        assert v is not None and v.shape == (256,) and abs(float(np.linalg.norm(v)) - 1) < 1e-3

    def config():
        real, was = core.CONFIG_FILE, dict(CFG)
        core.CONFIG_FILE = real.with_name("selftest.json")
        try:
            CFG.update(daily_cap=2.5, anthropic_api_key="test-key-123456")
            assert save_config(), "not saved"
            raw = core.CONFIG_FILE.read_text(encoding="utf-8")
            assert OS != "Windows" or "test-key-123456" not in raw, "the key is readable"
            core.load_config()
            assert CFG["daily_cap"] == 2.5 and CFG["anthropic_api_key"] == "test-key-123456", "came back different"
        finally:
            core.CONFIG_FILE.unlink(missing_ok=True)
            core.CONFIG_FILE = real
            CFG.update(was)
            core.load_config()

    def dpapi():
        locked = core.protect_secret("test-key-123")
        assert locked.startswith("dpapi:") and core.unprotect_secret(locked) == "test-key-123"

    def google():
        import speech_recognition as sr
        assert sr.AudioData(bytes(32000), 16000, 2).get_flac_data()

    def commands():
        for t in ("תפתח כרום", "תגביר", "היי סיגי, תפתח יוטיוב"):
            assert apps.instant(t), t
        for t in ("מה השעה", "תפתח כרום ותחפש טיסות לרומא"):
            assert not apps.instant(t), t

    def page():
        import webview                                                          # noqa: F401
        assert "window.hud" in (HERE / "sigi" / "hud.html").read_text(encoding="utf-8")
        if OS == "Windows":
            import webview.platforms.winforms                                   # noqa: F401

    def look():
        from sigi.screen import screen
        pic = screen.picture()
        assert pic["type"] == "image", pic["type"]
        x, y = screen.at((100, 80))
        screen.act("mouse_move", {"coordinate": [100, 80]})
        with screen.pc.physical():
            px, py = screen.pc.cursor()
        assert abs(px - x) <= 2 and abs(py - y) <= 2, (px, py, x, y)
        return f"picture {len(pic['source']['data']) * 3 // 4096} KB"

    def uia():
        import uiautomation
        from sigi.screen import uia_call
        assert uia_call(lambda: bool(uiautomation.GetRootControl())), "no desktop"

    def draw():
        from sigi import overlay as o
        return str(o.selftest())

    modules = "numpy sounddevice speech_recognition webview anthropic httpx onnxruntime openwakeword PIL pystray".split()
    for mod in modules + (["comtypes", "uiautomation"] if OS == "Windows" else []):
        step(f"import {mod}", lambda m=mod: __import__(m) and None)
    step("brain", lambda: __import__("sigi.brain", fromlist=["Brain"]).Brain() and None)
    step("icon", lambda: (HERE / "assets" / "sigi.ico").read_bytes()[:4] and None)
    step("settings file", config)
    step("wake name", peaks)
    step("ears", ears)
    step("voice lock model", speaker_model)
    step("speech recognition", google)
    step("instant commands", commands)
    step("window page", page)
    if OS == "Windows":
        step("key encryption", dpapi)
        step("see and point at the screen", look)
        step("UI automation", uia)
        step("drawing on the screen", draw)
    dog.cancel()
    good = not any(line.startswith("FAIL") for line in lines)
    write("PASS" if good else "FAIL")
    return 0 if good else 1
