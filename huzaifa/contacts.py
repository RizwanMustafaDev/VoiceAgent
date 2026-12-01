"""Contacts ka data: CONTACTS dict, contacts.json ka mehfooz load/save, aur phone number nikalna/normalize.

Import par koi file nahi parhi jati: CONTACTS khaali {} banti hai, aur jarvis.py ka main() (single-instance
check aur logging ke baad) CONTACTS.update(load_contacts()) se bharta hai. CONTACTS ek hi dict hai jo jagah
par badalti hai (update / [..] = / del); ise kabhi nayi dict se dobara assign nahi karna.
User ke saath baat (haan/nahi, bolna) wale kaam (save_contact, delete_contact, spoken_number) yahan nahi.
"""

import difflib
import json
import re
import threading

from huzaifa import secure_storage as _secure  # Batch D: DPAPI (sirf standard library module)
from huzaifa.config import BASE
from huzaifa.textutil import URDU_DIGITS

# contacts.json main() mein (single-instance check ke baad) load_contacts() se bhara jata hai. Wohi dict
# rehti hai (update), taake baaqi code ka CONTACTS hamesha yahi ho.
CONTACTS = {}

# M1 (privacy fail-safe): set = contacts ki asal list maloom NAHI (abhi load nahi hui, ya storage ki koi ghalti:
# blocked / recovery / DPAPI / kharab / na parhi ja saki). Is dauran brain.is_private() aur tts.looks_private() har
# baat ko niji maante hain (sirf laptop ka AI aur offline awaaz), kyunke contact ka naam pehchana nahi ja sakta.
# Safe default: SET. Sirf load_contacts() ki kamyabi (file na ho = koi contact nahi, wo bhi kamyabi) isay saaf karti
# hai. Event ek hi object hai: `from huzaifa.contacts import CONTACTS_UNAVAILABLE` hamesha taaza haalat deta hai.
CONTACTS_UNAVAILABLE = threading.Event()
CONTACTS_UNAVAILABLE.set()

CONTACTS_UNAVAILABLE_MESSAGE = ("Contacts abhi dastyab nahi: mehfooz storage mein masla hai, is liye ye kaam nahi "
                                "kiya. Contacts mitaye nahi gaye; recovery ke liye console ka paigham dekhein.")
# M1 final policy: contacts dastyab na hon to koi bhi online AI kaam (Gemini, coding agent, relay) aap ki "haan" ke
# bawajood nahi; sirf laptop ka AI (Ollama). Online fallback kabhi nahi.
ONLINE_AI_BLOCKED_MESSAGE = ("Contacts abhi dastyab nahi, is liye hifazat ke liye ye kaam kisi online AI ko nahi bheja, "
                             "aap ki haan ke bawajood bhi. Contacts theek hone aur Huzaifa dobara chalne ke baad koshish "
                             "karein.")


_ASSISTANT_NAMES = re.compile(r"^(?:chat\s*-?\s*gpt|chatgpt|gpt|open\s*ai|claude|gemini|چیٹ\s*جی\s*پی\s*ٹی)$")


def is_assistant_name(name: str) -> bool:
    """ChatGPT / Claude / Gemini jaise AI ka naam? (R-M4: inhein WhatsApp contact se fuzzy match nahi karna)."""
    return bool(_ASSISTANT_NAMES.match(" ".join(str(name or "").lower().split())))


def find_contact(name: str):
    name = (name or "").lower().strip()
    if name in CONTACTS:  # aap ne khud is naam se contact save kiya ho to wohi (seedha, poora naam)
        return name, CONTACTS[name]
    if is_assistant_name(name):  # "chatgpt" kabhi kisi milte julte asal contact se na mile
        return None, None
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


def _keep_corrupt_copy(reason: str, raw):
    """Kharab / na khulne wali file: original chhua nahi jata, us ki NAYI copy (secure storage: plain mode mein
    contacts.kharab_<waqt>.json pehle jaisi, encrypted mode mein encrypted bytes hi). Copy na bane: save band."""
    global _contacts_save_blocked
    try:
        backup = _secure.save_corrupt_copy("contacts", CONTACTS_FILE, raw)
        print(f"(Contacts ki file parhi/samjhi nahi ja saki: {reason}. Asal file chhui nahi; copy: {backup.name}. "
              f"Abhi koi contact nahi.)")
    except (OSError, _secure.StorageError) as e2:
        print(f"(Contacts ki file parhi/samjhi nahi ja saki: {reason}. Us ki copy bhi nahi ban saki "
              f"({type(e2).__name__}). Asal file chhui nahi; hifazat ke liye contacts ka save band. Abhi koi contact "
              f"nahi.)")
        _contacts_save_blocked = True


def load_contacts() -> dict:
    """Contacts parho (Batch D: secure storage se; plain mode mein contacts.json pehle jaisi, encrypted mode mein
    sirf DPAPI): {"naam": "number"} (number string ya poora number). File na ho to khaali.
    Kharab ho (JSON ghalat, dict nahi, ghalat qisam ki entry, UTF-8 ghalat) ya encrypted file na khule (kharab /
    doosre Windows user ki) to original ko chhua nahi jata: us ki copy, warning, aur khaali contacts. Copy bhi na
    bane to contacts ka save band (taake kharab lekin shayad bachne wali file kabhi na mite)."""
    global _contacts_save_blocked
    CONTACTS_UNAVAILABLE.set()  # M1: kamyabi tak "maloom nahi" (har nakaam raasta isi haalat mein lautta hai)
    try:
        raw = _secure.read("contacts", CONTACTS_FILE)
    except _secure.StateError as e:
        # Follow-up: blocked / recovery (state wazeh nahi, ya encrypted file gum): copy ki koshish nahi, save band
        # (khaali contacts se gum file ki jagah nayi file kabhi nahi), plaintext backup khud nahi parhi jati.
        print(f"(Contacts: {e}. Contacts ka save band. Abhi koi contact nahi.)")
        _contacts_save_blocked = True
        return {}
    except _secure.StorageError as e:  # encrypted file na khuli (paigham mein data nahi)
        _keep_corrupt_copy(str(e), None)
        return {}
    except OSError as e:
        print(f"(Contacts ki file parh nahi saka: {e}. Hifazat ke liye contacts ka save band.)")
        _contacts_save_blocked = True
        return {}
    if raw is None:
        print("(Contacts ki file nahi mili, abhi koi contact nahi)")
        CONTACTS_UNAVAILABLE.clear()  # M1: file hi nahi = waqai koi contact nahi (kamyabi)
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
        CONTACTS_UNAVAILABLE.clear()  # M1: poori list kamyabi se mili
        return contacts
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as e:
        _keep_corrupt_copy(str(e), raw)
        return {}


def save_contacts(data: dict = None):
    """Mehfooz save (Batch D: secure storage): pehle .tmp mein poora JSON + fsync, phir os.replace (ek qadam mein).
    Encrypted mode mein temp bhi encrypted, aur DPAPI fail ho to exception: koi file nahi badalti, plaintext par wapas
    kabhi nahi. Kahin bhi masla ho to temp hata kar error; purani file waisi hi rehti hai."""
    if _contacts_save_blocked:
        raise RuntimeError("kharab contacts file ki copy nahi ban saki thi, is liye contacts ka save band hai")
    data = CONTACTS if data is None else data
    _secure.write_json("contacts", CONTACTS_FILE, data, indent=2)
