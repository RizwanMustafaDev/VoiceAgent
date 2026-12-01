"""Huzaifa ke kai modules ke SHARED helpers (Batch A, 2026-11-30): pehle ye ek module ke private (_ wale) naam the jo
doosre modules import karte the. Ab ek jagah, public naam se.

Sirf stateless cheezein: regex, saade functions aur ek ctypes structure. Koi shared mutable state nahi (CONTACTS ka
maalik contacts.py, CHAT_HISTORY ka brain.py, BASE ka config.py hi hai). Ye module kisi Huzaifa module ko import NAHI
karta (sirf re aur ctypes), is liye circular import mumkin nahi. Import par koi kaam, file, network ya Windows API
call nahi (PowerStatus sirf ek structure ki tareef hai).
"""

import ctypes
import re

# ----------------------------------------------------------------- command ka text muqable ke liye (pehle local_commands._normalize)
_POLITE_WORDS = frozenset({"please", "zara", "ذرا", "جی"})  # sirf yahi alfaaz hataye jate hain
_INVISIBLE = re.compile("[​‌‍‎‏﻿]")  # zero-width / direction ke ghaib harf
_PUNCTUATION = re.compile(r"[،۔؛!?؟.,;:\"'()\[\]{}…\-]")
_ARABIC_TO_URDU = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک"})  # Arabic keyboard wale harf -> Urdu


def normalize_text(command):
    """Muqable ke liye shakal: ghaib harf hatao, chhote harf, Arabic harf -> Urdu, punctuation -> space, sirf
    manzoor shuda adab ke alfaaz hatao, ek ek space. Text na ho to None. (local_commands, routine, relay)"""
    if not isinstance(command, str):
        return None
    text = _INVISIBLE.sub("", command).lower().translate(_ARABIC_TO_URDU)
    text = _PUNCTUATION.sub(" ", text)
    return " ".join(word for word in text.split() if word not in _POLITE_WORDS)


def norm_name(text: str) -> str:
    """Project/profile ke naam ka muqabla: chhote harf, - _ . ki jagah space, ek ek space. (git_push, deploy)
    (pehle git_push._norm)"""
    return " ".join(re.sub(r"[-_.]+", " ", str(text).lower()).split())


# ----------------------------------------------------------------- battery (pehle laptop._PowerStatus)
class PowerStatus(ctypes.Structure):
    """Windows GetSystemPowerStatus ka jawab (SYSTEM_POWER_STATUS). (laptop.battery, routine)"""
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


# ----------------------------------------------------------------- Gemini ka SAY/URDU/--- jawab (pehle ask._parse)
_TAG = re.compile(r"<[^>]+>")


def parse_say_answer(content: str):
    """Gemini ke jawab se (bolne wala khulasa, us ki Urdu likhai ya None, tafseel). (ask, screen)"""
    head, sep, body = content.partition("\n---")
    if not sep:  # format nahi mila: pehli line khulasa, sab kuch tafseel
        head, body = content.split("\n", 1)[0], content
    say, urdu = "", None
    for line in head.splitlines():
        line = line.strip().strip("*")
        if line.upper().startswith("SAY:"):
            say = line[4:].strip()
        elif line.upper().startswith("URDU:"):
            urdu = line[5:].strip() or None
    body = body.strip().lstrip("-").strip()
    if not say:
        first = _TAG.sub("", head if sep else body).replace("`", "").replace("#", "").strip()
        say = re.split(r"(?<=[.!?])\s", first, 1)[0][:200]
    return say, urdu, body


# ----------------------------------------------------------------- niji files aur secrets (pehle git_push._PRIVATE_FILE / _SECRETS)
# Niji ya faltu (kabhi push/deploy nahi): file ka naam ya folder. (git_push, deploy)
PRIVATE_FILE_PATTERN = re.compile(
    r"(?:^|/)(?:\.env(?:\..+)?|[^/]*\.env|[^/]*\.(?:pem|key|pfx|p12|keystore|jks|ppk)|id_(?:rsa|ed25519|ecdsa|dsa)"
    r"|credentials?[^/]*\.json|client_secret[^/]*\.json|service[-_]account[^/]*\.json|secrets?(?:\.[^/]+)?"
    r"|[^/]*\.(?:sqlite3?|db|log)|contacts\.json|reminders\.json|memory\.json|\.git-credentials|\.netrc"
    r"|oauth-keys\.env)$", re.I)
# File / text ke andar secret ki qisam aur pattern: [(label, regex)]. (git_push, relay)
SECRET_PATTERNS = (
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
    ("OpenAI key", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{24,}")),
    ("Anthropic key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}")),
    ("Slack token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("AWS key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Password / token", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api_?key|access_?token|auth_?token)\b"
                                    r"\s*[:=]\s*['\"][^'\"\s]{6,}['\"]")),
)
