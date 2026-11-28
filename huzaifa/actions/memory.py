"""Yaaddasht (Memory): "yaad rakho ke meri chabi drawer mein hai", "meri chabi kahan hai?", "kya yaad hai?",
"chabi wali baat bhool jao", "sab kuch bhool jao".

Privacy (sab se ahem):
- Yaaddasht SIRF is laptop par: %LOCALAPPDATA%\\Huzaifa\\memory.json (project folder se bahar, GitHub par kabhi
  nahi). Koi yaad ki hui baat kabhi Gemini, Ollama, Microsoft ya log file ko nahi jati.
- "yaad rakho / bhool jao / kya yaad hai" memory_plan() se BINA AI ke samjhe jate hain (tez + niji). Sirf sawal
  ("meri chabi kahan hai") dimagh ke paas ja sakta hai; jawab yahin laptop par dhoonda jata hai.
- Yaad ki hui baat sirf offline Windows awaaz mein boli jati hai (sensitive=True); interface (sirf is laptop par)
  mein list dikhti hai.
Import par koi file ya kaam nahi (file pehli zaroorat par parhi jati hai). Dependency sirf neeche ki taraf:
brain (KEYWORD_ACTIONS), confirm, logsetup, tts, ui_server. Ye module jarvis.py ko import nahi karta.
"""

import datetime
import json
import os
import re
import threading
from pathlib import Path

from huzaifa import ui_server
from huzaifa.brain import KEYWORD_ACTIONS
from huzaifa.confirm import confirm
from huzaifa.logsetup import print_private
from huzaifa.tts import speak

MEMORY_FILE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Huzaifa" / "memory.json"
MAX_FACTS = 300
MAX_FACT_CHARS = 300

_lock = threading.Lock()
_facts = None   # [{"text": ..., "at": ...}], purani pehle

# --------------------------------------------------------------- bina AI ke pehchan
_REMEMBER = re.compile(r"(?:yaa?d|yad)\s*(?:rakh|rkh)\w*|یاد\s*رکھ\w*|\bremember\b")
_FORGET = re.compile(r"(?:bhoo?l|bhul)\s*(?:ja|jao|jaen|jayen|jaiye|do)\b|بھول\s*جا\w*|\bforget\b|"
                     r"(?:yaaddasht|yaddasht|memory)\s*(?:mita|clear|saaf|delete)\w*")
_RECALL = re.compile(r"(?:yaa?d|yad)\s+(?:hai|hy|he)\b|یاد\s+ہے|what do you remember")
_ALL = re.compile(r"(?<!\w)(?:sab|sab kuch|sabkuch|saari|sari|saara|sara|everything|all|tamam|سب|ساری|سارا)(?!\w)|"
                  r"(?:yaaddasht|yaddasht|memory)\s*(?:mita|clear|saaf|delete)")
# "ye yaad rakhna ke", "is baat ko yaad rakh lo ki" jaise alfaaz hata kar asal baat
_REMEMBER_PHRASE = re.compile(
    r"(?<!\w)(?:(?:ye|yeh|ye baat|yeh baat|is baat ko|baat)\s+)?(?:yaa?d|yad)\s*(?:rakh|rkh)\w*"
    r"(?:\s+(?:lo|lena|lein|len|na|karo|kar lo|kr lo))?(?:\s+(?:ke|ki|k|keh|that))?(?!\w)"
    r"|(?:یہ\s+(?:بات\s+)?)?یاد\s*رکھ\w*(?:\s+(?:لو|لینا|لیں))?(?:\s+(?:کہ|کے))?|\bremember(?:\s+that)?\b")
_FORGET_PHRASE = re.compile(r"(?<!\w)(?:wali|wala|ye|yeh|baat|ko|ki|ka|kuch|bilkul)?\s*(?:" + _FORGET.pattern + r")")
_SKIP_FOR = {"reminder", "whatsapp_message", "whatsapp_call", "save_contact", "delete_contact"}


def _tidy(text: str) -> str:
    text = re.sub(r"[\"“”]", "", text)
    text = " ".join(text.split()).strip(" ,.;:!?-،۔")
    return re.sub(r"^(?:ke|ki|k|keh|that|کہ)\s+", "", text, flags=re.I).strip()


