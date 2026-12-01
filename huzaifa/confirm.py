"""Haan/nahi (confirmation): sakht "haan" ki pehchan, 15 second ki had, aur confirm() jo har khatre wale kaam
se pehle poochta hai.

Import par koi kaam nahi: sirf constants (alfaaz ke sets, CONFIRM_TIMEOUT) aur functions banti hain.

Shared state: koi nayi nahi. _CONFIRMING huzaifa.tts wala wahi EK Event hai (reminder thread usi ko dekhta hai,
L-G), aur recognizer huzaifa.speech wala wahi EK object (operation_timeout thodi der 3 s, phir wapas).

Dependency sirf neeche ki taraf: config, logsetup, tts, speech. Ye module jarvis.py ko import nahi karta.
"""

import time

from huzaifa import cancel as _cancel  # Batch C: ROKO ke baad "haan" bhi nahi manna (sirf standard library module)
from huzaifa import ui_server
from huzaifa.config import CONFIRM
from huzaifa.logsetup import print_private, redact
from huzaifa.speech import listen, recognizer, typed_console
from huzaifa.tts import _CONFIRMING, speak

# Haan/nahi: sirf saaf "haan" maana jata hai (is_clear_yes). "ji", "ok", "theek" akele kaafi nahi.
YES_WORDS = {"haan", "han", "haa", "haanji", "hanji", "yes", "ہاں", "ہاںجی"}
YES_EXTRA_WORDS = {"ji", "jee", "bhej", "bhejo", "do", "dein", "kar", "karo", "please", "push", "theek",
                   "جی", "بھیج", "بھیجو", "دو", "دیں", "کر", "کرو", "پش", "ٹھیک"}  # sirf "haan" ke sath chal sakte hain
CONFIRM_TIMEOUT = 15  # itne second mein saaf jawab na aaye to kaam cancel
NO_WORDS = {"nahi", "nahin", "nai", "na", "no", "mat", "ruko", "cancel", "rehne",
            "نہیں", "نہ", "نا", "مت", "رکو", "رہنے"}
TYPED_TIMEOUT = 30  # interface mein likh kar jawab dene ka waqt (likhna bolne se dheema hai)

# Command interface mein LIKH kar di gayi ho (jarvis.py main loop set karta hai) to jawab bhi likha hua: mic nahi
_mode = {"typed": False, "voice": False}


def set_typed_mode(on: bool):
    _mode["typed"] = bool(on)


def set_voice_command(on: bool):
    """M2: chalti command AWAAZ se aayi (jarvis main loop set/clear karta hai). Screen jaise kaam is par har dafa
    poochte hain (voice_command_active). confirm_before_send ab awaaz par bhi wese hi lagta hai (2026-12-01)."""
    _mode["voice"] = bool(on)


def voice_command_active() -> bool:
    """M2: chalti command awaaz se aayi? (screen jaise kaam session ki ijazat ki jagah har dafa poochte hain)"""
    return _mode["voice"]


def _typed_answer(timeout: float) -> str:
    """Interface se likha hua jawab (ya "" agar waqt par na aaye). Jawab chat mein "AAP" ki taraf dikhta hai."""
    ui_server.state("listening", "Haan ya nahi likhein…")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if _cancel.cancelled():  # Batch C: ROKO = intezar khatam (jawab nahi: kaam cancel)
            return ""
        answer = ui_server.next_command()
        if answer is not None:
            ui_server.message("me", answer)
            return answer
        time.sleep(0.1)
    return ""


def is_clear_yes(answer: str) -> bool:
    """Sirf saaf "haan" maano: jawab mein 'haan/yes' ho, 'nahi' na ho, aur baaqi har lafz sirf
    'ji / bhej do / kar do' jaisa ho. Lamba jumla (TV, kisi aur ki baat) ya akela "ji"/"ok" = haan nahi."""
    for ch in ",.،۔!?؟":
        answer = answer.replace(ch, " ")
    words = answer.lower().split()
    if not words or len(words) > 4:
        return False
    if set(words) & NO_WORDS:  # "nahi" pehle check: "nahi bhai" ko haan na samjhe
        return False
    return bool(set(words) & YES_WORDS) and all(w in YES_WORDS | YES_EXTRA_WORDS for w in words)


