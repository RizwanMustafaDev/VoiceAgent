"""Huzaifa ke AAM (gair-niji) Roman Urdu jumle ko Microsoft ki Urdu awaaz ke liye Urdu likhai mein badalna.

Wajah (Qadam 20 ka tashkhees): ur-PK awaaz Roman Urdu par aksar "No audio" deti hai, lekin Urdu likhai par saaf
chalti hai. Har jumla Gemini se sirf EK dafa badla jata hai aur nateeja laptop par yaad (cache) rehta hai, is liye
baar baar aane wale jumle foran milte hain. Tezi ke liye: chhota timeout, aur Gemini na chale to 60 second tak
dobara koshish nahi (seedha Roman, phir tts ka purana raasta).

Privacy: yahan SIRF wohi jumle aate hain jo tts.py ka aam (Microsoft wala) raasta bolta hai; niji jumle
(sensitive / looks_private) kabhi nahi. Cache Huzaifa ke project folder se BAHAR (%LOCALAPPDATA%\\Huzaifa) rehta
hai, taake GitHub par na jaye. Import par koi network ya file nahi (cache pehli zaroorat par parhi jati hai).
Dependency: config, gemini_client.
"""

import json
import os
import re
import threading
import time
from pathlib import Path

from huzaifa.config import CONFIG
from huzaifa.gemini_client import ask_text, gemini_key, online_ai_blocked

CACHE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Huzaifa"
TEXT_CACHE_FILE = CACHE_DIR / "urdu_text_cache.json"
ENABLED = CONFIG.get("tts_urdu_script", True) is not False
MODEL = str(CONFIG.get("gemini_model") or "gemini-3.5-flash-lite")
TIMEOUT = 4             # is se zyada intezar nahi: Roman hi bol do
FAIL_PAUSE = 60         # Gemini na chale to itne second dobara koshish nahi
MAX_CHARS = 300         # is se lamba jumla nahi badla jata
MAX_ENTRIES = 1000

_SYSTEM = ("You convert short Roman Urdu (Urdu written in Latin letters, it may contain English words) into natural "
           "Urdu script for a text-to-speech voice. Write English words and brand names (WhatsApp, YouTube, Chrome, "
           "laptop) phonetically in Urdu script. Keep numbers as digits. Do not translate the meaning, do not add or "
           "remove anything, no quotes. Reply with ONLY the Urdu text.")
_URDU = re.compile(r"[؀-ۿ]")
_LATIN = re.compile(r"[A-Za-z]")

_lock = threading.Lock()   # cache ko speaking thread aur prewarm thread dono chhoote hain
_cache = None
_fail_until = 0.0
_oneoff = {}               # sawal ke jawab ki Urdu likhai: sirf memory mein (file mein nahi), chand aakhri
MAX_ONEOFF = 20


def _load():
    global _cache
    if _cache is None:
        try:
            data = json.loads(TEXT_CACHE_FILE.read_text(encoding="utf-8"))
            _cache = {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} \
                if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _save():
    """Atomic: pehle .tmp, phir os.replace. Na ho sake to chupchap (cache sirf tezi ke liye hai)."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = TEXT_CACHE_FILE.with_name(TEXT_CACHE_FILE.name + ".tmp")
        tmp.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, TEXT_CACHE_FILE)
    except OSError:
        pass


def remember(text: str, urdu: str):
    """Jawab ke saath aayi Urdu likhai yaad rakho (sirf memory, file mein nahi), taake to_urdu() ko dobara Gemini
    se na poochna pare. Ajeeb ho (Urdu harf nahi, bohat lambi) to chhor do."""
    if online_ai_blocked():  # M1: contacts dastyab nahi: online AI ka koi nateeja yaad nahi rakhte
        return
    text, urdu = (text or "").strip(), " ".join((urdu or "").split())
    if not text or not _URDU.search(urdu) or len(urdu) > 3 * len(text) + 20:
        return
    with _lock:
        _oneoff[text] = urdu
        while len(_oneoff) > MAX_ONEOFF:
            _oneoff.pop(next(iter(_oneoff)))


def to_urdu(text: str):
    """Roman jumle ki Urdu likhai, ya None (phir Roman hi istemal karein). Pehle laptop ka cache, phir Gemini."""
    global _fail_until
    if online_ai_blocked():  # M1: contacts dastyab nahi: Urdu likhai bhi nahi (cache bhi nahi, taake Edge na chale)
        return None
    text = (text or "").strip()
    if not ENABLED or not text or len(text) > MAX_CHARS or not _LATIN.search(text):
        return None
    with _lock:
        hit = _oneoff.get(text) or _load().get(text)
    if hit:
        return hit
    if time.monotonic() < _fail_until or not gemini_key():
        return None
    result, _reason = ask_text(MODEL, _SYSTEM, text, TIMEOUT)
    if result:
        result = " ".join(result.replace("‏", "").split()).strip().strip('"\'')
    # Sahi jawab: Urdu harf hon aur lambai ajeeb na ho (model ne kuch aur na likh diya ho)
    if not result or not _URDU.search(result) or len(result) > 3 * len(text) + 20:
        _fail_until = time.monotonic() + FAIL_PAUSE
        return None
    with _lock:
        cache = _load()
        cache[text] = result
        while len(cache) > MAX_ENTRIES:  # sab se purana (dict ki tarteeb) hatao
            cache.pop(next(iter(cache)))
        _save()
    return result
