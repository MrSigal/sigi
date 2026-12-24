# -*- coding: utf-8 -*-
"""Two things that must be exact and immediate, so no AI is asked: typing word for word what he dictates, and pressing
a button he names. Whatever needs thought goes to the brain.

handle(text)   do it now: None = not for here, the brain has to do it (add note() to his words); else what to show, "" = nothing
mine(text)     only judges, changes nothing
goes_on(text)  he dictates: a short pause doesn't mean that he finished
mode           dictation is on: every sentence belongs to handle(), before any other meaning, also "די" or "לא משנה"
stop(), warm() everything off; call warm() when he starts talking
A set screen.STOP stops this too, so whoever calls handle() after an old stop clears it first."""
import re
import threading
import time

from sigi import apps
from sigi.core import OS, log

mode = threading.Event()
ON = "מקליד כל מה שתגיד. לסיום: סיימתי להקליד"

_ours = 0                               # the last input that came from here
_typed = []                             # what was typed here, newest last: [window, text, when]
_pending = None                         # a risky press that waits for his "כן": (what to do, when)
_note = ""                              # for the brain, when it has to take over
YES = re.compile(r"(?:(?:היי |הי )?סיגי[, ]*)?(?:כן|בטח|תמשיך|מאשר|קדימה|יאללה|אוקיי|בסדר|תלחץ)(?:[, ]+(?:כן|בטח|תמשיך|תלחץ|בבקשה|סיגי|קדימה))*")
ALIVE = 60


def _reset():
    global _pending, _note
    _pending, _note = None, ""


def stop():
    mode.clear()
    _reset()


def note():
    """What was already found out, for the brain ("" = nothing). It goes on from here, so no question of ours waits."""
    n = _note
    _reset()
    return n and f"\n[המערכת: {n}]"


# ---------------------------------------------------------------- understanding: what to type
_GAP = r"[\s,.:;!…–-]+"
_CALL = re.compile(rf"(?:(?:(?:היי|הי|אוקיי|אוקי|hey)\s+)?(?:סיגי|sigi)|טוב|אוקיי|אוקי|יאללה|יאלה|נו|אז|בבקשה|עכשיו|רגע){_GAP}", re.I)
_BY_NAME = re.compile(rf"(?:(?:היי|הי|hey)\s+)?(?:סיגי|sigi){_GAP}(?=\S)", re.I)
_ASKS = r"(?:(?:(?:האם )?(?:את |אתה )?(?:תוכלי?|יכולה?)|אפשר|אני (?:רוצה|צריכה?|מבקשת?)) (?:בבקשה )?(?:לי )?ש?(?=[תל]))?"
_TYPE = r"(?:תקליד[יו]?|הקלד|הקלידי|תכלידי?|להקליד)"
_HEAD = re.compile(rf"{_ASKS}{_TYPE}(?:{_GAP}(?:בבקשה|כאן|פה|לנו|לי(?! (?:אין|יש|זה|לא)(?!\S))))*(?:{_GAP}|$)")

_START = re.compile(rf"{_ASKS}(?:(?:ת?תחילי?|התחילי?|להתחיל|התחל) (?:להקליד|להכתיב|הקלדה|הכתבה)|להכתיב(?: לך)?|"
                    rf"(?:(?:תפעילי?|הפעל|תעברי?|תעבור|עבור|תיכנסי?) (?:את |ל)?)?ה?מצב ה?(?:הקלדה|הכתבה)|"
                    rf"{_TYPE}(?: כאן| פה)? (?:את )?(?:כל )?מה שאני (?:אומרת?|אגיד|מדברת?|מכתיבה?))")
_DONE = (r"(?:סיימתי|גמרתי|תפסיקי?|הפסק|תעצרי|תעצור|עצור|די) (?:כבר )?(?:להקליד|להכתיב|עם ההקלדה|את ההקלדה|הקלדה|את ההכתבה)|"
         r"(?:סוף|סיום) (?:ה?הקלדה|ה?הכתבה)|(?:צא|תצא|לצאת) ממצב ה?(?:הקלדה|הכתבה)")
_END = re.compile(rf"(?:זהו )?(?:{_DONE}|סיימתי|עצור|תעצור|עצרי|תעצרי|סטופ|stop)(?: תודה)?")
_END_AFTER = re.compile(rf"{_GAP}(?:{_DONE})[\s.,!]*$")

# "type the word X": X itself. Any other "type the ..." is something he describes, so it has to be thought about
_THE_WORDS = re.compile(r"(?:(?:את )?(?:ה(?:מילה|מילים|משפט|אות|אותיות)|ה(?:טקסט|מספר|מספרים) ה(?:בא|באים))(?: ה(?:באה|בא|באות|באים))?|מילה במילה)"
                        + _GAP + r"(?!ש(?:כתוב|אמר|אני|יש|מופיע|ראי|העתק|על|ב)|שלי?(?!\S)|מה(?!\S)|ה(?:ראשו|אחרו|זה|זאת|הזה|הזאת))")
_PLACES = ("גוגל|יוטיוב|חיפוש|שורת|שורה|שדה|תיבה|תיבת|וואטסאפ|ווטסאפ|מייל|צ'אט|צאט|דפדפן|קובץ|מסמך|חלון|טופס|כותרת|נושא|תא|"
           "טבלה|אתר|עמוד|דף|מקום|הודעה")