def confirm(question: str, setting_applies: bool = False, sensitive: bool = False) -> bool:
    """Haan/nahi poocho. Sirf saaf "haan" par True. Nahi, ghair wazeh jawab, shor, koi error ya
    CONFIRM_TIMEOUT second mein jawab na aaye to False (kaam cancel).
    `confirm_before_send` setting SIRF un callers par lagti hai jo setting_applies=True dein (WhatsApp
    message/call). Baaqi sab (shutdown, contacts, type_text, coding agent...) par haan/nahi HAMESHA lazmi;
    koi setting use band nahi kar sakti. Default sakht hai, taake naya caller bhool jaye to bhi poocha jaye."""
    # Aap ka faisla (2026-12-01): confirm_before_send=false ab awaaz wali command par bhi lagta hai (WhatsApp
    # message/call aur Windows search se app kholna seedha). Baaqi sab par haan/nahi pehle jaisa lazmi.
    if setting_applies and not CONFIRM:
        return True
    # Haan/nahi ke dauran reminder na bole (mic us ki awaaz ko jawab samajh sakta hai). finally: cancel,
    # timeout, error ya exception, har surat mein flag hatega aur ruke hue reminder agle chakkar mein bolenge.
    _CONFIRMING.set()
    try:
        ok = _ask_yes_no(question, sensitive)
    finally:
        _CONFIRMING.clear()
    # Batch C: sawal ke dauran ROKO aa gaya ho to saaf "haan" bhi nahi (sirf aur sakht; koi naya "haan" nahi).
    # Jawab chalte kaam ke token par (audit: "nahi" = cancelled, failure nahi). Koi kaam na chal raha ho to kuch nahi.
    if _cancel.cancelled():  # ROKO ne yahin (haan/nahi par) kaam roka: audit "cancelled" (Completion Pass)
        if ok:
            print("(ROKO dabaya gaya tha, is liye haan ke bawajood kaam cancel)")
        ok = False
        _cancel.mark_stopped()
    _cancel.current().note_answer(ok)
    return ok


def _ask_yes_no(question: str, sensitive: bool) -> bool:
    """confirm() ka asal sawal-jawab (wohi sakht usool, wohi 15 s / 30 s).
    STT P-1: haan/nahi KABHI Google Speech se nahi. Interface ho to hamesha wahan likha hua; text mode / console mein
    console par likha hua (listen() wahan input() hai, mic nahi). Dono na hon to kaam cancel (koi khud-kaar haan nahi)."""
    typed = ui_server.enabled()
    if not typed and not typed_console():
        speak(question + " Haan ya nahi?", sensitive=sensitive)
        print("(Haan/nahi likhne ka raasta nahi mila (interface band), is liye kaam cancel)")
        speak("Haan ya nahi likhne ka raasta nahi mila, is liye ye kaam cancel kar diya.")
        return False
    # sensitive=True: sawal mein niji baat (message, number, contact, text) hai, sirf offline awaaz.
    # Offline awaaz na chale to aap ne sawal suna hi nahi: haan/nahi poochna bekar, kaam cancel. (Likhe hue
    # tareeqe mein sawal interface ki chat mein dikh jata hai, is liye wahan cancel nahi.)
    if not speak(question + " Haan ya nahi?", sensitive=sensitive) and sensitive and not typed:
        print("(Niji sawal awaaz mein nahi sunaya ja saka, kaam cancel)")
        speak("Is liye ye kaam cancel kar diya.")
        return False
    if typed:
        answer = _typed_answer(TYPED_TIMEOUT)
        if not answer:
            print("(Likha hua jawab waqt par nahi aaya, kaam cancel)")
            return False
        return _judge(answer)
    deadline = time.monotonic() + CONFIRM_TIMEOUT
    old_timeout = recognizer.operation_timeout
    recognizer.operation_timeout = 3  # Google ka jawab 3 s mein na aaye to cancel
    try:
        # 8 s tak jawab shuru ho, zyada se zyada 4 s ka jawab, 3 s Google = 15 s se kam
        answer = listen(phrase_limit=4, timeout=8)
    except Exception as e:
        print(f"(Jawab samajh nahi aaya: {e})")
        answer = ""
    finally:
        recognizer.operation_timeout = old_timeout
    queued = ui_server.next_command()  # sunte waqt interface mein likh diya ho to wohi jawab (bola hua nahi)
    if queued is not None:
        ui_server.message("me", queued)
        return _judge(queued)
    if time.monotonic() > deadline:
        print("(Jawab waqt par nahi aaya, kaam cancel)")
        return False
    return _judge(answer)


def _judge(answer: str) -> bool:
    """Jawab sirf saaf "haan" ho to True (wohi sakht usool, bola ho ya likha)."""
    if not answer:
        print("(Koi saaf jawab nahi mila, kaam cancel)")
        return False
    if not is_clear_yes(answer):
        print_private(f"(\"{answer}\" saaf haan nahi hai, kaam cancel)",
                      f"(Jawab saaf haan nahi tha {redact(answer)}, kaam cancel)")
        return False
    return True
