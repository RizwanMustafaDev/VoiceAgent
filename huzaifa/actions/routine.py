"""Subah ka khulasa (brief) aur routines.

Khulasa ("good morning", "aaj ka khulasa", ya din mein Huzaifa pehli dafa chale to khud):
  salaam + din, tareekh, waqt -> mausam (wttr.in, background mein, jab tak pehla jumla bol raha hai) -> agli namaz
  (bilkul offline hisaab, huzaifa/prayer.py) -> battery sirf kam ho to -> aaj ke baaqi reminders.
  Tezi: aam jumle khud Urdu likhai mein bante hain (Gemini se likhai badalne ka intezar nahi); interface mein Roman.
  Privacy: reminders ki tafseel SIRF offline Windows awaaz (sensitive=True); ginti aam. Jagah (latitude/longitude)
  sirf wttr.in ke jawab se, aur yaad %LOCALAPPDATA%\\Huzaifa\\state.json mein (project se bahar).

Routines (config.json "routines"): ek jumla -> kai kaam ek saath, jaise "kaam shuru karo" = VS Code + Chrome.
  Sirf manzoor shuda, bina haan/nahi wale kaam (apps sirf APP_COMMANDS ki list se). Qadam chupke se (awaaz nahi,
  sirf interface), aakhir mein ek jumla. ROKO se ruk jati hai.

Dependency sirf neeche ki taraf: common, config, prayer, reminders, tts, ui_server, actions.system.
Ye module jarvis.py ko import nahi karta: qadam chalane wala function (do) jarvis.py deta hai.
"""

import datetime
import json
import os
import re
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import requests

from huzaifa import cancel as _cancel  # Batch C: markazi ROKO (purane _stop ke saath; sirf standard library module)
from huzaifa import ui_server
from huzaifa.actions.system import APP_COMMANDS
from huzaifa.agent import views as _views
from huzaifa.common import PowerStatus
from huzaifa.common import normalize_text as _normalize  # Batch A: public helper (pehle local_commands._normalize)
from huzaifa.config import CONFIG
from huzaifa.prayer import next_prayer
from huzaifa.reminders import REMINDERS_LOCK, _load_reminders, _reminder_due_time
from huzaifa.tts import quiet, speak

STATE_FILE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Huzaifa" / "state.json"
WEATHER_TIMEOUT = 5
MAX_SPOKEN_REMINDERS = 3

# ----------------------------------------------------------------- chhota sa state (sirf laptop par)
_state_lock = threading.Lock()


def _load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _update_state(**values):
    with _state_lock:
        data = _load_state() | values
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, STATE_FILE)
        except OSError:
            pass


def brief_due_today() -> bool:
    """Shuru mein khud khulasa: config "auto_brief" (default haan) aur aaj abhi tak khulasa nahi hua."""
    if CONFIG.get("auto_brief", True) is False:
        return False
    return _load_state().get("last_brief") != datetime.date.today().isoformat()


# ----------------------------------------------------------------- alfaaz (Urdu awaaz, Roman interface)
_DAYS = [("پیر", "Peer"), ("منگل", "Mangal"), ("بدھ", "Budh"), ("جمعرات", "Jumeraat"), ("جمعہ", "Jumma"),
         ("ہفتہ", "Hafta"), ("اتوار", "Itwaar")]
_MONTHS = ["جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون", "جولائی", "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر"]
_PRAYERS = {"fajr": ("فجر", "Fajr"), "zuhr": ("ظہر", "Zuhr"), "asr": ("عصر", "Asr"), "maghrib": ("مغرب", "Maghrib"),
            "isha": ("عشاء", "Isha")}
# wttr.in ke angrezi alfaaz -> (Urdu, Roman). Jo na mile: sirf darja hararat (angrezi lafz Gemini se na badalwana pare)
_WEATHER_WORDS = [
    (("thunder",), ("گرج چمک", "garaj chamak")), (("snow", "sleet", "ice", "blizzard"), ("برف باری", "barf baari")),
    (("rain", "drizzle", "shower"), ("بارش", "baarish")), (("fog", "mist", "haze"), ("دھند", "dhund")),
    (("smoke",), ("سموگ", "smog")), (("dust", "sand"), ("گرد", "gard")),
    (("partly",), ("کچھ بادل", "kuch baadal")), (("cloud", "overcast"), ("بادل", "baadal")),
    (("sunny",), ("دھوپ", "dhoop")), (("clear",), ("آسمان صاف", "aasman saaf")),
]