_THINK = re.compile(
    # something to compose or look up, not the words themselves
    r"(?:הודע[הת]|(?:אי)?מייל|מכתב|תשוב[הת]|סיכום|תגוב[הת]|פוסט|משהו|ברכ[הת]|סיפור|טקסט|קוד|רשימ[הת]|תרגום|בדיחה|פסק[הת]|מאמר|חיבור|"
    r"נאום|פתק|תזכורת|הזמנה|כתובת|סיסמ[האת]|תיאור|כותרת|משפט|נוסח|פונקציה|נוסחה|תאריך|שיר|אימוג'י|סמיילי|אותו|אותה|"
    r"את ה\S+|את (?:זה|זאת|מה|כל|אותו|אותה|שם|מספר|כתובת|סיסמ\S+)|(?:זה|זאת)(?=$| שוב)|שוב|עוד פעם|"
    r"מה ש(?!לומ|לו|לך|לי|ם)\S+|\d+ פעמים|פעמיים|"
    rf"ב?תוך ה?\S+|בה?(?:{_PLACES})|"
    r"ל(?:ו|ה|הם|הן|אמא|אבא|אחי|אחותי|סבתא|סבא|אשתי|בעלי)|"
    r"ש(?:אני|אתה|את|הוא|היא|אנחנו|הם|הן|לא|יש|אין|זה|כבר|כל))(?=$|[\s,.:!?])"
    r"|ל(?!א |מה |ילה |כן |פעמים |התראות |ך |כם |י |פני |קראת |גבי |פי |חיים |עולם |פחות |יד |אט )\S+ ש(?!לום|ל |לי|ם |בת|וב|ש |מח|נה|בוע|עה)\S+"
    # a second order, a place, or a language, further on
    r"|.*\sו(?:אז |אחרי זה |אחר כך )?(?:ת?שלחי?|ת?לח(?:ץ|צי)|תעש[הי]|תחפשי?|ת?שמור|תשמרי|תמחקי?|תסגו?רי?|תפתחי?|תעבו?רי?|תיכנסי?|תדפיסי?|"
    r"תעתיקי?|תדביקי?|תסמ(?:ן|ני))(?!\S)"
    r"|.*\sב(?:שדה|תיבה|תיבת|שורת|חיפוש|טופס|חלון)(?: \S+){1,4}$|.*\sב(?:אנגלית|עברית|ערבית|רוסית|ספרדית|צרפתית)$")
_AND_ENTER = re.compile(r"\s+ו(?:אז )?(?:ת?לח(?:ץ|צי)|תעש[הי]) (?:על )?(?:אנטר|enter)$", re.I)

_MARKS = {"נקודה": ".", "פסיק": ",", "סימן שאלה": "?", "סימן קריאה": "!", "נקודתיים": ":", "שורה חדשה": "\n", "אנטר": "\r", "enter": "\r", "רווח": " "}
_OWNS = {"יש", "אין", "עוד", "זו", "זאת", "זה", "כל", "על", "של", "את", "בלי", "עם", "ועם", "איזה", "איזו", "אותה", "אותו", "באותה", "מילה", "המילה",
         "רק", "שתי", "שום", "כמו", "או", "סימן", "הסימן", "אחת", "אחרי", "לפני", "שים", "שימי", "תשים", "תשימי", "לשים", "תוסיף", "תוסיפי", "להוסיף",
         "הוסף", "צריך", "חסר", "חסרה", "בתור", "בין", "עד", "מתחת", "פתח", "תפתח", "הייתה", "היה", "היא", "הוא", "קיבלתי", "קיבלנו"}
_GOES_ON = {"אחד", "אחת", "אחרת", "כפול", "כפולה", "גדול", "גדולה", "קטן", "קטנה", "מיותר", "מיותרת", "על", "לגבי", "של", "בסוף", "בין", "אחרי", "לפני", "מעל",
            "מאוד", "עם", "בטבלה", "באקסל", "בקובץ", "בקוד", "במסמך", "בטקסט", "או", "למחשבה"}
_NEW = {"אתה", "את", "זה", "מה", "לה", "איפה", "למה", "כמה", "תודה", "עכשיו", "באמת", "היא"}


def _bare(token):
    return token.strip(" ,.!?:;\"'״“”…").lower()


def written(raw):
    """His words -> what to press: [("text", ...), ("key", ...)]. Spoken punctuation becomes signs only where it can't
    be a word of the sentence ("נקודה חשובה" stays as it is)."""
    tokens, items, i = raw.split(), [], 0
    while i < len(tokens):
        two = " ".join(map(_bare, tokens[i:i + 2]))
        n = 2 if two in _MARKS else 1 if _bare(tokens[i]) in _MARKS else 0
        items.append((_MARKS[two if n == 2 else _bare(tokens[i])] if n else "", tokens[i:i + (n or 1)]))
        i += n or 1
    alone = all(sign for sign, _ in items)              # only signs: that is all he wants
    is_sign = [False] * len(items)

    def judge(k, sure):
        sign = items[k][0]
        if alone:
            return True
        after = items[k + 1] if k + 1 < len(items) else None
        ends = after is None or is_sign[k + 1]
        before = [] if k and is_sign[k - 1] else [_bare(items[j][1][-1]) for j in range(max(0, k - 2), k)]
        follows = k and items[k - 1][0]                 # a sign right after a sign
        if sign == " " or sign == "\r" and not ends:
            return False
        if not follows and (not before and sign != "\n" or before and before[-1] in _OWNS
                            or len(before) == 2 and before[0] in ("יש", "אין", "היה", "הייתה") and before[1].startswith("ל")
                            or sign == ":" and before[-1].endswith("ים")):
            return False
        if ends:
            return True
        word = _bare(after[1][0])
        if word in _GOES_ON:
            return False
        if sign == ".":                                 # the one that is so often a word: only if he clearly dictates signs
            return sure and (word in _NEW or not re.search(r"^(?!נת|נר|ת|א).*[הת]$|^ש", word))
        return True
    for sure in (False, True):
        for k in reversed(range(len(items))):
            if items[k][0] and not is_sign[k]:
                is_sign[k] = judge(k, sure and any(is_sign))
    if not any(is_sign):
        body = raw.rstrip("\n")
        return [("text", body)] if body.strip() else []
    ops, line = [], ""
    for (sign, words), yes in zip(items, is_sign):
        if yes and sign in "\n\r":
            if line:
                ops.append(("text", line))
            # Shift+Enter: a new line also in a chat, where Enter alone would send
            ops.append(("key", "shift+Return" if sign == "\n" else "Return"))
            line = ""
        elif yes:
            line += sign
        else:
            line += (" " if line and not line.endswith(" ") else "") + " ".join(words)
    return ops + ([("text", line)] if line else [])


