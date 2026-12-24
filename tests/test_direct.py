"""Typing word for word and pressing by name: what is understood, and what is left to the brain."""
import pytest

from sigi import direct as D
from sigi import screen as S


@pytest.fixture(autouse=True)
def clean():
    D.stop()
    D._typed.clear()
    yield
    D.stop()


def T(*ops):
    return [("text", o) if o not in ("NL", "ENTER") else ("key", "shift+Return" if o == "NL" else "Return") for o in ops]


@pytest.mark.parametrize("text,want", [
    ("תקליד שלום מה שלומך", T("שלום מה שלומך")), ("תקלידי שלום", T("שלום")), ("הקלד שלום", T("שלום")), ("הקלידי שלום", T("שלום")),
    ("תקליד לי שלום", T("שלום")), ("תקליד כאן שלום לכולם", T("שלום לכולם")), ("תקליד פה בבקשה שלום", T("שלום")),
    ("היי סיגי, תקליד שלום", T("שלום")), ("סיגי תקליד: שלום, מה שלומך?", T("שלום, מה שלומך?")),
    ("אתה יכול להקליד לי בוקר טוב", T("בוקר טוב")), ("אני רוצה שתקליד בוקר טוב", T("בוקר טוב")),
    ("תקליד Hello World 123", T("Hello World 123")), ('תקליד "שלום"', T("שלום")),
    ("תקליד את המילה שלום", T("שלום")), ("תקליד את המילים אני אוהב אותך", T("אני אוהב אותך")), ("תקליד מילה במילה הודעה חשובה", T("הודעה חשובה")),
    # these look like orders but are the words themselves
    ("תקליד מה השעה", T("מה השעה")), ("תקליד לילה טוב", T("לילה טוב")), ("תקליד לא משנה", T("לא משנה")), ("תקליד ברכות ליום ההולדת", T("ברכות ליום ההולדת")),
    ("תקליד לי אין כוח", T("לי אין כוח")), ("תקליד תפתח את הדלת", T("תפתח את הדלת")), ("תקליד שלומי בא", T("שלומי בא")), ("תקליד עכשיו אני בא", T("עכשיו אני בא")),
    ("תקליד לא ידעתי שאתה בא", T("לא ידעתי שאתה בא")), ("תקליד מה שלומך", T("מה שלומך")), ("תקליד שם טוב", T("שם טוב")), ("תקליד אני מחכה ותודה", T("אני מחכה ותודה")),
    # spoken signs
    ("תקליד שלום מה שלומך סימן שאלה", T("שלום מה שלומך?")), ("תקליד שלום פסיק מה שלומך", T("שלום, מה שלומך")), ("תקליד אני בבית נקודה", T("אני בבית.")),
    ("תקליד איזה יופי סימן קריאה", T("איזה יופי!")), ("תקליד הרשימה נקודתיים חלב", T("הרשימה: חלב")),
    ("תקליד שלום אמא שורה חדשה אני בדרך", T("שלום אמא", "NL", "אני בדרך")), ("תקליד שלום נקודה שורה חדשה להתראות", T("שלום.", "NL", "להתראות")),
    ("תקליד שלום אנטר", T("שלום", "ENTER")), ("תקליד שלום ותלחץ אנטר", T("שלום", "ENTER")), ("תקליד נקודה", T(".")),
    ("תקליד אני בבית נקודה אתה בא סימן שאלה", T("אני בבית. אתה בא?")), ("תקליד הגעתי נקודה נתראה מחר נקודה", T("הגעתי. נתראה מחר.")),
    # words that only sound like signs
    ("תקליד נקודה חשובה", T("נקודה חשובה")), ("תקליד זאת נקודה חשובה מאוד", T("זאת נקודה חשובה מאוד")), ("תקליד יש לי נקודה", T("יש לי נקודה")),
    ("תקליד יש לי סימן שאלה על זה", T("יש לי סימן שאלה על זה")), ("תקליד עוד נקודה למחשבה", T("עוד נקודה למחשבה")), ("תקליד העלית נקודה מעניינת נקודה", T("העלית נקודה מעניינת.")),
    ("תקליד חסר פסיק", T("חסר פסיק")), ("תקליד הנקודה היא שאני צודק", T("הנקודה היא שאני צודק")), ("תקליד רווח של מיליון", T("רווח של מיליון")),
    ("תקליד תוסיף שורה חדשה בטבלה", T("תוסיף שורה חדשה בטבלה")), ("תקליד שינויים נקודתיים", T("שינויים נקודתיים")), ("תקליד לחצתי על אנטר", T("לחצתי על אנטר")),
    ("תקליד הנחה גדולה של 5 נקודות", T("הנחה גדולה של 5 נקודות")), ("תקליד היה רווח גדול", T("היה רווח גדול")),
])
def test_typing(text, want):
    assert D.typing(text) == want
    assert D.mine(text) and D.goes_on(text)