def _period(hour: int):
    if 4 <= hour < 12:
        return "صبح", "subah"
    if 12 <= hour < 16:
        return "دوپہر", "dopahar"
    if 16 <= hour < 20:
        return "شام", "shaam"
    return "رات", "raat"


def _clock(t: datetime.datetime):
    """(Urdu, Roman): "صبح 9 بج کر 15 منٹ" / "subah 9 baj kar 15 minute"."""
    ur, ro = _period(t.hour)
    h = t.hour % 12 or 12
    if t.minute:
        return f"{ur} {h} بج کر {t.minute} منٹ", f"{ro} {h} baj kar {t.minute} minute"
    return f"{ur} {h} بجے", f"{ro} {h} baje"


def _weather_words(desc: str):
    low = desc.lower()
    for keys, words in _WEATHER_WORDS:
        if any(k in low for k in keys):
            return words
    return None


# ----------------------------------------------------------------- data
def _fetch_weather(box: dict):
    """Background thread: wttr.in (free, bina key). box mein nateeja; masla ho to khaali."""
    city = str(CONFIG.get("city") or "").strip()
    try:
        data = requests.get(f"https://wttr.in/{urllib.parse.quote(city)}?format=j1",
                            timeout=WEATHER_TIMEOUT).json()
        now, today = data["current_condition"][0], data["weather"][0]
        box["temp"] = int(now["temp_C"])
        box["max"], box["min"] = int(today["maxtempC"]), int(today["mintempC"])
        box["desc"] = now["weatherDesc"][0]["value"].strip()
        box["rain"] = max((int(h.get("chanceofrain", 0)) for h in today.get("hourly", [])), default=0)
        area = (data.get("nearest_area") or [{}])[0]
        lat, lon = float(area["latitude"]), float(area["longitude"])
        if -66 < lat < 66 and -180 <= lon <= 180:
            box["lat"], box["lon"] = lat, lon
    except Exception as e:  # internet nahi / jawab badla: khulasa mausam ke baghair
        box["error"] = str(e)[:120]


def _todays_reminders(now: datetime.datetime) -> list:
    with REMINDERS_LOCK:
        items = _load_reminders()
    out = []
    for item in items:
        when = _reminder_due_time(item)
        if when and when.date() == now.date() and when > now:
            out.append((when, str(item.get("text") or "")))
    return sorted(out)


def _low_battery():
    """(percent) sirf jab charger na laga ho aur battery 30% se kam; warna None."""
    import ctypes
    s = PowerStatus()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return None
    except Exception:
        return None
    if s.BatteryFlag == 128 or s.BatteryLifePercent == 255 or s.ACLineStatus == 1:
        return None
    return s.BatteryLifePercent if s.BatteryLifePercent < 30 else None