def _after_verb(text):
    """The words after "תקליד", exactly as he said them; None when he said no such verb."""
    s = re.sub(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text or "").strip()
    while m := _CALL.match(s):
        s = s[m.end():]
    m = _HEAD.match(s)
    return s[m.end():].strip(" \t") if m else None


def typing(text):
    """None = not an order to type word for word; [] = he only said "תקליד"; otherwise what to press."""
    s = _after_verb(text)
    if not s:
        return s if s is None else []
    if m := _THE_WORDS.match(s):
        s = s[m.end():]
    else:
        if m := _AND_ENTER.search(s):
            s = s[:m.start()] + " אנטר"
        first = s.split()[0]
        if _THINK.match(s) or first[0] == "ב" and apps.known(first[1:]):
            return None
    if len(s) > 2 and s[0] + s[-1] in ('""', "״״", "“”", "''"):
        s = s[1:-1]
    return written(s) or None


# ---------------------------------------------------------------- understanding: erase, press
_ERASE = re.compile(r"(?:ת?מחקי?|תמחוק|למחוק)(?: לי)? (?:(?P<last>(?:את )?(?:זה|זאת|מה ש(?:כתבת|הקלדת)|ה?משפט(?: ה?אחרון)?))|"
                    r"(?P<word>(?:את )?ה?מילה(?: ה?אחרונה)?)|(?P<all>(?:את )?ה?כו?ל(?: הטקסט| מה ש(?:כתבת|הקלדת))?))")
_PRESS = r"(?:ת?לח(?:ץ|צי)|ללחוץ|תקליקי?|הקלק|הקליקי|תקישי?|הקש)"
_PICK = r"(?:ת?בחרי?|לבחור|ת?סמ(?:ן|ני)|לסמן)"
_NAMED = re.compile(rf"(?:(?P<press>{_PRESS})(?: לי| רגע| בבקשה| עכשיו)*(?: על| את)?|(?P<pick>{_PICK})(?: בבקשה)?(?: על| את)?) (?P<name>.+)")
_KIND = re.compile(r"ב?ה?(?P<kind>כפתור|קישור|לינק|לשונית|טאב|כרטיסי?יה|אפשרות|תיבה|תיבת ה?סימון|תפריט|אייקון|סמל)"
                   r"(?: של| עם הכיתוב| שכתוב(?: בו| עליו| עליה| בה)?| שנקרא(?:ת)?)? ")
_KEY = re.compile(r"(?:ה?מקש )?ה?(?P<key>אנטר|enter|רווח)", re.I)
_WHERE = re.compile(r"(?<!\S)(?:זה|זאת|פה|כאן|פעמיים|ימני|כפול|ליד|מתחת|מעל|מימין|משמאל|ה?ראשו[ןנ]ה?|ה?שנייה?|ה?שני|ה?שלישית?|ה?אחרו[ןנ]ה?|"
                    r"הזה|הזאת|אותו|אותה|איפה|היכן|צד|ש(?:רואים|מופיע|נמצא|כתוב)\S*)(?!\S)|^(?:לי|כל|איזה|מישהו|משהו)(?!\S)|"
                    r" ואז | ואחרי | ו?ת(?:שלחי?|כתו?בי?|קלידי?|לח(?:ץ|צי)|סגו?רי?|חפשי?|פתחי?|שמו?רי?|גידי?|עש[הי]|חזו?רי?|מלאי?)(?!\S)")
_VAGUE = re.compile(r"שם|למעלה|למטה|ה?כו?ל|ה?טקסט|כולם|ימינה|שמאלה|ה?עכבר|ה?מסך|ה?מקש(?: .*)?|"
                    r"ה(?:אדום|כחול|ירוק|צהוב|לבן|שחור|אדומה|כחולה|ירוקה)")
_NOT_CONTROLS = re.compile(r"ה?(?:טקסט|פסקה|מילה|משפט|שורה|שורות|עמודה|קבצים|תמונה|איזור|אזור|קטע)(?!\S)")


def pressing(text):
    """("key", chord) | ("press" or "pick", kind, names to look for) | None"""
    s = apps._clean(text, fill=False)
    m = _NAMED.fullmatch(s) if s and len(s) <= 70 else None
    if not m:
        return None
    pick, name = bool(m["pick"]), m["name"]
    if not pick and (k := _KEY.fullmatch(name)):
        return "key", "space" if k["key"] == "רווח" else "Return"
    kind = _KIND.match(name)
    names = [name[kind.end():], name] if kind else [name]
    if len(name.split()) > (5 if pick else 7) or _WHERE.search(name) or _VAGUE.fullmatch(names[0]) or pick and _NOT_CONTROLS.match(name):
        return None
    if pick and name.startswith("ב") and len(name) > 3 and not kind:
        names.append(name[1:])
    return "pick" if pick else "press", kind["kind"] if kind else "", names


