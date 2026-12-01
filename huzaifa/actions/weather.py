"""Mausam: wttr.in (free, bina key) se taaza haal. Interface mein professional "mausam card" (icon, darja, mehsoos,
zyada/kam, nami, hawa, baarish ka imkaan, tulu/ghuroob, agle ghante), awaaz mein chhota saaf jumla.

Shehar na bataya ho (aur config "city" khaali ho) to wttr.in IP se jagah ka andaza lagata hai: wo jagah awaaz mein nahi
boli jati ("Abhi ..."), sirf card par. Internet na ho to saaf paigham (koi crash nahi).
Dependency sirf neeche ki taraf: config, tts, ui_server. Ye module jarvis.py ko import nahi karta. Import par koi kaam nahi.
"""

import datetime
import urllib.parse

import requests

from huzaifa import ui_server
from huzaifa.config import CONFIG
from huzaifa.tts import speak

TIMEOUT = 15
HOURS_SHOWN = 5

# wttr.in (WWO) ke codes -> card ki qisam
_CODES = {
    "sunny": {113},
    "partly": {116},
    "cloudy": {119, 122},
    "smog": {146, 149},                        # haze / smoky haze (wttr ke naye codes)
    "fog": {143, 248, 260},
    "thunder": {200, 386, 389, 392, 395},
    "snow": {179, 182, 185, 227, 230, 281, 284, 311, 314, 317, 320, 323, 326, 329, 332, 335, 338, 350, 362, 365, 368,
             371, 374, 377},
    "rain": {176, 263, 266, 293, 296, 299, 302, 305, 308, 353, 356, 359},
}
_WORDS = (("smog", ("smoke", "smoky", "haze", "dust", "sand")), ("thunder", ("thunder",)),
          ("snow", ("snow", "sleet", "ice", "blizzard")), ("rain", ("rain", "drizzle", "shower")),
          ("fog", ("fog", "mist")), ("partly", ("partly",)), ("cloudy", ("cloud", "overcast")),
          ("sunny", ("sunny", "clear")))
# (Roman Urdu awaaz/card ke liye, angrezi chhota label)
LABELS = {"sunny": ("dhoop", "Sunny"), "clear": ("aasman saaf", "Clear"), "partly": ("kuch baadal", "Partly cloudy"),
          "cloudy": ("baadal", "Cloudy"), "smog": ("smog", "Smog / Haze"), "fog": ("dhund", "Fog"),
          "rain": ("baarish", "Rain"), "thunder": ("garaj chamak", "Thunderstorm"), "snow": ("barf baari", "Snow")}


def _kind(code, desc: str) -> str:
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    for kind, codes in _CODES.items():
        if code in codes:
            return kind
    low = (desc or "").lower()
    for kind, words in _WORDS:
        if any(w in low for w in words):
            return kind
    return "cloudy"


def _clock(text: str):
    """'06:52 AM' -> time, ya None."""
    try:
        return datetime.datetime.strptime(text.strip(), "%I:%M %p").time()
    except (AttributeError, ValueError):
        return None


def _short(t: datetime.time) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def _is_night(at: datetime.datetime, sunrise, sunset) -> bool:
    if not sunrise or not sunset:
        return not 6 <= at.hour < 18
    return not sunrise <= at.time() < sunset


def _hours(days: list, now: datetime.datetime) -> list:
    """Agle HOURS_SHOWN (3-3 ghante wale) waqt: [{time, temp, cond, night, rain}]."""
    out = []
    for offset, day in enumerate(days[:2]):
        date = now.date() + datetime.timedelta(days=offset)
        astro = (day.get("astronomy") or [{}])[0]
        rise, set_ = _clock(astro.get("sunrise", "")), _clock(astro.get("sunset", ""))
        for h in day.get("hourly") or []:
            try:
                hhmm = int(h.get("time", "0"))
                at = datetime.datetime.combine(date, datetime.time(hhmm // 100, hhmm % 100))
            except (TypeError, ValueError):
                continue
            if at <= now:
                continue
            night = _is_night(at, rise, set_)
            kind = _kind(h.get("weatherCode"), (h.get("weatherDesc") or [{}])[0].get("value", ""))
            out.append({"time": at.strftime("%I %p").lstrip("0"), "temp": int(h.get("tempC", 0)),
                        "cond": "clear" if kind == "sunny" and night else kind, "night": night,
                        "rain": int(h.get("chanceofrain", 0) or 0)})
            if len(out) >= HOURS_SHOWN:
                return out
    return out


def fetch(city: str = ""):
    """wttr.in se card ka data (dict). Internet/jawab ka masla: exception bahar."""
    city = (city or CONFIG.get("city", "") or "").strip()
    data = requests.get(f"https://wttr.in/{urllib.parse.quote(city)}?format=j1", timeout=TIMEOUT).json()
    now_c, days = data["current_condition"][0], data["weather"]
    today = days[0]
    astro = (today.get("astronomy") or [{}])[0]
    rise, set_ = _clock(astro.get("sunrise", "")), _clock(astro.get("sunset", ""))
    now = datetime.datetime.now()
    night = _is_night(now, rise, set_)
    desc = now_c["weatherDesc"][0]["value"].strip()
    kind = _kind(now_c.get("weatherCode"), desc)
    if kind == "sunny" and night:
        kind = "clear"
    area = (data.get("nearest_area") or [{}])[0]
    place = city.title() if city else ((area.get("areaName") or [{}])[0].get("value") or "Aap ki jagah")
    return {
        "kind": "weather", "city": place, "named": bool(city), "cond": kind, "night": night,
        "label": LABELS[kind][0].capitalize(), "label_en": LABELS[kind][1],
        "temp": int(now_c["temp_C"]), "feels": int(now_c.get("FeelsLikeC", now_c["temp_C"])),
        "max": int(today["maxtempC"]), "min": int(today["mintempC"]),
        "humidity": int(now_c.get("humidity", 0) or 0), "wind": int(now_c.get("windspeedKmph", 0) or 0),
        "rain": max((int(h.get("chanceofrain", 0) or 0) for h in today.get("hourly") or []), default=0),
        "sunrise": _short(rise) if rise else "", "sunset": _short(set_) if set_ else "",
        "hours": _hours(days, now), "updated": now.strftime("%I:%M %p").lstrip("0"),
    }


def sentence(card: dict) -> str:
    """Awaaz ka chhota jumla. Andaze wali jagah (shehar na bataya ho) awaaz mein nahi."""
    where = f"{card['city']} mein abhi" if card.get("named") else "Abhi"
    text = (f"{where} {card['temp']} degree hai, {LABELS[card['cond']][0]}. Aaj zyada se zyada {card['max']} aur kam se "
            f"kam {card['min']} degree.")
    if card["rain"] >= 50 and card["cond"] not in ("rain", "thunder"):
        text += " Aaj baarish ka imkaan hai."
    return text


def weather(city: str = ""):
    """action "weather": card interface mein, jumla awaaz mein."""
    try:
        card = fetch(city)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as e:
        print(f"(Mausam nahi mila: {type(e).__name__})")
        speak("Mausam ki maloomat abhi nahi mil saki. Internet check kar ke dobara poochiye.")
        return
    text = sentence(card)
    ui_server.message("hz", text, card=card)   # interface: card (jumla bhi saath, purane page ke liye)
    speak(text, show=False)                    # chat mein card pehle hi aa gaya
