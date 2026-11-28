"""Reminders: reminders.json ka mehfooz load/save, bole gaye jumle se waqt nikalna, reminder add karna, aur
background thread (reminder_loop) jo har 15 second waqt aaye reminders bolta hai.

Import par koi kaam nahi: reminders.json import par nahi parhi jati, aur thread sirf jarvis.py ka main()
(single-instance check aur logging ke baad) shuru karta hai: threading.Thread(target=reminder_loop, ...).

Shared state (sab sirf yahin ek dafa bante hain):
- REMINDERS_LOCK: reminders.json ka parhna/likhna (add_reminder aur reminder thread) isi ek lock se.
- _corrupt_reminders_saved / _bad_reminders_warned: sirf isi module mein, sirf .add() se badalte hain (kabhi
  dobara assign nahi). Bahar se zaroorat ho to module ke zariye: `from huzaifa import reminders`.
- SPEAK_LOCK aur _CONFIRMING: naye nahi; huzaifa.tts wale wahi objects import hote hain (L-G: haan/nahi ke
  dauran reminder nahi bolta).

Dependency sirf neeche ki taraf: config, logsetup, tts. Koi Huzaifa module is file ko import nahi karta (sirf
jarvis.py), aur ye jarvis.py ko import nahi karta.
"""

import datetime
import json
import os
import re
import threading
import time
import traceback

from huzaifa.config import BASE
from huzaifa.logsetup import print_private, redact
from huzaifa.tts import SPEAK_LOCK, _CONFIRMING, _speak, speak

# ----------------------------------------------------------------- reminders
REMINDERS_FILE = BASE / "reminders.json"
REMINDERS_LOCK = threading.Lock()
_corrupt_reminders_saved = set()  # kharab reminders.json ki jo copy bana chuke (dobara na banayen)


def _load_reminders() -> list:
    """reminders.json parho. File kharab ho to us ki copy alag bacha lo (taake agla save purane
    reminders mita na de), warning do, aur khaali list se chalo."""
    if not REMINDERS_FILE.exists():
        return []
    try:
        raw = REMINDERS_FILE.read_text(encoding="utf-8")
    except OSError as e:
        print(f"(reminders.json parh nahi saka: {e})")
        return []
    try:
        items = json.loads(raw) if raw.strip() else []
        if not isinstance(items, list):
            raise ValueError("list nahi hai")
        return items
    except (json.JSONDecodeError, ValueError) as e:
        if raw in _corrupt_reminders_saved:  # isi kharab file ki copy pehle hi bana chuke
            return []
        backup = REMINDERS_FILE.with_name(f"reminders.kharab_{time.strftime('%Y%m%d_%H%M%S')}.json")
        try:
            backup.write_text(raw, encoding="utf-8")
            _corrupt_reminders_saved.add(raw)
            print(f"(reminders.json kharab hai ({e}). Purani file ki copy yahan bacha li: {backup.name})")
        except OSError as e2:
            # Copy na bani to khaali list mat do: warna agla save kharab (lekin shayad bachne wali) file mita dega
            print(f"(reminders.json kharab hai aur copy bhi nahi ban saki: {e2})")
            raise
        return []


def _save_reminders(items: list):
    """Pehle alag file mein likho, phir badlo: likhte waqt band ho jaye to bhi purani file sahi rahe."""
    tmp = REMINDERS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, REMINDERS_FILE)


def _reminder_due_time(item):
    """Ek reminder ka waqt. Entry ghalat ho (dict nahi, 'at' nahi, ghalat date) to None."""
    if not isinstance(item, dict):
        return None
    try:
        return datetime.datetime.fromisoformat(str(item["at"]))
    except (KeyError, ValueError, TypeError):
        return None


def reminder_time(plan: dict):
    """LLM ke 'minutes' / 'at' se asal waqt nikalo. '5 baje' kaha ho to agla 5 baje (subah ya shaam)."""
    now = datetime.datetime.now()
    minutes = plan.get("minutes")
    if minutes not in (None, "", 0, "0"):
        try:
            return now + datetime.timedelta(minutes=float(minutes))
        except (TypeError, ValueError):
            pass
    m = re.match(r"^\s*(\d{1,2})(?:[:.](\d{2}))?", str(plan.get("at") or ""))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if h > 23 or mi > 59:
        return None
    base = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    options = [base, base + datetime.timedelta(days=1)]
    if h < 12 and not plan.get("fixed"):  # subah/shaam nahi bataya: dono mein se jo pehle aaye
        options += [base + datetime.timedelta(hours=12)]
    return min(t for t in options if t > now)


NUMBER_WORDS = {
    "ek": 1, "aik": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "panch": 5, "paanch": 5, "chhe": 6, "che": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12, "pandrah": 15, "bees": 20,
    "pachees": 25, "tees": 30, "paintalees": 45, "pachaas": 50,
    "ایک": 1, "دو": 2, "تین": 3, "چار": 4, "پانچ": 5, "چھ": 6, "سات": 7, "آٹھ": 8, "نو": 9, "دس": 10,
    "گیارہ": 11, "بارہ": 12, "پندرہ": 15, "بیس": 20, "پچیس": 25, "تیس": 30, "پینتالیس": 45, "پچاس": 50,
}
_NUM = r"(?<!\w)(\d+(?:\.\d+)?|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")"


def _num(s: str) -> float:
    return NUMBER_WORDS.get(s) or float(s)