def _order(text):
    """The function that does it, or None."""
    s = apps._clean(text, fill=False) if text else ""
    waits = _pending
    if waits and time.monotonic() - waits[1] < ALIVE:
        if YES.fullmatch((text or "").strip(" .,!?")):
            return waits[0]
        if re.fullmatch(r"(?:לא|לא לא|עזוב|לא צריך)(?: תודה)?", s or ""):
            return lambda: ""
    if not s:                                            # nothing, or he only asks how it is done
        return None
    if _START.fullmatch(s):
        return _start
    if m := _ERASE.fullmatch(s):
        return lambda: _erase(m.lastgroup)
    if re.fullmatch(r"ת?רדי? שורה", s):
        return lambda: _type([("key", "shift+Return")])
    ops = written(s)
    if all(op == "key" or not re.search(r"\w", what) for op, what in ops):       # only signs: "נקודה", "שורה חדשה"
        return lambda: _type(ops)
    said = typing(text)
    if said is not None:
        return (lambda: _type(said)) if said else _start
    if p := pressing(text):
        return (lambda: _type([p])) if p[0] == "key" else (lambda: _press(*p))
    return None


def mine(text):
    return mode.is_set() or _order(text) is not None


def goes_on(text):
    return mode.is_set() or _after_verb(text) is not None


def handle(text):
    if mode.is_set() and (m := _BY_NAME.match(text.strip())):      # "סיגי, ...": he speaks to Sigi, not to the page
        text = text.strip()[m.end():]
        mode.clear()
    if mode.is_set():
        return _sentence(text)
    do = _order(text)
    _reset()                                             # a "yes" counts only right after its question
    return _safely(do) if do else None


def _sentence(text):
    """In dictation mode: what isn't clearly an order is typed."""
    s = apps._clean(text, fill=False) or ""
    if m := _ERASE.fullmatch(s):
        out = _safely(lambda: _erase(m.lastgroup, sure=True))
    else:
        end = _END_AFTER.search(text)
        body = "" if _END.fullmatch(s) else text[:end.start()] if end else text
        ops = written(_after_verb(body) or body)
        out = _safely(lambda: _type(ops)) if ops else ""
        if end or not body:
            mode.clear()
            return out or "סיימתי להקליד."
    note()                                               # (nobody takes over here)
    return ON if out == "" else out or "לחץ על המקום שבו לכתוב, ותגיד שוב."


# ---------------------------------------------------------------- doing. Each returns what handle() returns
def _safely(do):
    from sigi.screen import Stopped
    try:
        return do()
    except Stopped:
        return ""
    except Exception as e:                               # (never what he said)
        log.warning("direct: %s", type(e).__name__)
        return None


def _start():
    mode.set()
    return ON


_uia = {}
KINDS = {50000: "כפתור", 50031: "כפתור", 50005: "קישור", 50011: "תפריט", 50019: "לשונית", 50002: "תיבת סימון", 50013: "אפשרות",
         50007: "פריט", 50024: "פריט", 50003: "רשימה", 50004: "שדה"}
WANTED = {"קישור": (50005,), "לינק": (50005,), "לשונית": (50019,), "טאב": (50019,), "כרטיסייה": (50019,), "כרטיסיה": (50019,), "תיבה": (50002, 50004),
          "כפתור": (50000, 50031)}


def _automation():
    """(IUIAutomation, its constants module); only on the UI Automation thread."""
    if _uia.get("thread") != threading.get_ident():
        import uiautomation
        c = uiautomation.uiautomation._AutomationClient.instance()
        i, cond = c.IUIAutomation, None
        for t in KINDS:
            one = i.CreatePropertyCondition(30003, t)
            cond = i.CreateOrCondition(cond, one) if cond else one
        cache, texts = i.CreateCacheRequest(), i.CreateCacheRequest()
        for p in (30005, 30003, 30001, 30010):          # name, kind, place, enabled
            cache.AddProperty(p)
        texts.AddProperty(30005)
        _uia.update(thread=threading.get_ident(), i=i, m=c.UIAutomationCore, cache=cache, texts=texts,
                    seen=i.CreateAndCondition(cond, i.CreatePropertyCondition(30022, False)))
    return _uia["i"], _uia["m"]


def _ask_windows(fn, timeout):
    """fn on the UI Automation thread; None when it takes too long."""
    from sigi import screen as s
    pool = s._uia_pool()
    if not s._pool_ready.is_set():
        pool.submit(int)                                 # its thread starts, and loads what it needs, with the first job
    if not s._pool_ready.wait(3):                        # still loading, right after the start
        return None
    try:
        return s.uia_call(fn, timeout, stoppable=True)
    except s.Stopped:
        raise
    except Exception as e:                               # also a timeout: that program doesn't answer
        log.info("direct: %s", type(e).__name__)
        return None


_warmed = [None, 0.0]


def warm():
    """While he is still talking: browsers describe their page only after somebody asked once, and that takes a moment."""
    if OS != "Windows":
        return
    from sigi import screen as s
    from sigi.ui import ui
    try:
        h = s.screen.pc.front()[0]
        if h == ui.hwnd():
            h = ui.prev
        if not h or _warmed[0] == h and time.monotonic() - _warmed[1] < 20:
            return
        _warmed[:] = h, time.monotonic()

        def touch():
            i, _ = _automation()
            i.GetFocusedElement()
            i.ElementFromHandle(h).FindFirst(4, i.CreatePropertyCondition(30003, 50004))
        s._uia_pool().submit(touch)
    except Exception as e:
        log.info("direct: %s", type(e).__name__)


# ------------------------------------------------ typing
class Field:
    """Where the keyboard is. kind: text | password | terminal | "" (nowhere to write)."""
    def __init__(self, kind="", before=None, chosen="", whole=None):
        self.kind, self.before, self.chosen, self.whole = kind, before, chosen, whole      # None = that program doesn't tell