def memory_plan(command: str):
    """Yaaddasht wali command ho to plan (bina AI), warna None. Message/reminder/contact waali commands par None."""
    if not isinstance(command, str) or not command.strip():
        return None
    low = command.lower()
    # Message/reminder/contact ka koi bhi ishara ho to yaaddasht nahi (KEYWORD_ACTIONS ki tarteeb se azad)
    if any(w in low for action, words in KEYWORD_ACTIONS if action in _SKIP_FOR for w in words):
        return None
    if _REMEMBER.search(low):
        return {"action": "remember", "fact": _tidy(_REMEMBER_PHRASE.sub(" ", command))[:MAX_FACT_CHARS]}
    if _FORGET.search(low):
        return {"action": "forget", "query": _tidy(_FORGET_PHRASE.sub(" ", command)), "all": bool(_ALL.search(low))}
    if _RECALL.search(low):
        return {"action": "recall", "query": _tidy(command)}
    return None


# --------------------------------------------------------------- file
def _load() -> list:
    global _facts
    if _facts is None:
        try:
            data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
            items = data.get("facts") if isinstance(data, dict) else None
            _facts = [x for x in items if isinstance(x, dict) and isinstance(x.get("text"), str)] \
                if isinstance(items, list) else []
        except (OSError, ValueError):
            _facts = []
    return _facts