def parse_reminder_time(command: str) -> dict:
    """Bole gaye jumle se waqt khud nikalo (AI se zyada pakka). Kuch na mile to {}."""
    low = command.lower()
    fractions = [(r"aadh[ae]? ghant|آدھ[ےا]? گھنٹ", 30), (r"sawa ghant|سوا گھنٹ", 75),
                 (r"dedh ghant|ڈیڑھ گھنٹ", 90), (r"dhai ghant|ڈھائی گھنٹ", 150)]
    for pattern, minutes in fractions:
        if re.search(pattern, low):
            return {"minutes": minutes}
    m = re.search(_NUM + r"\s*(ghant|hour|گھنٹ)", low)
    if m:
        return {"minutes": _num(m.group(1)) * 60}
    m = re.search(_NUM + r"\s*(minute|mint|min\b|منٹ)", low)
    if m:
        return {"minutes": _num(m.group(1))}
    m = re.search(r"(\d{1,2})(?:[:.](\d{2}))?\s*(?:baj|بج)", low) or \
        re.search(_NUM + r"\s*(?:baj|بج)", low)
    if m:
        h = int(_num(m.group(1)))
        mi = int(m.group(2)) if m.lastindex and m.lastindex >= 2 and m.group(2) else 0
        evening = re.search(r"dopahar|dopehar|shaam|sham|raat|\bpm\b|دوپہر|شام|رات", low)
        morning = re.search(r"subah|subha|\bam\b|صبح", low)
        if evening and h < 12 and not (re.search(r"dopahar|dopehar|دوپہر", low) and h == 11):
            h += 12  # shaam 7 -> 19:00, dopahar 2 -> 14:00
        if h == 12 and (morning or re.search(r"raat|رات", low)):
            h = 0    # raat 12 baje -> 00:00
        return {"at": f"{h:02d}:{mi:02d}", "fixed": bool(evening or morning)}
    return {}


def add_reminder(plan: dict, command: str = ""):
    parsed = parse_reminder_time(command)
    if parsed:  # jumle se waqt mil gaya to AI ke andaze ki jagah wohi use karo
        plan = {k: v for k, v in plan.items() if k not in ("minutes", "at", "fixed")} | parsed
    when = reminder_time(plan)
    text = (plan.get("text") or "").strip() or "aap ne yaad dilane ko kaha tha"
    if not when:
        speak("Kis waqt yaad dilaun, ye samajh nahi aaya. Jaise kahen: 10 minute baad, ya 5 baje.")
        return
    with REMINDERS_LOCK:
        items = _load_reminders()
        items.append({"at": when.isoformat(timespec="seconds"), "text": text})
        _save_reminders(items)
    day = "" if when.date() == datetime.date.today() else "kal "
    speak(f"Theek hai, {day}{when.strftime('%I:%M %p').lstrip('0')} par yaad dila dunga: {text}", sensitive=True)


_bad_reminders_warned = set()  # ghalat entries jin ki warning de chuke (har 15 s dobara na likhen)


def _check_reminders():
    """Ek chakkar: jin reminders ka waqt aa gaya unhein bolo, phir file se hatao. Har reminder alag:
    ek mein masla ho to baaqi chalte rahein. Ghalat entry file mein waisi hi rehti hai (mitti nahi)."""
    now = datetime.datetime.now()
    with REMINDERS_LOCK:
        items = _load_reminders()
    due = []
    for item in items:
        when = _reminder_due_time(item)
        if when is None:
            key = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
            if key not in _bad_reminders_warned:
                _bad_reminders_warned.add(key)
                print_private(
                    f"(reminders.json mein ye entry samajh nahi aayi, isay chhor raha hoon, mita nahi raha: {key})",
                    f"(reminders.json mein ek entry samajh nahi aayi, chhor raha hoon, mita nahi raha: {redact(key)})")
            continue
        if when <= now:
            due.append(item)
    spoken = []  # sirf jo waqai bole gaye (ya bolne ki koshish hui), wohi file se hatenge
    for item in due:
        text = str(item.get("text") or "aap ne yaad dilane ko kaha tha")
        # Bolne ka lock pakar kar hi dekho ke haan/nahi to nahi chal raha: confirm() ka sawal bhi isi lock ke
        # baad bolta hai, is liye reminder ya to sawal se pehle khatam hota hai, ya haan/nahi tak rukta hai.
        with SPEAK_LOCK:
            if _CONFIRMING.is_set():
                print("(Haan/nahi chal raha hai, baaqi reminder thori der baad bolunga)")
                break
            try:
                _speak(f"Yaad dahani: {text}", sensitive=True)
            except Exception as e:  # bolne mein masla ho to bhi likh do, taake reminder chupchap na jaye
                print_private(f"(Reminder bola nahi ja saka: \"{text}\" — {e})",
                              f"(Reminder bola nahi ja saka: {redact(text)} — {e})")
        spoken.append(item)
    if spoken:
        # Bolne ke BAAD hatao (beech mein band ho jaye to agli dafa phir bolega, khoyega nahi).
        # File dobara parho, taake is dauran add hue reminders na mitein. Na bole gaye file mein rehte hain.
        with REMINDERS_LOCK:
            items = _load_reminders()
            rest = list(items)
            for item in spoken:
                if item in rest:
                    rest.remove(item)
            if len(rest) != len(items):
                _save_reminders(rest)


def reminder_loop():
    """Background mein har 15 second dekhta hai ke koi reminder ka waqt aa gaya ya nahi.
    Kisi bhi ghalti par thread band nahi hota: ghalti log mein, aur 15 s baad phir koshish."""
    while True:
        try:
            _check_reminders()
        except Exception as e:
            print(f"(Reminder check karne mein masla: {e})")
            traceback.print_exc()
        time.sleep(15)