def _plain(t):
    return (t or "").replace("\r\n", "\n").replace("\r", "\n").replace("\ufffc", "").replace("\u200b", "").replace("\xa0", " ")


def _mixed(t):
    """Hebrew with English or digits: browsers tell such a line in the order it looks, not in the order it was typed."""
    return bool(re.search(r"[א-ת]", t) and re.search(r"[A-Za-z0-9]", t))


def _last_input():
    """When Windows last got a key or a mouse move, his or ours."""
    if OS != "Windows":
        return 0
    import ctypes
    info = (ctypes.c_uint32 * 2)(8, 0)
    ctypes.windll.user32.GetLastInputInfo(info)
    return info[1]


def _after(f, t, sure=False):
    """Is the caret right after the text we typed last (t = its note)? sure: only when nothing could have moved it."""
    if _last_input() == _ours:                           # nothing happened since; the program itself may tell it a bit late
        return True
    typed, before = _plain(t[1])[-300:], f.before
    if before is None:
        near = f.whole is None or f.whole.endswith(typed)
        return near and not sure and time.monotonic() - t[2] < 60
    return before.endswith(typed)


def _text_at(e, m):
    """(element's text range, the selection) or (None, None)."""
    p = e.GetCurrentPattern(10014)
    if not p:
        return None, None
    p = p.QueryInterface(m.IUIAutomationTextPattern)
    sel = p.GetSelection()
    return p.DocumentRange, sel.GetElement(0) if sel and sel.Length else None


def _before(doc, sel, n):
    r = sel.Clone()
    r.MoveEndpointByRange(1, sel, 0)                     # ends where the caret is
    r.MoveEndpointByUnit(0, 0, -n)
    if r.CompareEndpoints(0, doc, 0) < 0:                # it went out of the field into the page
        r.MoveEndpointByRange(0, doc, 0)
    return r


def _look():
    i, m = _automation()
    e = i.GetFocusedElement()
    if not e:
        return Field()
    kind = e.CurrentControlType
    if e.CurrentIsPassword:
        return Field("password")
    if "xterm" in (e.CurrentClassName or ""):
        return Field("terminal")
    value, text, edits = (bool(e.GetCurrentPropertyValue(p)) for p in (30043, 30040, 30149))
    fixed = value and e.GetCurrentPropertyValue(30046) or "readonly=true" in (e.CurrentAriaProperties or "")
    good = kind == 50004 and (value or text) or edits or kind == 50003 and text or kind == 50030 and text and value
    if fixed or not good and (kind in KINDS or not _caret()):
        return Field()
    f = Field("text")
    try:
        if value:
            f.whole = _plain(e.GetCurrentPropertyValue(30045))
            if not f.whole:
                f.before = ""
        doc, sel = _text_at(e, m) if text else (None, None)
        if sel and f.before is None:
            f.chosen, f.before = _plain(sel.GetText(200)), _plain(_before(doc, sel, 300).GetText(400))
            if f.whole is None:
                f.whole = _plain(doc.GetText(4000))
    except Exception as x:
        log.info("field: %s", type(x).__name__)
    return f


def _caret():
    """Does the window in front have a blinking caret? (programs that tell Windows nothing else)"""
    import ctypes
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("flags", w.DWORD), ("active", w.HWND), ("focus", w.HWND), ("capture", w.HWND),
                    ("menu", w.HWND), ("move", w.HWND), ("caret", w.HWND), ("place", w.RECT)]
    u, info = ctypes.WinDLL("user32"), Info()
    info.size = ctypes.sizeof(info)
    return bool(u.GetGUIThreadInfo(0, ctypes.byref(info)) and info.caret)      # 0 = the thread in front


def _where():
    """(window, Field or None when it can't be known)"""
    from sigi import screen as s
    s.step_aside()
    s.wait(0.08 - (time.monotonic() - s.screen.acted))   # a click just before this moves the keyboard
    hwnd, _, cls = s.screen.pc.front()
    if cls in s.TERMINALS:
        return hwnd, Field("terminal")
    f = _ask_windows(_look, 1.5)
    while f and not f.kind and time.monotonic() - s.screen.acted < 0.5:
        s.wait(0.05)
        f = _ask_windows(_look, 1.5)
    return hwnd, f


_NO = {"password": "זה שדה של סיסמה. אותו תמלא אתה.", "terminal": "בחלון פקודות אני לא מקליד."}


def _type(ops):
    global _note, _ours
    from sigi.screen import STOP, Stopped, screen
    hwnd, f = _where()
    if f and f.kind in _NO:
        return _NO[f.kind]
    if not f or not f.kind:
        _note = "הסמן לא נמצא עכשיו בשדה כתיבה."
        if any(op == "text" and re.search(r"\w", what) for op, what in ops):
            _note += " מצא את השדה שהוא מתכוון אליו, לחץ עליו והקלד בדיוק את המילים שאמר אחרי הפועל, בלי להוסיף, לתקן או לענות."
        return None
    last, done = next((t for t in reversed(_typed) if t[0] == hwnd), None), ""
    try:
        for n, (op, what) in enumerate(ops):
            if STOP.is_set():
                raise Stopped()
            if op == "text":
                if not n and last and not f.chosen and re.match(r"[\w\"'(]", what) and not last[1][-1].isspace() and _after(f, last):
                    what = " " + what                    # goes on where the last sentence ended
                screen.act("type", {"text": what})
                done += what
            else:
                screen.act("key", {"text": what})
                done += " " if what == "space" else "\n"
    except RuntimeError as e:
        log.info("typing: refused")
        why = "password" if "password" in str(e) else "terminal" if "terminal" in str(e) or "command" in str(e) else ""
        return _NO[why] if why else "משהו השתבש באמצע ההקלדה." if done else None
    finally:
        _ours = _last_input()
        if done:
            _typed.append([hwnd, done, time.monotonic()])
            del _typed[:-20]
    return ""