@pytest.mark.parametrize("text", [
    "", "שלום", "תודה", "כן", "לא", "מה כתוב פה", "תגביר", "תפתח כרום", "איך מקלידים בעברית", "הקלדתי שלום", "אל תקליד שלום", "לא להקליד", "הוא תקליד",
    # composing, looking up, finding a place
    "תכתוב הודעה לאמא שאני מאחר", "תכתוב שלום", "תקליד הודעה לאמא שאני מאחר", "תקליד מייל לבוס", "תקליד לאמא שאני מאחר", "תקליד לו שלום", "תקליד ליוסי שאני בדרך",
    "תקליד משהו מצחיק", "תקליד את השם שלי", "תקליד את הסיסמה שלי", "תקליד את המייל שלי", "תקליד בגוגל חתולים", "תקליד בשורת החיפוש חתולים", "תקליד ביוטיוב שירים",
    "תקליד שאני מאחר", "תקליד מה שכתוב בתמונה", "תקליד את זה שוב", "תקליד שלום בשדה של השם", "תקליד שלום ותשלח", "תקליד בוקר טוב באנגלית", "תקליד 5 פעמים שלום",
    "תקליד את המילה שכתובה למעלה", "תקליד את המשפט האחרון", "תקליד תשובה מנומסת", "תקליד רשימת קניות",
    # pressing
    "תלחץ", "תלחץ על זה", "תלחץ פה", "תלחץ על הכפתור הראשון", "תלחץ על הכפתור האדום", "תלחץ על שמור פעמיים", "תלחץ על שמור ואז תסגור", "תלחץ על שם משתמש ותקליד עידו",
    "תלחץ על הסרטון השני", "לחצתי על שמור", "אל תלחץ על שמור", "איפה לוחצים כדי לשמור", "תסמן לי איפה ההגדרות", "תסמן את הטקסט", "תסמן הכול", "תבחר לי סרט", "תסמן את השורה הזאת",
    "תלחץ על הכפתור ליד החיפוש", "תלחץ קליק ימני על הקובץ", "תלחץ על הכפתור למטה מימין", "לחץ דם גבוה זה מסוכן ומה עושים עם זה בעצם ביום יום",
    # erasing something else
    "תמחק את הקובץ", "תמחק את כל התמונות", "תמחק את המייל הזה", "תמחק", "נקודה חשובה", "שורה חדשה בטבלה", "רווח נקי", "פסיק מיותר", "עצור",
])
def test_not_for_here(text):
    assert not D.mine(text) and D.handle(text) is None