# ----------------------------------------------------------------- khulasa
def daily_brief(greet: bool = True):
    """Aaj ka khulasa. greet=True: "Assalam o Alaikum" se shuru (Huzaifa ke shuru mein GREETING ki jagah)."""
    _update_state(last_brief=datetime.date.today().isoformat())
    weather = {}
    fetch = threading.Thread(target=_fetch_weather, args=(weather,), daemon=True, name="brief-weather")
    fetch.start()  # pehla jumla bolte bolte mausam aa jaye

    now = datetime.datetime.now()
    day_ur, day_ro = _DAYS[now.weekday()]
    clock_ur, clock_ro = _clock(now)
    hello_ur = ("السلام علیکم! " + ("صبح بخیر! " if 4 <= now.hour < 12 else "")) if greet else ""
    hello_ro = ("Assalam o Alaikum! " + ("Subah bakhair! " if 4 <= now.hour < 12 else "")) if greet else ""
    first_ur = f"{hello_ur}آج {day_ur}، {now.day} {_MONTHS[now.month - 1]} ہے، اور ابھی {clock_ur} ہوئے ہیں۔"
    first_ro = f"{hello_ro}Aaj {day_ro}, {now.day} {now.strftime('%B')} hai, aur abhi {clock_ro} hue hain."
    lines_ro = [first_ro]
    speak(first_ur, show=False)

    fetch.join(max(0.0, WEATHER_TIMEOUT + 0.5 - (datetime.datetime.now() - now).total_seconds()))
    parts_ur, parts_ro = [], []
    if "temp" in weather:
        words = _weather_words(weather["desc"])
        sky_ur, sky_ro = (f"، {words[0]}", f", {words[1]}") if words else ("", "")
        parts_ur.append(f"موسم {weather['temp']} ڈگری{sky_ur}۔ آج زیادہ سے زیادہ {weather['max']} اور کم سے کم "
                        f"{weather['min']} ڈگری۔")
        parts_ro.append(f"Mausam {weather['temp']} degree{sky_ro}. Aaj zyada se zyada {weather['max']} aur kam se kam "
                        f"{weather['min']} degree.")
        if weather["rain"] >= 50 and not (words and words[1] == "baarish"):
            parts_ur.append("آج بارش کا امکان ہے۔")
            parts_ro.append("Aaj baarish ka imkaan hai.")
        if "lat" in weather:
            _update_state(lat=weather["lat"], lon=weather["lon"])
    else:
        print(f"(Khulasa: mausam nahi mila: {weather.get('error', 'waqt khatam')})")

    state = _load_state()
    lat, lon = weather.get("lat", state.get("lat")), weather.get("lon", state.get("lon"))
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        found = next_prayer(lat, lon)
        if found:
            name, at = found
            at_ur, at_ro = _clock(at)
            tomorrow = at.date() != now.date()
            parts_ur.append(f"اگلی نماز {'کل ' if tomorrow else ''}{_PRAYERS[name][0]}، تقریباً {at_ur}۔")
            parts_ro.append(f"Agli namaz {'kal ' if tomorrow else ''}{_PRAYERS[name][1]}, takreeban {at_ro}.")

    battery = _low_battery()
    if battery is not None:
        parts_ur.append(f"بیٹری {battery} فیصد رہ گئی ہے، چارجر لگا لیں۔")
        parts_ro.append(f"Battery {battery} percent reh gayi hai, charger laga lein.")

    reminders = _todays_reminders(now)
    if reminders:
        parts_ur.append(f"آج آپ کے {len(reminders)} ریمائنڈر باقی ہیں۔" if len(reminders) > 1
                        else "آج آپ کا ایک ریمائنڈر باقی ہے۔")
        parts_ro.append(f"Aaj aap ke {len(reminders)} reminder baaqi hain." if len(reminders) > 1
                        else "Aaj aap ka ek reminder baaqi hai.")
    else:
        parts_ur.append("آج کا دن اچھا گزرے!")
        parts_ro.append("Aap ka din acha guzre!")
    lines_ro.append(" ".join(parts_ro))
    detail = [f"{w.strftime('%I:%M %p').lstrip('0')}: {t}" for w, t in reminders]
    if detail:
        lines_ro.append("Reminders:\n" + "\n".join(f"• {d}" for d in detail))
    ui_server.message("hz", "\n".join(lines_ro))  # poori tafseel interface mein (sirf is laptop par)
    speak(" ".join(parts_ur), show=False)
    if detail:  # niji: sirf offline awaaz
        spoken = ". ".join(detail[:MAX_SPOKEN_REMINDERS])
        more = len(detail) - MAX_SPOKEN_REMINDERS
        speak(spoken + (f". Aur {more} interface mein." if more > 0 else "."), sensitive=True, show=False)


# ----------------------------------------------------------------- routines
# Har routine: {"phrases": [jumle], "steps": [plans]}. config.json mein na ho to ye do (user badal sakta hai).
DEFAULT_ROUTINES = {
    "kaam shuru": {"phrases": ["kaam shuru karo", "kaam shuru karte hain", "work mode", "office mode",
                               "کام شروع کرو", "کام شروع کرتے ہیں"],
                   "steps": [{"action": "open_app", "app": "vs code"}, {"action": "open_app", "app": "chrome"}]},
    "raat": {"phrases": ["good night", "shab bakhair", "sone ja raha hoon", "night mode", "شب بخیر",
                         "سونے جا رہا ہوں"],
             "steps": [{"action": "theme", "mode": "dark"}, {"action": "brightness", "mode": "set", "level": 30},
                       {"action": "volume", "mode": "set", "level": 20}]},
}
# Sirf ye kaam routine mein (koi haan/nahi wala nahi: message, call, band karna, shutdown, push, deploy kabhi nahi)
_LEGACY_QUIET_STEPS = {"open_app", "open_folder", "open_website", "volume", "brightness", "theme", "media", "window",
                       "settings", "youtube"}