def _erase(what, sure=False):
    """last = what was dictated last (or what he has marked), word, all. Only in a text field."""
    global _pending, _ours
    from sigi.screen import screen
    hwnd, f = _where()
    if not f or f.kind != "text":
        return None
    mine_ = [t for t in _typed if t[0] == hwnd]
    follows = bool(mine_) and _after(f, mine_[-1], sure=True)
    if what == "all":
        if f.whole == "" and not follows:
            return ""
        same = lambda t: sorted(_plain(t).replace("\n", "").replace(" ", ""))
        if not sure and (f.whole is None or all(same(f.whole) != same("".join(t[1] for t in mine_[k:])) for k in range(len(mine_)))):      # it isn't only what was dictated now
            _pending = (lambda: _erase("all", True)), time.monotonic()
            return "למחוק את כל הטקסט?"
        screen.act("key", {"text": "ctrl+a"})
        screen.act("key", {"text": "BackSpace"})
        _typed[:] = [t for t in _typed if t[0] != hwnd]
        return ""
    if f.chosen and what == "last":
        screen.act("key", {"text": "BackSpace"})
        return ""
    if what == "word":
        text = "".join(t[1] for t in mine_) if follows else None if _mixed(f.whole or "") else f.before
        if text is None:
            screen.act("key", {"text": "ctrl+BackSpace"})
            _typed[:] = [t for t in _typed if t[0] != hwnd]
            return ""
        gone = re.search(r"\S*\s*$", text)[0]
    else:
        if not follows:
            return None
        gone = mine_[-1][1]
    n = len(gone)
    if n:
        _back(gone)
        _ours = _last_input()
        while n and mine_:                               # keep the notes true
            t = mine_.pop()
            cut = min(n, len(t[1]))
            t[1], n = t[1][:-cut], n - cut
            if not t[1]:
                _typed.remove(t)
    return ""


def _back(gone):
    """Delete this text before the caret: mark it all at once if that program can, otherwise one by one."""
    from sigi.screen import screen
    n = len(gone)

    def mark():
        i, m = _automation()
        doc, sel = _text_at(i.GetFocusedElement(), m)
        if not sel:
            return False
        r = _before(doc, sel, n)
        want = r.GetText(-1)
        if sorted(_plain(want)) != sorted(_plain(gone)):
            return False
        r.Select()
        for _ in range(20):
            if _text_at(i.GetFocusedElement(), m)[1].GetText(-1) == want:
                return True
            time.sleep(0.01)
        return False
    if n > 4 and _ask_windows(mark, 0.5):
        n = 1
    while n > 0:
        screen.act("key", {"text": "BackSpace", "repeat": min(n, 100)})
        n -= 100


# ------------------------------------------------ pressing
SEARCH = 0.6                                             # seconds: longer than that, the brain with its picture is the better way
_SAME = [{apps._key(w) for w in row.split("|")} for row in (
    "שמור|שמירה|לשמור|save", "ביטול|בטל|לבטל|cancel", "אישור|אשר|ok|okay|אוקיי|אוקי", "סגור|סגירה|לסגור|close", "הבא|next",
    "חזור|חזרה|אחורה|הקודם|back|previous", "המשך|להמשיך|המשיכי|continue", "מחק|מחיקה|למחוק|delete", "שלח|שליחה|לשלוח|send|submit",
    "חיפוש|חפש|לחפש|search", "הגדרות|settings", "התחבר|התחברות|כניסה|היכנס|להתחבר|log in|login|sign in", "הירשם|הרשמה|להירשם|הרשם|sign up|register",
    "הורד|הורדה|להוריד|download", "עריכה|ערוך|לערוך|edit", "קובץ|file", "תצוגה|view", "עזרה|help", "רענן|רענון|refresh|reload", "הוסף|הוספה|להוסיף|add",
    "העתק|העתקה|להעתיק|copy", "הדבק|הדבקה|להדביק|paste", "הדפס|הדפסה|להדפיס|print", "כן|yes", "לא|no", "החל|apply", "סיום|סיים|finish|done",
    "דלג|דילוג|skip", "שתף|שיתוף|לשתף|share", "עיון|browse", "פתח|פתיחה|לפתוח|open", "חדש|new", "מזער|minimize", "הגדל|maximize")]
_OPPOSITE = re.compile(r"(?<![\w'])(?:לא|אל|בלי|ללא|ביטול|בטל|לבטל|הסר|don.t|do not|not|never|no|un\w+|cancel|remove|without)(?![\w'])", re.I)
RISKY = re.compile(r"(?<![א-ת])ו?ה?ל?(?:שלח|שלחי|שליחה|שליחת|שלוח|תשלום|שלם|שלמי|קנה|קני|קנייה|קניה|קנו|רכישה|רכוש|הזמן|הזמנה|הזמיני|הזמינו|הזמנת|קופה|"
                   r"מחק|מחקי|מחיקה|מחיקת|הסר|הסרה|הסרת|הירשם|הרשם|הירשמי|הירשמו|הרשמה|הצטרף|הצטרפות|פרסם|פרסום|פרסמי|העבר כסף|העברה|רוקן|פרמט|תרום|"
                   r"תרומה|מנוי|אפס|איפוס|צור חשבון|פתיחת חשבון)(?![א-ת])|"
                   r"\b(?:send|submit|pay\w*|buy|purchase|order|checkout|check out|delete|remove|erase|sign ?up|register|join|subscribe|unsubscribe|post|publish|tweet|"
                   r"reply|transfer|donate|empty|format|reset|uninstall|create (?:an |my )?account)\b", re.I)