@pytest.mark.parametrize("text,want", [
    ("תלחץ על שמור", ("press", "", ["שמור"])), ("לחץ על הכפתור הרשמה", ("press", "כפתור", ["הרשמה", "הכפתור הרשמה"])),
    ("סיגי, תלחצי בבקשה על Save", ("press", "", ["save"])), ("תסמן את תזכור אותי", ("pick", "", ["תזכור אותי"])), ("תבחר חיפה", ("pick", "", ["חיפה"])),
    ("תלחץ על כפתור של שמור בשם", ("press", "כפתור", ["שמור בשם", "כפתור של שמור בשם"])), ("אפשר ללחוץ על המשך?", ("press", "", ["המשך"])),
    ("תלחץ על הבא", ("press", "", ["הבא"])), ("תלחץ על נסה שוב", ("press", "", ["נסה שוב"])), ("תלחץ על הלשונית תמונות", ("press", "לשונית", ["תמונות", "הלשונית תמונות"])),
    ("תלחץ אנטר", ("key", "Return")), ("תלחץ על רווח", ("key", "space")), ("תבחר באישור", ("pick", "", ["באישור", "אישור"])), ("תלחץ על קבל הכול", ("press", "", ["קבל הכול"])),
])
def test_pressing(text, want):
    assert D.pressing(text) == want and D.mine(text)


@pytest.mark.parametrize("wanted,name,fits", [
    ("שמור", "שמור", 1), ("שמור", "שמור (&S)\tCtrl+S", 1), ("שמור", "&Save", 1), ("הרשמה", "ההרשמה", 1), ("הירשם", "הרשם", 1), ("תזכור אותי", "תזכור אותי.", 1),
    ("הרשמה", "הרשמה לניוזלטר", 1), ("סייב", "Save", 1), ("ביטול", "Cancel", 1), ("bluetooth", "Bluetooth & devices", 1), ("בלוטות", "Bluetooth", 1), ("הבא", "Next", 1),
    ("colors", "Colors, Accent color, transparency effects, color theme", 1), ("הרשמה", "ביטול הרשמה", 0), ("save", "Don't save", 0), ("לשמור", "לא לשמור", 0), ("עמוד ראשי 12", "עמוד ראשי 13", 0), ("שמור", "שלח", 0), ("שמור", "שומר מסך", 0),
    ("שמור", "", 0), ("הרשמה", "הרשמה נפתחה אתמול בשעה שמונה בערב לכולם", 0), ("שלח", "שלך", 0),
])
def test_rate(wanted, name, fits):
    assert (D.rate(wanted, name) >= 0.74) == bool(fits)


def row(name, kind=50000, box=(0, 0, 50, 20), on=True):
    return name, kind, box, on


def test_choose():
    save, as_ = row("שמור"), row("שמור בשם", box=(100, 0, 150, 20))
    assert D.choose([save, as_], ["שמור"]) == (save, [save])
    assert D.choose([as_], ["שמור"])[0] == as_                                          # the only one with that word
    two = [row("עריכה"), row("עריכה", box=(100, 0, 150, 20))]
    one, fits = D.choose(two, ["עריכה"])
    assert one is None and len(fits) == 2
    outer, inner = row("תמונות", 50007, (0, 0, 200, 40)), row("תמונות", 50000, (10, 5, 60, 30))
    assert D.choose([outer, inner], ["תמונות"])[0] == inner
    twin = row("תמונות", 50005, (0, 0, 200, 40))
    assert D.choose([outer, twin], ["תמונות"])[0] in (outer, twin)
    tab = row("הורדות", 50019, (300, 0, 350, 20))
    assert D.choose([row("הורדות"), tab], ["הורדות"], (50019,))[0] == tab
    assert D.choose([save], ["משהו אחר"]) == (None, [])


@pytest.mark.parametrize("name,risky", [
    ("שלח", 1), ("הרשמה", 1), ("לתשלום", 1), ("מחק הודעה", 1), ("Send", 1), ("Sign up", 1), ("Place order", 1), ("הזמן עכשיו", 1), ("Delete", 1),
    ("שמור", 0), ("התחבר", 0), ("ביטול", 0), ("הבא", 0), ("Search", 0), ("משלוחים", 0), ("Settings", 0),
])
def test_risky(name, risky):
    assert bool(D.RISKY.search(name)) == bool(risky)


