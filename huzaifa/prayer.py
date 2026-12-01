"""Namaz ke waqt: bilkul offline hisaab (koi internet ya API nahi), sirf jagah (latitude/longitude) aur tareekh se.

Tareeqa: PrayTimes.org wala mashhoor falkiyati hisaab. Pakistan ke liye Karachi tareeqa (Fajr aur Isha 18 degree)
aur Hanafi Asr (saya do guna). Masjid ke waqt se 1-3 minute ka farq ho sakta hai, is liye Huzaifa "takreeban"
kehta hai. Import par koi kaam nahi; dependency sirf standard library.
"""

import datetime
import math

FAJR_ANGLE = 18.0
ISHA_ANGLE = 18.0
ASR_FACTOR = 2      # Hanafi
SUN_ANGLE = 0.833   # tulu/ghuroob: sooraj ka kinara + hawa ka asar
NAMES = ("fajr", "sunrise", "zuhr", "asr", "maghrib", "isha")


def _sin(d): return math.sin(math.radians(d))
def _cos(d): return math.cos(math.radians(d))
def _tan(d): return math.tan(math.radians(d))
def _acos(x): return math.degrees(math.acos(max(-1.0, min(1.0, x))))
def _fix(a, b): return a - b * math.floor(a / b)


def _julian(day: datetime.date) -> float:
    y, m = day.year, day.month
    if m <= 2:
        y, m = y - 1, m + 12
    a = y // 100
    return math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + day.day + 2 - a + a // 4 - 1524.5


def _sun(jd: float):
    """Sooraj ka declination aur equation of time (ghante)."""
    d = jd - 2451545.0
    g = _fix(357.529 + 0.98560028 * d, 360)
    q = _fix(280.459 + 0.98564736 * d, 360)
    lon = _fix(q + 1.915 * _sin(g) + 0.020 * _sin(2 * g), 360)
    e = 23.439 - 0.00000036 * d
    ra = _fix(math.degrees(math.atan2(_cos(e) * _sin(lon), _cos(lon))) / 15, 24)
    eqt = q / 15 - ra
    decl = math.degrees(math.asin(_sin(e) * _sin(lon)))
    return decl, eqt


def prayer_times(day: datetime.date, lat: float, lon: float, tz_hours: float) -> dict:
    """{"fajr": datetime, ...} us din ke local waqt. Bohat shimal/junoob (waqt na ban sake) par woh naam nahi."""
    jd = _julian(day) - lon / (15 * 24)

    def noon(t):
        return _fix(12 - _sun(jd + t)[1], 24)

    def angle_time(angle, t, before_noon):
        decl = _sun(jd + t)[0]
        x = (-_sin(angle) - _sin(decl) * _sin(lat)) / (_cos(decl) * _cos(lat))
        if not -1 <= x <= 1:
            return None
        h = _acos(x) / 15
        return noon(t) + (-h if before_noon else h)

    def asr_time(t):
        decl = _sun(jd + t)[0]
        angle = -math.degrees(math.atan(1 / (ASR_FACTOR + _tan(abs(lat - decl)))))
        return angle_time(angle, t, False)

    raw = {
        "fajr": angle_time(FAJR_ANGLE, 5 / 24, True),
        "sunrise": angle_time(SUN_ANGLE, 6 / 24, True),
        "zuhr": noon(12 / 24),
        "asr": asr_time(13 / 24),
        "maghrib": angle_time(SUN_ANGLE, 18 / 24, False),
        "isha": angle_time(ISHA_ANGLE, 18 / 24, False),
    }
    start = datetime.datetime.combine(day, datetime.time())
    out = {}
    for name, hours in raw.items():
        if hours is None:
            continue
        hours = hours + tz_hours - lon / 15
        out[name] = start + datetime.timedelta(minutes=round(hours * 60))
    return out


def local_tz_hours() -> float:
    offset = datetime.datetime.now().astimezone().utcoffset()
    return offset.total_seconds() / 3600 if offset else 0.0


def next_prayer(lat: float, lon: float, now: datetime.datetime = None):
    """(naam, waqt) agli namaz ka (tulu-e-aaftab namaz nahi, is liye chhor diya). Isha ke baad kal ki Fajr."""
    now = now or datetime.datetime.now()
    tz = local_tz_hours()
    for day in (now.date(), now.date() + datetime.timedelta(days=1)):
        times = prayer_times(day, lat, lon, tz)
        for name in NAMES:
            if name != "sunrise" and name in times and times[name] > now:
                return name, times[name]
    return None
