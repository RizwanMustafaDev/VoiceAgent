"""Gemini (Google) se ek chhoti text request: dimagh (brain.py) aur Urdu awaaz (urdu_voice.py) dono isi ko
istemal karte hain, taake HTTP ka code ek hi jagah ho.

Key sirf GEMINI_API_KEY environment variable se: kabhi config, log ya console mein nahi likhi jati.
"store": false bheja jata hai (docs ke mutabiq Google request ko save nahi karta). Free tier par Google ki shart
("used to improve our products") phir bhi lagu hai, is liye niji baat yahan kabhi nahi bhejni (bulane wale ki
zimmedari). Import par koi kaam ya network nahi. Dependency: os, requests; huzaifa.contacts sirf function ke andar
(M1: contacts dastyab na hon to koi request nahi).
"""

import base64
import os
import re

import requests

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GENERATE_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
API_REVISION = "2026-05-20"
_MODEL_NAME = re.compile(r"^[A-Za-z0-9.\-]{1,64}$")


def gemini_key():
    """Key ya None. Key ko kabhi print/log na karein."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    return key or None


def online_ai_blocked() -> bool:
    """M1 final policy (markazi darwaza): contacts ki list maloom na ho (huzaifa.contacts.CONTACTS_UNAVAILABLE) to
    Gemini ko KOI request nahi, kisi bhi bulane wale ki taraf se aur kisi "haan" ke bawajood. Check na ho sake: True
    (fail-closed). Import yahin (lazy), taake is module ki import tarteeb na badle (contacts gemini_client ko import
    nahi karta: cycle nahi)."""
    try:
        from huzaifa.contacts import CONTACTS_UNAVAILABLE
        return CONTACTS_UNAVAILABLE.is_set()
    except Exception:  # noqa: BLE001
        return True


_BLOCKED_REASON = "contacts dastyab nahi: online AI band"


def ask_text(model: str, system: str, user_input: str, timeout: float):
    """Gemini ka jawab (text, None), ya (None, chhoti wajah). Koi exception bahar nahi jati.
    Wajah mein key ya bheja gaya text kabhi nahi hota. M1: online_ai_blocked() ho to koi network request nahi."""
    if online_ai_blocked():
        return None, _BLOCKED_REASON
    key = gemini_key()
    if not key:
        return None, "key nahi"
    payload = {"model": model, "system_instruction": system, "input": user_input, "store": False}
    headers = {"x-goog-api-key": key, "Content-Type": "application/json", "Api-Revision": API_REVISION}
    try:
        r = requests.post(GEMINI_URL, json=payload, headers=headers, timeout=timeout)
    except requests.RequestException as e:
        return None, f"rabta nahi ({type(e).__name__})"
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    try:
        data = r.json()
    except ValueError:
        return None, "jawab JSON nahi"
    texts = []
    for step in (data.get("steps") or []) if isinstance(data, dict) else []:
        if isinstance(step, dict) and step.get("type") == "model_output":  # "thought" wale steps chhor do
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                    texts.append(part["text"])
    text = "".join(texts).strip()
    return (text, None) if text else (None, "khaali jawab")


def ask_vision(model: str, system: str, user_text: str, image: bytes, timeout: float,
               mime: str = "image/jpeg", json_mode: bool = False):
    """Tasveer + sawal (screen agent): generateContent raasta (2026-11-28 gemini-3.5-flash-lite par aazmaya).
    Wapas (text, None) ya (None, chhoti wajah). Tasveer kahin save ya log nahi hoti. M1: online_ai_blocked() ho to koi
    network request nahi."""
    if online_ai_blocked():
        return None, _BLOCKED_REASON
    key = gemini_key()
    if not key:
        return None, "key nahi"
    if not _MODEL_NAME.match(model or ""):
        return None, "model ka naam ghalat"
    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [
            {"text": user_text},
            {"inline_data": {"mime_type": mime, "data": base64.b64encode(image).decode("ascii")}}]}],
    }
    if json_mode:
        payload["generationConfig"] = {"responseMimeType": "application/json"}
    try:
        r = requests.post(GENERATE_URL.format(model=model), json=payload,
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=timeout)
    except requests.RequestException as e:
        return None, f"rabta nahi ({type(e).__name__})"
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    try:
        data = r.json()
        parts = data["candidates"][0]["content"]["parts"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None, "jawab samajh nahi aaya"
    text = "".join(p.get("text", "") for p in parts
                   if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str)).strip()
    return (text, None) if text else (None, "khaali jawab")