def _save():
    """Atomic: .tmp phir os.replace. Na ho sake to False."""
    try:
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = MEMORY_FILE.with_name(MEMORY_FILE.name + ".tmp")
        tmp.write_text(json.dumps({"facts": _facts}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, MEMORY_FILE)
        return True
    except OSError:
        return False


def memory_items() -> list:
    with _lock:
        return [x["text"] for x in _load()]


def _publish():
    ui_server.info(memory=memory_items())  # sirf is laptop ka interface


# --------------------------------------------------------------- dhoondna (laptop par, bina AI)
_STOP = {"meri", "mera", "mere", "mujhe", "mujhy", "main", "mein", "me", "ki", "ka", "ke", "ko", "hai", "hain", "hy",
         "he", "tha", "thi", "the", "kya", "kia", "kahan", "kahaan", "kab", "kaun", "kon", "ye", "yeh", "wo", "woh",
         "is", "us", "aur", "se", "par", "pe", "ne", "to", "bhi", "tum", "tumhe", "tumhein", "aap", "apni", "apna",
         "batao", "btao", "bataiye", "yaad", "yad", "rakho", "baat", "wali", "wala", "kuch", "a", "my", "what",
         "where", "is", "do", "you", "huzaifa", "کیا", "کہاں", "میری", "میرا", "میرے", "ہے", "ہیں", "کی", "کا", "کے",
         "کو", "میں", "یاد", "بتاؤ", "مجھے", "یہ", "وہ", "بات"}


def _key(word: str) -> str:
    """Roman Urdu ki mukhtalif spelling (chabi/chaabi, naam/name) ek jaisi: pehla harf + baaqi bina vowel."""
    if re.fullmatch(r"[a-z0-9]+", word):
        k = word[0] + re.sub(r"[aeiouy]", "", word[1:])
        return re.sub(r"(.)\1+", r"\1", k)
    return word


def _keys(text: str) -> set:
    return {_key(w) for w in re.findall(r"\w+", text.lower()) if len(w) > 1 and w not in _STOP}


def _matches(query: str) -> list:
    """[(index, text)] behtareen pehle (zyada milte lafz, phir nayi baat)."""
    want = _keys(query)
    if not want:
        return []
    scored = []
    for i, fact in enumerate(_load()):
        score = len(want & _keys(fact["text"]))
        if score:
            scored.append((score, i, fact["text"]))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [(i, text) for _, i, text in scored]


# --------------------------------------------------------------- kaam
def remember(fact: str):
    fact = _tidy(str(fact or ""))[:MAX_FACT_CHARS]
    if len(fact) < 3:
        speak("Kya yaad rakhna hai? Aise kahein: yaad rakho ke meri chabi drawer mein hai.")
        return
    with _lock:
        facts = _load()
        facts[:] = [x for x in facts if x["text"].lower() != fact.lower()]  # wohi baat dobara: purani hatao
        facts.append({"text": fact, "at": datetime.datetime.now().isoformat(timespec="seconds")})
        del facts[:-MAX_FACTS]
        ok = _save()
    if not ok:
        speak("Maaf kijiye, yaaddasht ki file mein likh nahi saka.")
        return
    print_private(f"(Yaad rakha: {fact})", "(Yaaddasht mein ek baat jori)")
    _publish()
    speak("Theek hai, yaad rakh liya.")


def add_many(lines) -> int:
    """Interface ke dabbe se ek saath kai baatein (har line ek baat). Wohi baat dobara ho to purani hat kar nayi.
    Wapas: jori gayi ginti. File na likhi ja sake to OSError (server 500 bhejta hai)."""
    clean = []
    for line in lines or []:
        for part in str(line).splitlines():
            fact = _tidy(re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", part))[:MAX_FACT_CHARS]  # list ke nishan hatao
            if len(fact) >= 3 and fact.lower() not in {c.lower() for c in clean}:
                clean.append(fact)
    if not clean:
        return 0
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with _lock:
        facts = _load()
        lowered = {c.lower() for c in clean}
        facts[:] = [x for x in facts if x["text"].lower() not in lowered]
        facts.extend({"text": c, "at": now} for c in clean)
        del facts[:-MAX_FACTS]
        if not _save():
            raise OSError("memory file")
    print(f"(Yaaddasht mein {len(clean)} baatein jori)")
    _publish()
    return len(clean)


def recall(query: str = ""):
    with _lock:
        facts = list(_load())
        found = [] if _ALL.search(str(query or "").lower()) else _matches(str(query or ""))
    if not facts:
        speak("Abhi mujhe aap ki koi baat yaad nahi. Kahein: yaad rakho ke, phir baat bataiye.")
        return
    if not found:
        if _keys(str(query or "")) and not _ALL.search(str(query or "").lower()):
            speak("Is bare mein mujhe kuch yaad nahi. Bataiye to yaad rakh lunga.")
            return
        ui_server.message("hz", "Mujhe ye baatein yaad hain:\n" + "\n".join(f"- {x['text']}" for x in facts[-20:]))
        speak(f"Mujhe {len(facts)} baatein yaad hain. Kuch ye hain: " + ". ".join(x["text"] for x in facts[-3:][::-1]),
              sensitive=True, show=False)
        return
    if len(found) > 1:
        ui_server.message("hz", "Ye baatein mili:\n" + "\n".join(f"- {t}" for _, t in found[:5]))
    speak(f"Aap ne bataya tha: {found[0][1]}", sensitive=True, show=len(found) == 1)


def forget(query: str = "", everything: bool = False):
    with _lock:
        facts = _load()
        if not facts:
            speak("Yaaddasht pehle hi khaali hai.")
            return
        if everything:
            target = None
        else:
            found = _matches(str(query or ""))
            # "ye bhool jao" (koi lafz nahi): aakhri yaad ki hui baat
            target = found[0] if found else ((len(facts) - 1, facts[-1]["text"]) if not _keys(str(query or "")) else None)
            if target is None:
                speak("Is bare mein mujhe kuch yaad hi nahi tha.")
                return
    if everything:
        if not confirm(f"Saari yaaddasht, yani {len(facts)} baatein, mita dun?"):
            speak("Theek hai, kuch nahi mitaya.")
            return
    elif not confirm(f"Ye baat bhool jaun: {target[1]}?", sensitive=True):
        speak("Theek hai, yaad rehne di.")
        return
    with _lock:
        facts = _load()
        if everything:
            facts.clear()
        else:
            facts[:] = [x for x in facts if x["text"] != target[1]]
        ok = _save()
    if not ok:
        speak("Maaf kijiye, yaaddasht ki file mein likh nahi saka.")
        return
    _publish()
    speak("Saari yaaddasht mita di." if everything else "Theek hai, bhool gaya.")