_LEGACY_LOUD_STEPS = {"brief", "weather", "battery", "time"}  # khud maloomat bolte hain
# Batch B: Registry (routine="quiet"/"loud") se, sirf purani list ke barabar hone par; warna purani
_QUIET_STEPS = _views.routine_steps("quiet", _LEGACY_QUIET_STEPS)
_LOUD_STEPS = _views.routine_steps("loud", _LEGACY_LOUD_STEPS)
_STEP_PAUSE = 0.4  # apps khulne ko thora waqt
_stop = threading.Event()


def stop():
    _stop.set()


def _routines() -> dict:
    raw = CONFIG.get("routines")
    raw = raw if isinstance(raw, dict) else DEFAULT_ROUTINES
    out = {}
    for name, body in raw.items():
        if isinstance(name, str) and isinstance(body, dict) and isinstance(body.get("steps"), list):
            phrases = [p for p in body.get("phrases", []) if isinstance(p, str)]
            out[name.lower().strip()] = {"phrases": phrases, "steps": body["steps"]}
    return out


def _valid_step(step) -> bool:
    if not isinstance(step, dict):
        return False
    action = step.get("action")
    if action == "open_app":
        return str(step.get("app", "")).lower().strip() in APP_COMMANDS
    if action == "open_website":
        return isinstance(step.get("url"), str) and step["url"].startswith("https://")
    return action in _QUIET_STEPS | _LOUD_STEPS


_RUN_WORDS = r"(?:chalao|chala do|shuru karo|lagao|laga do|start karo|start|run|چلاؤ|شروع کرو|لگاؤ)"


def routine_plan(command: str):
    """Bina AI: command kisi routine ke jumle se POORI mile (ya "<naam> routine chalao") to plan, warna None."""
    text = _normalize(command)
    if not text:
        return None
    for name, body in _routines().items():
        if text in {_normalize(p) for p in body["phrases"]}:
            return {"action": "routine", "name": name}
    m = re.fullmatch(rf"(?:routine\s+)?(.+?)\s+(?:wali\s+|ki\s+|والی\s+)?(?:routine|روٹین)\s*{_RUN_WORDS}?|"
                     rf"(?:routine|روٹین)\s+(.+?)\s+{_RUN_WORDS}", text)
    if m:
        name = (m.group(1) or m.group(2) or "").strip()
        if name in _routines():
            return {"action": "routine", "name": name}
    return None


def _find(name: str):
    routines = _routines()
    key = _normalize(name or "") or ""
    if key in routines:
        return key, routines[key]
    for rname, body in routines.items():  # "kaam shuru wali" / "raat ki" jaise
        if rname in key or key and key in rname:
            return rname, body
    return None, None


def run_routine(name: str, do):
    """Routine ke qadam ek ek kar ke. do(plan) = jarvis.py ka kaam chalane wala function."""
    rname, body = _find(name)
    if not rname:
        names = ", ".join(_routines()) or "koi nahi"
        speak(f"Ye routine nahi mili. Meri routines: {names}.")
        return
    steps = body["steps"]
    if not steps:
        speak(f"{rname} routine mein abhi koi kaam nahi.")
        return
    _stop.clear()
    print(f"(Routine '{rname}': {len(steps)} qadam)")
    failed = skipped = 0
    for i, step in enumerate(steps, 1):
        if _stop.is_set() or _cancel.cancelled():  # Batch C: purana _stop ya markazi token
            _cancel.mark_stopped()
            speak("Routine rok di.")
            return
        if not _valid_step(step):
            skipped += 1
            print(f"(Routine '{rname}' qadam {i}: manzoor shuda kaam nahi, chhor diya: {str(step)[:80]})")
            continue
        try:
            if step["action"] == "open_website":
                webbrowser.open(step["url"])
            elif step["action"] in _LOUD_STEPS:
                do(dict(step))
            else:
                with quiet():  # "folder khol diya" jaisi baatein sirf interface mein: routine tez
                    do(dict(step))
        except Exception as e:
            failed += 1
            print(f"(Routine '{rname}' qadam {i} mein masla: {e})")
        if step["action"] in ("open_app", "open_website", "open_folder") and i < len(steps):
            time.sleep(_STEP_PAUSE)
    if failed or skipped:
        speak(f"Routine ho gayi, lekin {failed + skipped} kaam nahi chal sake. Tafseel interface mein hai.")
    elif not all(s.get("action") in _LOUD_STEPS for s in steps):
        speak("Routine poori ho gayi.")
