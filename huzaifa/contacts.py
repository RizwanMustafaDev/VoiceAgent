"""Contacts ka data: CONTACTS dict, contacts.json ka mehfooz load/save, aur phone number nikalna/normalize.

Import par koi file nahi parhi jati: CONTACTS khaali {} banti hai, aur jarvis.py ka main() (single-instance
check aur logging ke baad) CONTACTS.update(load_contacts()) se bharta hai. CONTACTS ek hi dict hai jo jagah
par badalti hai (update / [..] = / del); ise kabhi nayi dict se dobara assign nahi karna.
User ke saath baat (haan/nahi, bolna) wale kaam (save_contact, delete_contact, spoken_number) yahan nahi.
"""

import difflib
import json
import os
import re
import time

from huzaifa.config import BASE
from huzaifa.textutil import URDU_DIGITS

# contacts.json main() mein (single-instance check ke baad) load_contacts() se bhara jata hai. Wohi dict
# rehti hai (update), taake baaqi code ka CONTACTS hamesha yahi ho.
CONTACTS = {}


def find_contact(name: str):
    name = (name or "").lower().strip()
    if name in CONTACTS:
        return name, CONTACTS[name]
    match = difflib.get_close_matches(name, CONTACTS.keys(), n=1, cutoff=0.5)
    if match:
        return match[0], CONTACTS[match[0]]
    return None, None


CONTACTS_FILE = BASE / "contacts.json"


def normalize_number(raw: str):
    """'0300 1234567' / '+92 300...' / '۰۳۰۰...' -> '923001234567' (WhatsApp wala tareeqa). Ghalat ho to None."""
    digits = re.sub(r"\D", "", (raw or "").translate(URDU_DIGITS))
    if digits.startswith("0092"):
        digits = digits[2:]
    elif digits.startswith("03") and len(digits) == 11:      # Pakistani mobile: 03xx xxxxxxx
        digits = "92" + digits[1:]
    elif digits.startswith("3") and len(digits) == 10:       # 300 1234567
        digits = "92" + digits
    elif digits.startswith("00"):                            # 00 se shuru: baahar ka number
        digits = digits[2:]
    return digits if 10 <= len(digits) <= 15 else None


# Digits ke guchhe: beech mein sirf space/dash/dot (zyada se zyada 2), shuru mein "+" ho sakta hai.
# ":" (waqt "5:30") ya koi lafz ("2 baje", "aur") beech mein aaye to naya guchha.
_NUMBER_RUN = re.compile(r"\+?\d+(?:[\s\-.]{1,2}\d+)*")


def _phone_from_digits(digits: str, international_ok: bool):
    """Sirf digits se mukammal phone number (normalize_number ke tareeqe se), warna None.
    Pakistani mobile hamesha; baaqi 10-15 digit number sirf jab international_ok (+ / 00 / ek hi saaf guchha)."""
    number = normalize_number(digits)
    if not number:
        return None
    if re.fullmatch(r"923\d{9}", number):  # 03xx..., 3xx..., 92..., 0092...
        return number
    if international_ok or digits.startswith("00"):
        return number
    return None


def extract_phone_numbers(text) -> set:
    """Jumle (Urdu/English digits) mein se phone number jaisi cheezein, normalize karke (alag alag).
    Saare digits jore nahi jate: har guchhe ke andar sirf saath saath wale hisse aazmaye jate hain."""
    found = set()
    plain = str(text or "").translate(URDU_DIGITS)
    for run in _NUMBER_RUN.finditer(plain):
        groups = re.findall(r"\d+", run.group())
        starts_plus = run.group().startswith("+")
        for i in range(len(groups)):
            for j in range(i + 1, len(groups) + 1):
                digits = "".join(groups[i:j])
                if len(digits) > 15:
                    break
                international_ok = (starts_plus and i == 0) or (j == i + 1)
                number = _phone_from_digits(digits, international_ok)
                if number:
                    found.add(number)
    return found


# Sirf isi module mein parha/likha jata hai (load_contacts likhta hai, save_contacts parhta hai). Kisi aur
# module ko is ki zaroorat ho to "from ... import _contacts_save_blocked" NAHI (purani copy milegi), balki
# module ke zariye: `from huzaifa import contacts` aur phir `contacts._contacts_save_blocked`.
_contacts_save_blocked = False  # kharab contacts.json ki copy na ban saki: original kabhi overwrite na ho


def load_contacts() -> dict:
    """contacts.json parho: {"naam": "number"} (number string ya poora number). File na ho to khaali.
    Kharab ho (JSON ghalat, dict nahi, ghalat qisam ki entry, UTF-8 ghalat) to original ko chhua nahi jata:
    us ki copy contacts.kharab_<waqt>.json mein, warning, aur khaali contacts. Copy bhi na bane to contacts
    ka save band (taake kharab lekin shayad bachne wali file kabhi na mite)."""
    global _contacts_save_blocked
    if not CONTACTS_FILE.exists():
        print("(contacts.json nahi mili, abhi koi contact nahi)")
        return {}
    try:
        raw = CONTACTS_FILE.read_bytes()
    except OSError as e:
        print(f"(contacts.json parh nahi saka: {e}. Hifazat ke liye contacts ka save band.)")
        _contacts_save_blocked = True
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("dict nahi hai")
        contacts = {}
        for name, number in data.items():
            if isinstance(number, bool) or not isinstance(number, (str, int)) or not str(name).strip():
                raise ValueError("ek entry ghalat qisam ki hai")
            contacts[str(name).lower()] = number if isinstance(number, str) else str(number)
        return contacts
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as e:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        n = 0
        while True:
            backup = CONTACTS_FILE.with_name(f"contacts.kharab_{stamp}{'' if n == 0 else f'_{n}'}.json")
            try:
                with open(backup, "xb") as f:  # sirf nayi file: kisi purani copy ke upar nahi
                    f.write(raw)
                print(f"(contacts.json kharab hai ({e}). Asal file chhui nahi; copy: {backup.name}. "
                      f"Abhi koi contact nahi.)")
                break
            except FileExistsError:
                n += 1
            except OSError as e2:
                print(f"(contacts.json kharab hai ({e}) aur copy bhi nahi ban saki ({e2}). Asal file chhui nahi; "
                      f"hifazat ke liye contacts ka save band. Abhi koi contact nahi.)")
                _contacts_save_blocked = True
                break
        return {}


def save_contacts(data: dict = None):
    """Mehfooz save: pehle contacts.json.tmp mein poora JSON, phir os.replace (ek qadam mein). Kahin bhi masla
    ho to temp hata kar error; purani contacts.json waisi hi rehti hai."""
    if _contacts_save_blocked:
        raise RuntimeError("kharab contacts.json ki copy nahi ban saki thi, is liye contacts ka save band hai")
    data = CONTACTS if data is None else data
    tmp = CONTACTS_FILE.with_name("contacts.json.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CONTACTS_FILE)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()  # sirf apni temp file
        except OSError:
            pass
        raise