_GENERIC = re.compile(r"(?:ok|okay|yes|continue|confirm|proceed|agree|accept|done|finish|apply|next|כן|אישור|אשר|אשרי|המשך|אוקיי|סיום|מאשרת?|בטוח|החל|הבא)(?: .*)?", re.I)


def _label(name):
    """What is written on it, without the shortcuts: "שמור (&S)\tCtrl+S"."""
    name = re.sub(r"\t.*|\((?:&?\w|(?:ctrl|alt|shift|f\d+)\b[^)]*)\)|\b(?:ctrl|alt|shift)\+\S+|\.{3}|…", " ", name or "", flags=re.I | re.S)
    return " ".join(name.replace("&", "").split())


def rate(wanted, name):
    """0..1: is the control called `name` what he meant?"""
    name = _label(name)
    a, b = apps._key(wanted), apps._key(name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if any(a in same and b in same for same in _SAME):
        return 0.97
    if re.findall(r"\d+", wanted) != re.findall(r"\d+", name) or bool(_OPPOSITE.search(wanted)) != bool(_OPPOSITE.search(name)):
        return 0.0                                       # "הרשמה" is not "ביטול הרשמה", nor is 12 almost 13
    if apps._key(re.split(r"[,.:;|\n]\s| [-–] ", name)[0]) == a:
        return 0.96                                      # "Colors, Accent color, transparency effects"
    if len(name.split()) > len(wanted.split()) + 4:
        return 0.0                                       # a whole mail in a list, say
    return apps._score(*(re.sub(r"(?<!\S)ה(?=\w{2})", "", x) for x in (wanted, name)))


def choose(rows, names, kinds=()):
    """rows: [(name, kind, (l, t, r, b), enabled, ...)] -> (the one he means or None, the ones that fit)."""
    rated = [(max(rate(n, row[0]) for n in names), row) for row in rows]
    top = max((s for s, _ in rated), default=0.0)
    if top < 0.74:
        return None, []
    fits = [r for s, r in rated if s == top] if top >= 0.97 else [r for s, r in rated if s >= min(top - 0.08, 0.84)]
    if len(fits) > 1 and kinds:
        fits = [r for r in fits if r[1] in kinds] or fits

    def inside(a, b):
        p, q = a[2], b[2]
        return apps._key(_label(a[0])) == apps._key(_label(b[0])) \
            and q[0] - 2 <= p[0] and q[1] - 2 <= p[1] and p[2] <= q[2] + 2 and p[3] <= q[3] + 2
    left = []                                            # a button within a list item of the same name is one thing
    for r in sorted(fits, key=lambda r: (r[2][2] - r[2][0]) * (r[2][3] - r[2][1])):
        if not any(inside(o, r) for o in left):
            left.append(r)
    return (left[0] if len(left) == 1 else None), left[:6]


def _layers(hwnd):
    """The window in front, and menus and lists of the same program that are open over it."""
    import ctypes
    from ctypes import wintypes as w
    from sigi.ui import ui
    u, out = ui.u32(), []

    def pid(h):
        p = w.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        return p.value
    his, h = pid(hwnd), u.GetWindow(hwnd, 0)             # 0 = the top one, 2 = the next below
    for _ in range(300):
        if not h or h == hwnd or len(out) >= 4:
            break
        if u.IsWindowVisible(h) and pid(h) == his:
            out.append(h)
        h = u.GetWindow(h, 2)
    return [*out, hwnd]


def _find(hwnd, names, kinds):
    """On the UI Automation thread: (control or None, all that fit, "" | "off" | "covered" | "on")."""
    from ctypes import wintypes as w
    i, m = _automation()
    began = time.monotonic()
    while True:
        total = 0
        for h in _layers(hwnd):                          # an open menu comes before what is under it
            rows = []
            found = i.ElementFromHandle(h).FindAllBuildCache(4, _uia["seen"], _uia["cache"])
            for n in range(found.Length):
                e = found.GetElement(n)
                b, name = e.CachedBoundingRectangle, e.CachedName
                if name and b.right - b.left > 3 and b.bottom - b.top > 3:
                    rows.append((name, e.CachedControlType, (b.left, b.top, b.right, b.bottom), bool(e.CachedIsEnabled), e))
            total += len(rows)
            one, fits = choose(rows, names, kinds)
            if fits:
                break
        if fits or total > 30 or time.monotonic() - began > 0.3:      # a page that nobody asked before is still empty: once more
            break
        time.sleep(0.1)
    if not one:
        return None, fits, ""
    if not one[3]:
        return one, fits, "off"
    e = i.ElementFromPoint(getattr(m, "tagPOINT", w.POINT)(*_middle(one)))
    for _ in range(8):                                   # is it really there, not under something else?
        if not e or i.CompareElements(e, one[4]):
            break
        e = i.ControlViewWalker.GetParentElement(e)
    if not e:
        return one, fits, "covered"
    if one[1] in (50002, 50013) and one[4].GetCurrentPropertyValue(30086 if one[1] == 50002 else 30079) == 1:
        return one, fits, "on"
    return one, fits, ""


def _middle(row):
    l, t, r, b = row[2]
    return (l + r) // 2, (t + b) // 2


def _dangerous(row):
    """Sends, pays, orders, deletes, signs up? An "OK" is asked about when the words around it speak of that."""
    if RISKY.search(_label(row[0])):
        return True
    if not _GENERIC.fullmatch(_label(row[0])):
        return False

    def around():
        i, _ = _automation()
        e, top = row[4], i.GetRootElement()
        for _ in range(4):
            up = i.ControlViewWalker.GetParentElement(e)
            if not up or up.CurrentControlType == 50030 or i.CompareElements(up, top):
                break
            e = up
            if e.CurrentControlType == 50032:            # the whole dialog
                break
        found = e.FindAllBuildCache(4, i.CreatePropertyCondition(30003, 50020), _uia["texts"])
        return " ".join([e.CurrentName or ""] + [found.GetElement(n).CachedName or "" for n in range(min(found.Length, 60))])
    words = _ask_windows(around, 0.3)
    return words is None or bool(RISKY.search(words))


def _in_picture(x, y):
    """Where that point will be in the picture the brain gets next (see Screen.picture)."""
    import math
    from sigi.screen import screen
    l, t, r, b = screen.pc.monitor()
    k = min(1.0, screen.LONG_EDGE / max(r - l, b - t), math.sqrt(screen.PIXELS / ((r - l) * (b - t))))
    return round((x - l) * k), round((y - t) * k)


def _press(how, kind, names, agreed=None):
    """agreed: (label, window) he said yes to; then only exactly that one is pressed."""
    global _pending, _note
    from sigi import screen as s
    s.step_aside()
    with s.screen.pc.physical():
        hwnd = s.screen.pc.front()[0]

        def find():
            with s.screen.pc.physical():
                return _find(hwnd, names, WANTED.get(kind, ()))
        one, fits, state = (hwnd and _ask_windows(find, SEARCH + 0.05)) or (None, [], "")
        if agreed and (not one or (one[0], hwnd) != agreed):
            return "זה כבר לא על המסך."
        if not one or state == "covered":
            if fits:                                     # only places, no names: words from a page don't speak for the program
                _note = "במקומות האלה בתמונה יש פקדים שמתאימים לשם שהוא אמר: " + ", ".join(
                    "{} ({},{})".format(KINDS[r[1]], *_in_picture(*_middle(r))) for r in fits) + \
                    (". משהו מכסה אותו." if state == "covered" else ". בחר לפי התמונה את זה שהוא התכוון אליו.")
            return None
        if state == "off":
            return "אי אפשר ללחוץ על זה עכשיו."
        if state == "on" and how == "pick":
            return "זה כבר מסומן."
        if not agreed and _dangerous(one):
            _pending = (lambda: _press(how, kind, names, (one[0], hwnd))), time.monotonic()
            return f"ללחוץ על {_label(one[0])[:40]}?"
        _click(*_middle(one))
    return ""


def find(name):
    """For the brain: every control of the window in front that fits this name and can be clicked, as
    [(what is written on it, its kind, its middle on the screen)]."""
    from sigi import screen as s
    s.step_aside()
    with s.screen.pc.physical():
        hwnd = s.screen.pc.front()[0]

    def look():
        with s.screen.pc.physical():
            return _find(hwnd, [name], ())
    _, fits, state = (hwnd and _ask_windows(look, SEARCH + 0.05)) or (None, [], "")
    return [] if state == "covered" else [(_label(r[0]), KINDS.get(r[1], ""), _middle(r)) for r in fits if r[3]]


def scene():
    """For the quick mind: {"title", "field", "names"} of what he looks at now. A third of a second at the most; {} = not known."""
    if OS != "Windows":
        return {}
    from sigi import screen as s
    from sigi.ui import ui
    hwnd = s.screen.pc.front()[0]
    if hwnd == ui.hwnd():
        hwnd = ui.prev
    if not hwnd:
        return {}
    out = {"title": apps._describe(hwnd)["title"][:80]}

    def look():
        f = _look()
        if f.kind == "text":
            i, _ = _automation()
            e = i.GetFocusedElement()
            out["field"] = f"\"{' '.join((e.CurrentName or 'text field').split())[:60]}\", " + (
                "empty" if f.whole == "" or f.before == "" else f"the text before the cursor ends with: {' '.join(f.before.split())[-60:]}" if f.before else "has text")
        names, (_, _) = [], _automation()
        for h in _layers(hwnd):
            found = _uia["i"].ElementFromHandle(h).FindAllBuildCache(4, _uia["seen"], _uia["cache"])
            for n in range(min(found.Length, 400)):
                e = found.GetElement(n)
                name = _label(e.CachedName)
                if name and len(name) <= 50 and e.CachedIsEnabled and name not in names:
                    names.append(name)
        out["names"] = names[:90]
    pool = s._uia_pool()
    if s._pool_ready.is_set():
        try:
            pool.submit(look).result(0.35)               # (it may go on; only the answer is no longer waited for)
        except Exception as e:
            log.info("scene: %s", type(e).__name__)
    return dict(out)


def put(text):
    """Type his words, without a word like "type" before them. As handle(): None = there is no field."""
    if mode.is_set():
        return _sentence(text)
    _reset()
    return _safely(lambda: _type(written(text)))


def press(name):
    """Press exactly this one. As handle(): a question first when it sends, pays or deletes; None = the brain has to."""
    _reset()
    return _safely(lambda: _press("press", "", [name]))


def click(match):
    """match: one of find()."""
    from sigi import screen as s
    with s.screen.pc.physical():
        _click(*match[2])


def _click(x, y):
    """Through Screen.act like every other click, so its guards and the visible cursor are the same."""
    from sigi.overlay import overlay
    from sigi.screen import screen
    was = screen.view
    screen.view = (x - 50, y - 50, 1.0, 1.0, 100, 100)   # a "picture" in real pixels, just around the target
    try:
        screen.act("left_click", {"coordinate": [50, 50]})
    finally:
        screen.view = was
        t = threading.Timer(0.7, overlay.cursor_hide)
        t.daemon = True
        t.start()