# ---------------------------------------------------------------- doing, with a text field in memory
class Pad:
    def __init__(self, monkeypatch, kind="text"):
        self.text, self.kind, self.did, self.tells = "", kind, [], True
        monkeypatch.setattr(D, "_where", lambda: (7, D.Field(self.kind, self.text if self.tells else None, "", self.text if self.tells else None)))
        monkeypatch.setattr(S.screen, "act", self.act)
        monkeypatch.setattr(D, "_ask_windows", lambda fn, t: None)

    def act(self, name, a):
        self.did.append((name, a["text"]))
        if name == "type":
            self.text += a["text"]
        elif a["text"] == "BackSpace":
            self.text = "" if self.did[-2][1] == "ctrl+a" else self.text[:len(self.text) - a.get("repeat", 1)]
        elif a["text"].endswith("Return"):
            self.text += "\n"
        elif a["text"] == "space":
            self.text += " "


@pytest.fixture
def pad(monkeypatch):
    return Pad(monkeypatch)


def test_type_and_erase(pad):
    assert D.handle("תקליד שלום מה שלומך") == "" and pad.text == "שלום מה שלומך"
    D.handle("פסיק")
    D.handle("תקליד אני בסדר")
    assert pad.text == "שלום מה שלומך, אני בסדר"
    D.handle("תמחק את המילה האחרונה")
    assert pad.text == "שלום מה שלומך, אני "
    D.handle("תקליד בבית")
    assert pad.text == "שלום מה שלומך, אני בבית"
    D.handle("תמחק את זה")
    assert pad.text == "שלום מה שלומך, אני "
    assert D.handle("תמחק הכול") == "" and pad.text == ""


def test_his_own_text_is_asked_about(pad):
    pad.text = "עבודה של שבוע"
    assert D.handle("תמחק את זה") is None and D.handle("תמחק הכול").endswith("?") and pad.text
    assert D.mine("כן") and D.handle("כן") == "" and pad.text == ""
    pad.text = "עוד"
    D.handle("תמחק הכול")
    D.handle("תקליד משפט")                                # goes to the brain: the question is off
    assert not D.mine("כן") and pad.text == "עוד"


def test_dictation(pad):
    assert D.handle("תתחיל להקליד") == D.ON and D.mode.is_set() and pad.text == ""
    for said in ("שלום אמא", "נקודה", "אני בדרך הביתה", "שורה חדשה", "תפתח את הדלת", "תודה", "לא משנה"):
        assert D.mine(said) and D.handle(said) == D.ON
    assert pad.text == "שלום אמא. אני בדרך הביתה\nתפתח את הדלת תודה לא משנה"
    D.handle("תמחק את זה")
    assert D.handle("להתראות סיימתי להקליד") == "סיימתי להקליד." and not D.mode.is_set()
    assert pad.text.endswith("הדלת תודה להתראות") and D.handle("שלום") is None
    D.handle("מצב הקלדה")
    D.handle("עצור")
    assert not D.mode.is_set()
    D.handle("תקליד")                                     # only the verb
    assert D.mode.is_set() and D.handle("סיגי, מה השעה") is None and not D.mode.is_set()


def test_a_line_in_two_languages(pad, monkeypatch):
    """Browsers tell such a line in another order."""
    monkeypatch.setattr(D, "_where", lambda: (7, D.Field("text", " ".join(reversed(pad.text.split())), "", pad.text)))
    D.handle("תקליד שלום Hello")
    D.handle("תקליד עולם גדול")
    assert pad.text == "שלום Hello עולם גדול"
    D.handle("תמחק את המילה האחרונה")
    D.handle("תמחק את זה")
    assert pad.text == "שלום Hello"


def test_a_program_that_tells_nothing(pad, monkeypatch):
    pad.tells = False
    D.handle("תקליד שלום")
    D.handle("תקליד עולם")
    assert pad.text == "שלום עולם"
    D.handle("תמחק את זה")
    assert pad.text == "שלום"
    monkeypatch.setattr(D, "_last_input", lambda: 5)      # he pressed something himself since
    assert D.handle("תמחק את זה") is None and pad.text == "שלום"


def test_nowhere_to_type(pad):
    pad.kind = ""
    assert D.handle("תקליד שלום") is None and not pad.did
    assert "שדה כתיבה" in D.note() and D.note() == ""
    D.handle("מצב הקלדה")
    assert "לחץ על המקום" in D.handle("שלום") and D.mode.is_set() and D.note() == ""


@pytest.mark.parametrize("kind", ["password", "terminal"])
def test_guards(pad, kind):
    pad.kind = kind
    assert D.handle("תקליד שלום") == D._NO[kind] and not pad.did


# ---------------------------------------------------------------- pressing
@pytest.fixture
def window(monkeypatch):
    import contextlib
    import types
    state = {"rows": [], "why": "", "clicks": []}
    pc = types.SimpleNamespace(physical=contextlib.nullcontext, front=lambda: (7, "", ""), monitor=lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(S.screen, "_pc", pc)
    monkeypatch.setattr(S, "step_aside", lambda: None)
    monkeypatch.setattr(D, "_ask_windows", lambda fn, t: fn())
    monkeypatch.setattr(D, "_find", lambda h, names, kinds: (*D.choose(state["rows"], names, kinds), state["why"]))
    monkeypatch.setattr(D, "_click", lambda x, y: state["clicks"].append((x, y)))
    return state


def test_press(window):
    window["rows"] = [row("שמור", box=(10, 10, 30, 20)), row("הרשמה", box=(50, 50, 70, 60))]
    assert D.handle("תלחץ על שמור") == "" and window["clicks"] == [(20, 15)]
    assert D.handle("לחץ על הכפתור הרשמה") == "ללחוץ על הרשמה?" and len(window["clicks"]) == 1
    assert D.handle("כן") == "" and window["clicks"][-1] == (60, 55)
    D.handle("תלחץ על הרשמה")
    assert D.handle("לא") == "" and not D.mine("כן") and len(window["clicks"]) == 2
    D.handle("תלחץ על הרשמה")
    window["rows"] = [row("הרשמה ותשלום")]
    assert "לא על המסך" in D.handle("כן") and len(window["clicks"]) == 2


def test_press_hands_over(window):
    window["rows"] = [row("עריכה <b>", box=(0, 0, 192, 108)), row("עריכה <b>", box=(960, 540, 1152, 648))]
    assert D.handle("תלחץ על עריכה") is None and not window["clicks"]
    n = D.note()
    x, y = D._in_picture(1056, 594)
    assert f"כפתור ({x},{y})" in n and "<b>" not in n
    window["rows"], window["why"] = [row("תזכור אותי", 50002)], "on"
    assert D.handle("תסמן את תזכור אותי") == "זה כבר מסומן."


def test_places_match_the_picture(window, monkeypatch):
    from PIL import Image
    S.screen._pc.capture = lambda box: Image.new("RGB", (box[2] - box[0], box[3] - box[1]))
    was = S.screen.view, S.screen.seen
    try:
        S.screen.picture()
        x, y = S.screen.at(D._in_picture(1500, 700))
        assert abs(x - 1500) <= 2 and abs(y - 700) <= 2
    finally:
        S.screen.view, S.screen.seen = was


def test_the_brain_finds_and_clicks_by_name(monkeypatch):
    import contextlib
    import types
    did = []
    pc = types.SimpleNamespace(physical=contextlib.nullcontext, front=lambda: (7,))
    monkeypatch.setattr(S, "screen", types.SimpleNamespace(pc=pc))
    monkeypatch.setattr(S, "step_aside", lambda: None)
    monkeypatch.setattr(D, "_ask_windows", lambda fn, timeout: fn())
    monkeypatch.setattr(D, "_find", lambda hwnd, names, kinds: (None, [("&Save", 50000, (10, 20, 30, 40), True), ("Save", 50000, (0, 0, 9, 9), False)], ""))
    monkeypatch.setattr(D, "_click", lambda x, y: did.append((x, y)))
    found = D.find("save")
    assert found == [("Save", "כפתור", (20, 30))]            # the grey one can't be clicked
    D.click(found[0])
    assert did == [(20, 30)]
