"""
HUZAIFA - Free Windows voice assistant (Stonic jaisa)
-----------------------------------------------------
- Awaaz sunta hai (wake word: "Huzaifa", config.json mein badal sakte hain)
- Dimagh: Ollama (local AI, bilkul free)
- WhatsApp kholna, message bhejna, call lagana
- Apps / websites kholna, Google / YouTube search
- Coding agent ko kaam dena

Chalane ka tareeqa:
    python jarvis.py          -> awaaz wala mode
    python jarvis.py --text   -> type kar ke test karne wala mode (mic ke baghair)
    python jarvis.py --voice-test -> Urdu awaazein suna kar dikhata hai
"""

import asyncio
import ctypes
import datetime
import difflib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import webbrowser
from pathlib import Path

from collections import deque

import pyaudio
import pyautogui
import pyperclip
import pyttsx3
import requests
import speech_recognition as sr

# Configuration (config.json) ab huzaifa/config.py mein. Yahi jagah, pyautogui ke import ke BAAD, taake
# import ki tarteeb pehle jaisi rahe. BASE ab bhi project ka root folder hai.
from huzaifa.config import (BASE, CONFIG, CONFIRM, LANG, MODEL, NAME, OLLAMA_URL, TEXT_MODE, TTS_ENGINE,
                            TTS_RATE, TTS_VOICE, WAKE_WORDS)
from huzaifa.textutil import URDU_DIGITS, strict_true
from huzaifa.logsetup import _Tee, print_private, redact, setup_logging

# Contacts ka data (CONTACTS dict, load/save, number nikalna) ab huzaifa/contacts.py mein. CONTACTS wahi ek dict
# hai (import se wohi object), main() mein single-instance check ke baad load_contacts() se bharti hai.
from huzaifa.contacts import CONTACTS, extract_phone_numbers, find_contact, load_contacts, save_contacts

# Haan/nahi (YES_WORDS, YES_EXTRA_WORDS, NO_WORDS, CONFIRM_TIMEOUT) ab huzaifa/confirm.py mein (neeche import).
FOLLOWUP_TIMEOUT = 8  # "Ji, boliye?" ke baad itne second mein bolna shuru na karein to cancel
# CHAT_HISTORY ab huzaifa/brain.py mein (neeche "dimagh" wale hisse mein import): wahi EK list.

pyautogui.FAILSAFE = True  # mouse ko screen ke kone mein le jayen to sab ruk jayega


# ----------------------------------------------------------------- log file
# LOG_FILE / LOG_* constants, _LogFile, _Tee aur setup_logging() ab huzaifa/logsetup.py mein (upar import).


# redact() aur print_private() ab huzaifa/logsetup.py mein (upar import).


def plan_for_log(plan) -> str:
    """AI ke plan ka sirf dhancha: kaam ka naam, fields ke naam, aur mode (volume/media/power wala).
    Message, contact, number, text, task, URL, reply jaisi values kabhi nahi."""
    if not isinstance(plan, dict):
        return f"[plan nahi: {type(plan).__name__}]"
    action = plan.get("action")
    action = action if isinstance(action, str) and action in ALLOWED_ACTIONS else redact(action)
    mode = plan.get("mode")
    mode = f", mode={mode}" if isinstance(mode, str) and mode.isalpha() and len(mode) <= 12 else ""
    return f"action={action}{mode}, fields={sorted(str(k) for k in plan)}"


# ----------------------------------------------------------------- awaaz
# Saari awaaz (TTS) ab huzaifa/tts.py mein: speak(), _speak(), engines, SPEAK_LOCK, _CONFIRMING, PRIVACY_NOTICE,
# looks_private() aur voice_test(). SPEAK_LOCK aur _CONFIRMING wahi ek ek object hain (import se).
from huzaifa.tts import SPEAK_LOCK, _CONFIRMING, _speak, prewarm_voice, speak, stop_speaking, voice_test  # noqa: E402

# Interface (huzaifa/ui/index.html) ka local server: sirf 127.0.0.1 par, khufiya token ke saath (huzaifa/ui_server.py)
from huzaifa import ui_server  # noqa: E402
UI_POLL_SECONDS = 2  # interface chal raha ho to naam ke intezar mein itne second baad likhi command / mic band dekho

# ----------------------------------------------------------------- sunna
# Sunna/pehchanna ab huzaifa/speech.py mein: GOOGLE_TIMEOUT, GOOGLE_SPEECH_ENDPOINT, recognizer, recognize(),
# listen(), internet ka paigham (_internet_down sirf wahin), MIC_RETRY_DELAYS aur _mic_problem().
# recognizer wahi EK object hai (import se), is liye operation_timeout/calibration ki tabdeeli wahan bhi lagti hai.
from huzaifa.speech import _mic_problem, listen, recognize, recognizer  # noqa: E402


# ----------------------------------------------------------------- local wake word
# Local wake word ab huzaifa/wakeword.py mein: WAKE_MODEL_FILE (wahi path), LocalWakeWord aur load_wake_word().
# Wahan bhi speech.py wala wahi EK recognizer istemal hota hai (koi naya nahi).
from huzaifa.wakeword import WAKE_MODEL_FILE, LocalWakeWord, load_wake_word  # noqa: E402, F401


# ----------------------------------------------------------------- haan/nahi (confirmation)
# confirm(), _ask_yes_no(), is_clear_yes(), YES_WORDS, YES_EXTRA_WORDS, NO_WORDS aur CONFIRM_TIMEOUT ab
# huzaifa/confirm.py mein. Wahan _CONFIRMING (tts) aur recognizer (speech) wahi EK EK object hain.
from huzaifa.confirm import (CONFIRM_TIMEOUT, NO_WORDS, YES_EXTRA_WORDS, YES_WORDS,  # noqa: E402, F401
                             _ask_yes_no, confirm, is_clear_yes, set_typed_mode)


# ----------------------------------------------------------------- dimagh (Ollama)
# Ollama wala hissa ab huzaifa/brain.py mein: CHAT_HISTORY (wahi EK list), SYSTEM_PROMPT, KEYWORD_ACTIONS,
# expected_action(), BrainResponseError, _ask_brain() aur check_ollama(). ask_brain() yahin rehta hai,
# kyunke woh plan_for_log() (aur us ke zariye ALLOWED_ACTIONS) istemal karta hai.
from huzaifa.brain import (CHAT_HISTORY, KEYWORD_ACTIONS, SYSTEM_PROMPT, BrainResponseError,  # noqa: E402, F401
                           _ask_brain, brain_label, check_ollama, expected_action)


def ask_brain(command: str) -> dict:
    plan = _ask_brain(command)
    expected = expected_action(command)
    if expected and plan.get("action") != expected:
        print_private(f"(AI ne '{plan.get('action')}' samjha, '{expected}' ke ishare se dobara pooch raha hoon)",
                      f"(AI ne {plan_for_log(plan)} samjha, '{expected}' ke ishare se dobara pooch raha hoon)")
        CHAT_HISTORY[-2:] = []  # ghalat jawab yaad na rakho
        plan = _ask_brain(f'{command}\n(Hint: the correct action is "{expected}".)', remember_as=command)
    return plan


# ----------------------------------------------------------------- kaam (actions)
# find_contact, CONTACTS_FILE, normalize_number, _NUMBER_RUN, _phone_from_digits aur extract_phone_numbers ab
# huzaifa/contacts.py mein (upar import).


def spoken_number(number: str) -> str:
    """Number ko ek ek digit bolwao: '923001234567' -> '0 3 0 0, 1 2 3, 4 5 6 7'."""
    local = "0" + number[2:] if number.startswith("92") and len(number) == 12 else number
    groups = [local[:4], local[4:7], local[7:]] if len(local) == 11 else [local]
    return ", ".join(" ".join(g) for g in groups if g)


# _contacts_save_blocked, load_contacts() aur save_contacts() ab huzaifa/contacts.py mein (upar import).
# _contacts_save_blocked sirf usi module ke andar istemal hota hai, is liye yahan import nahi.


def save_contact(name: str, number: str, command: str = ""):
    name = (name or "").lower().strip()
    # Number jumle se khud nikalo (AI lambe numbers mein ghalti kar sakta hai), na mile to AI wala
    # Pehle jumle mein se SIRF ek saaf phone number; na mile to AI wala (wohi sakht jaanch). Saare digits
    # jor kar nahi (waqt jaise "2 baje" ya doosre number number mein na milein).
    found = extract_phone_numbers(command)
    if len(found) > 1:
        speak("Jumle mein ek se zyada number mile, is liye save nahi kiya. Sirf ek number dobara boliye.")
        return
    if not found:
        found = extract_phone_numbers(number)
    number = next(iter(found)) if len(found) == 1 else None
    if not name:
        speak("Kis naam se save karun, ye samajh nahi aaya.")
        return
    if not number:
        speak(f"{name} ka number samajh nahi aaya. Poora number boliye, jaise zero teen sau, phir baaqi digits.",
              sensitive=True)
        return
    note = f"{name} pehle se save hai, us ka number badal kar " if name in CONTACTS else f"{name} ka number "
    if not confirm(f"{note}{spoken_number(number)} save karun?", sensitive=True):
        speak("Theek hai, save nahi kiya.")
        return
    updated = dict(CONTACTS)
    updated[name] = number
    try:  # pehle file mein; kamyab ho tabhi memory badlo
        save_contacts(updated)
    except Exception as e:
        print(f"(Contact save nahi ho saka: {e})")
        speak("Contact save nahi ho saka. Purani contacts file waisi hi hai.")
        return
    CONTACTS[name] = number
    speak(f"{name} ka number save ho gaya. Ab aap {name} ko message ya call kar sakte hain.", sensitive=True)


def delete_contact(name: str):
    who, _ = find_contact(name)
    if not who:
        speak(f"{name} contacts mein nahi mila.", sensitive=True)
        return
    if not confirm(f"{who} ka number contacts se hata dun?", sensitive=True):
        speak("Theek hai, nahi hataya.")
        return
    updated = dict(CONTACTS)
    del updated[who]
    try:  # pehle file mein; kamyab ho tabhi memory badlo
        save_contacts(updated)
    except Exception as e:
        print(f"(Contact hata nahi saka: {e})")
        speak("Contact hata nahi saka. Purani contacts file waisi hi hai.")
        return
    del CONTACTS[who]
    speak(f"{who} ka number hata diya.", sensitive=True)


# --- Enter dabane se pehle pakki jaanch: sahi window, sahi message ---
# Windows API (_user32/_kernel32, restype/argtypes, foreground_window, window_rect, clipboard snapshot/restore,
# is_same_window) ab huzaifa/winapi.py mein. Import JAAN BOOJH KAR isi jagah hai jahan pehle ye definitions
# shuru hoti thin, taake shuru hone ki tarteeb (pyautogui ke baad) pehle jaisi rahe. Ek hi shared copy.
from huzaifa.winapi import (_clipboard_restore, _clipboard_snapshot, _kernel32, foreground_window,  # noqa: E402
                            is_same_window, window_rect)

# WhatsApp (whatsapp_open, whatsapp_message, whatsapp_call aur un ke helpers) ab huzaifa/actions/whatsapp.py
# mein. Import winapi ke BAAD, taake winapi pehle ki tarah isi jagah (yahin se) pehli dafa load ho.
from huzaifa.actions.whatsapp import (click_image, is_same_whatsapp, is_whatsapp_window,  # noqa: E402, F401
                                      read_whatsapp_box, send_if_whatsapp_ready, whatsapp_call,
                                      whatsapp_message, whatsapp_open)


# _RECT, window_rect, clipboard ki argtypes/restype, _CLIP_SKIP, _open_clipboard, _clipboard_snapshot aur
# _clipboard_restore ab huzaifa/winapi.py mein (upar import).


# strict_true ab huzaifa/textutil.py se (upar import)

# System ke kaam (open_app, type_text, youtube, volume, media, screenshot, power aur un ke helpers/constants)
# ab huzaifa/actions/system.py mein. open_website() yahin hai (FIXED_REPLIES istemal karta hai). fixed_reply()
# APP_COMMANDS, MEDIA_KEYS aur _volume_level isi import se leta hai.
from huzaifa.actions.system import (APP_COMMANDS, MEDIA_KEYS, SEARCH_EXES, TERMINAL_EXES,  # noqa: E402, F401
                                    _search_is_active, _short_window_name, _volume_level, _wait_for_search,
                                    media, open_app, power, screenshot, type_text, volume, youtube)

# Coding agent (_coding_folder, _coding_folder_problem, coding_task) ab huzaifa/actions/coding.py mein.
from huzaifa.actions.coding import _coding_folder, _coding_folder_problem, coding_task  # noqa: E402, F401

# Ollama ke baghair chand tay shuda seedhi commands (WhatsApp/Chrome/Notepad kholna, laptop lock): sirf plan deta
# hai; plan run() ke usi raaste (ALLOWED_ACTIONS, hifazati shartein, fixed_reply, handlers) se guzarta hai.
from huzaifa.local_commands import local_plan  # noqa: E402

# Sawal ka jawab ("kaise banta hai", "google se pata karo"): Gemini + free web nataij, tafseel interface mein
from huzaifa.actions.ask import ask_question  # noqa: E402

# "Bana kar do": Gemini naya chhota project likhta hai, naye folder mein rakh kar browser/Explorer mein (chalata nahi)
from huzaifa.actions.build import build_project  # noqa: E402

# Laptop control: folder, file dhoondna, settings, brightness, battery, windows, app band karna, dark/light mode
from huzaifa.actions.laptop import (battery, brightness, close_app, find_file, open_folder,  # noqa: E402
                                    open_settings, theme, window)

# Yaaddasht: sirf laptop par (%LOCALAPPDATA%\Huzaifa\memory.json); yaad/bhool wali commands bina AI ke
# Screen dekh kar: sawal (screen_ask) aur qadam ba qadam kaam (screen_task); har session pehli dafa ijazat
from huzaifa.actions import screen as screen_agent  # noqa: E402

# Code push (GitHub): pehle hifazati jaanch, masla ho to batao + poocho "theek karun?", phir tasdeeq ke baad push
from huzaifa.actions.git_push import git_push  # noqa: E402
from huzaifa.actions.memory import add_many, forget, memory_items, memory_plan, recall, remember  # noqa: E402


def open_website(url):
    """Website kholne se pehle haan/nahi. URL mein niji baat ho sakti hai, is liye sawal offline awaaz mein
    (sensitive=True). Haan na ho (nahi, timeout, ghair wazeh, error) to website nahi khulti."""
    url = url.strip() if isinstance(url, str) else ""
    if not url:
        speak("Kaunsi website kholni hai, ye samajh nahi aaya.")
        return
    full = url if url.startswith("http") else "https://" + url  # pehle jaisa
    if not confirm(f"Ye website kholun: {full}?", sensitive=True):
        speak("Theek hai, website nahi kholi.")
        return
    webbrowser.open(full)
    speak(FIXED_REPLIES["open_website"])


def weather(city: str):
    city = (city or CONFIG.get("city", "")).strip()
    data = requests.get(f"https://wttr.in/{urllib.parse.quote(city)}?format=j1", timeout=15).json()
    now = data["current_condition"][0]
    today = data["weather"][0]
    # Shehar na bataya ho to wttr.in IP se jagah ka andaza lagata hai: wo jagah online awaaz mein na bolo
    where = f"{city} mein abhi" if city else "Abhi"
    speak(f"{where} {now['temp_C']} degree hai, {now['weatherDesc'][0]['value'].strip()}. "
          f"Aaj zyada se zyada {today['maxtempC']} aur kam se kam {today['mintempC']} degree.")


# ----------------------------------------------------------------- reminders
# Reminders ab huzaifa/reminders.py mein: REMINDERS_FILE (wahi path), REMINDERS_LOCK (wahi EK lock), load/save,
# waqt nikalna, add_reminder(), _check_reminders() aur reminder_loop(). Wahan SPEAK_LOCK/_CONFIRMING tts wale
# wahi objects hain (L-G). Thread pehle ki tarah main() hi shuru karta hai.
from huzaifa.reminders import (NUMBER_WORDS, REMINDERS_FILE, REMINDERS_LOCK, _check_reminders,  # noqa: E402, F401
                               _load_reminders, _reminder_due_time, _save_reminders, add_reminder,
                               parse_reminder_time, reminder_loop, reminder_time)


# In kaamon par AI ka jawab (jis mein search query / URL hota hai) nahi, ye tay shuda paigham bola jata hai
FIXED_REPLIES = {
    "google_search": "Theek hai, Google par search khol raha hoon.",
    "youtube": "Theek hai, YouTube khol raha hoon.",
    "open_website": "Theek hai, website khol raha hoon.",
    "whatsapp_open": "Theek hai, WhatsApp khol raha hoon.",
    "open_app": "Theek hai, app khol raha hoon.",  # sirf list wali app (search wali par haan/nahi pehle)
    "volume:up": "Awaaz barha di.",
    "volume:down": "Awaaz kam kar di.",
    "volume:mute": "Theek hai, mute ka button daba diya.",
    "volume:set": "Theek hai, volume set kar diya.",
    "volume": "Theek hai.",
    "media:playpause": "Theek hai.",
    "media:next": "Agla gaana laga raha hoon.",
    "media:previous": "Pichla gaana laga raha hoon.",
    "media": "Theek hai.",
    "power:lock": "Theek hai, laptop lock kar raha hoon.",
}


def fixed_reply(action: str, plan: dict):
    """Kaam ke liye tay shuda paigham (AI ka apna jawab nahi): pehle "kaam:mode", phir "kaam". Na ho to None.
    Search wali app (list mein nahi) par None: wahan haan/nahi se pehle "khol raha hoon" nahi bolna."""
    if action == "open_app" and str(plan.get("app", "")).lower().strip() not in APP_COMMANDS:
        return None
    if action == "open_website":  # pehle haan/nahi; "khol raha hoon" open_website() khulne ke baad bolta hai
        return None
    mode = plan.get("mode")
    media_mode = plan.get("mode", "playpause")  # run() bhi media() ko yahi default deta hai
    if action == "media" and not (isinstance(media_mode, str) and media_mode in MEDIA_KEYS):
        return None  # anjaan media mode: pehle "Theek hai" na bolo, media() khud "samajh nahi aayi" kehta hai
    if action == "volume" and mode == "set" and _volume_level(plan.get("level")) is None:
        return None  # level ghalat: pehle "set kar diya" na bolo, volume() khud sahi wajah batata hai
    if isinstance(mode, str) and f"{action}:{mode}" in FIXED_REPLIES:
        return FIXED_REPLIES[f"{action}:{mode}"]
    if action == "power":  # shutdown/restart/cancel ka paigham power() khud deta hai
        return None
    return FIXED_REPLIES.get(action)

# run() sirf yahi kaam chalata hai (SYSTEM_PROMPT wale actions). Is ke ilawa AI kuch bhi de: kuch nahi.
ALLOWED_ACTIONS = {
    "whatsapp_open", "whatsapp_message", "whatsapp_call", "open_app", "open_website", "google_search",
    "youtube", "volume", "media", "screenshot", "power", "reminder", "weather", "coding_task",
    "type_text", "time", "exit", "save_contact", "delete_contact", "chat", "ask", "build",
    "open_folder", "find_file", "settings", "brightness", "battery", "window", "close_app", "theme",
    "remember", "recall", "forget", "screen_ask", "screen_task", "git_push",
}


def run(command: str) -> bool:
    """Command chalao. False wapas aaye to program band."""
    if isinstance(sys.stdout, _Tee):
        sys.stdout.log_only(f"(Command: {redact(command)})")
    ui_server.message("me", command)  # interface par (sirf is laptop par, kisi file mein nahi)
    ui_server.state("thinking", "")
    try:
        plan = local_plan(command)  # poora jumla tay shuda list se mile to Ollama ki zaroorat nahi
        if plan is None:
            plan = memory_plan(command)  # "yaad rakho / bhool jao / kya yaad hai": niji, bina AI
        if plan is not None:
            print(f"(Offline command: {plan.get('action')})")
        else:
            plan = ask_brain(command)  # baaqi sab pehle ki tarah Ollama se
    except BrainResponseError as e:
        print(f"({e})")
        speak("Command samajhne mein masla hua. Dobara boliye.")
        return True
    except requests.RequestException:
        speak("Ollama se rabta nahi ho raha. Check karein ke Ollama chal raha hai.")
        return True
    except Exception as e:  # koi aur anjaana masla: Huzaifa band na ho, aur koi kaam na chale
        print(f"(Command samajhne mein masla: {e})")
        traceback.print_exc()
        speak("Command samajhne mein masla hua. Dobara boliye.")
        return True

    action = plan.get("action", "chat")
    reply = plan.get("reply", "")
    # Hifazat: sirf jaane pehchane kaam. AI koi aur naam de to kuch na karo, aur us ka (shayad jhoota)
    # "ho gaya" wala jawab bhi na sunao.
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        print_private(f"(Plan: {json.dumps(plan, ensure_ascii=False, default=str)})", f"(Plan: {plan_for_log(plan)})")
        print_private(f"(Na-maloom kaam '{action}', kuch nahi kiya)", f"(Na-maloom kaam {redact(action)}, kuch nahi kiya)")
        speak("Maaf kijiye, ye kaam samajh nahi aaya.")
        return True
    # Hifazat: "band karo" ka matlab laptop band karna tabhi hai jab laptop/computer ka zikr ho.
    # Warna ("YouTube/gaana/music band karo" jaisi ghalat samjhi command) koi kaam nahi: na laptop band, na
    # Huzaifa band. Huzaifa sirf saaf "exit" action par band hota hai.
    if action == "power" and plan.get("mode") in ("shutdown", "restart") and not re.search(
            r"laptop|computer|pc\b|system|shut\s*down|restart|لیپ ?ٹاپ|کمپیوٹر|سسٹم|شٹ ?ڈاؤن|ری ?سٹارٹ",
            command.lower()):
        print_private(f"(Plan: {json.dumps(plan, ensure_ascii=False)})", f"(Plan: {plan_for_log(plan)})")
        print("(Shutdown/restart ka saaf irada nahi tha (laptop/computer ka zikr nahi), koi kaam nahi kiya)")
        speak("Maaf kijiye, ye command samajh nahi aayi.")
        return True
    print_private(f"(Plan: {json.dumps(plan, ensure_ascii=False)})", f"(Plan: {plan_for_log(plan)})")

    if action == "exit":
        speak("Allah Hafiz!")  # AI ka apna jawab nahi: us mein kuch bhi ho sakta hai
        return False
    if action == "time":
        now = datetime.datetime.now()
        speak(f"Abhi {now.strftime('%I:%M %p')} baje hain, tareekh {now.strftime('%d %B %Y')} hai.")
        return True

    # AI ka apna jawab (jis mein query, URL, message, contact ya koi niji baat ho sakti hai) online awaaz ko
    # kabhi nahi: kaamon par tay shuda paigham (FIXED_REPLIES), sirf chat ka jawab, aur wo bhi offline.
    # Baaqi kaamon (WhatsApp message/call, reminder, mausam, contacts, type_text, coding...) ka paigham
    # un ka function khud deta hai.
    fixed = fixed_reply(action, plan)
    if fixed:
        speak(fixed)
    elif action == "chat" and reply:
        # chat ka jawab pichhli baaton (jaise bheja gaya message) ya contacts ke naam dohra sakta hai: offline
        speak(str(reply), sensitive=True)

    try:
        if action == "whatsapp_open":
            whatsapp_open()
        elif action == "whatsapp_message":
            whatsapp_message(plan.get("contact", ""), plan.get("message", ""))
        elif action == "whatsapp_call":
            whatsapp_call(plan.get("contact", ""), strict_true(plan.get("video", False)))
        elif action == "open_app":
            open_app(plan.get("app", ""))
        elif action == "open_website":
            open_website(plan.get("url", ""))
        elif action == "google_search":
            webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(plan.get("query", "")))
        elif action == "youtube":
            youtube(plan.get("query", ""), plan.get("play", True))  # youtube() khud sakhti se parhta hai
        elif action == "volume":
            volume(plan.get("mode", "up"), plan.get("level"))
        elif action == "media":
            media(plan.get("mode", "playpause"))
        elif action == "screenshot":
            screenshot()
        elif action == "power":
            power(plan.get("mode", ""))
        elif action == "reminder":
            add_reminder(plan, command)
        elif action == "weather":
            weather(plan.get("city", ""))
        elif action == "save_contact":
            save_contact(plan.get("name", ""), str(plan.get("number", "")), command)
        elif action == "delete_contact":
            delete_contact(plan.get("name", ""))
        elif action == "coding_task":
            coding_task(plan.get("task", command))
        elif action == "type_text":
            type_text(plan.get("text", ""))
        elif action == "ask":
            ask_question(plan, command)
        elif action == "build":
            build_project(plan, command)
        elif action == "open_folder":
            open_folder(plan.get("folder", ""))
        elif action == "find_file":
            find_file(plan.get("name", ""))
        elif action == "settings":
            open_settings(plan.get("page", "home"))
        elif action == "brightness":
            brightness(plan.get("mode", "up"), plan.get("level"))
        elif action == "battery":
            battery()
        elif action == "window":
            window(plan.get("mode", ""))
        elif action == "close_app":
            close_app(plan.get("app", ""))
        elif action == "theme":
            theme(plan.get("mode", ""))
        elif action == "remember":
            remember(plan.get("fact", ""))
        elif action == "recall":
            recall(plan.get("query", command))
        elif action == "forget":
            forget(plan.get("query", ""), strict_true(plan.get("all", False)))
        elif action == "screen_ask":
            screen_agent.screen_ask(plan.get("question", ""), command)
        elif action == "screen_task":
            screen_agent.screen_task(plan.get("task", ""), command)
        elif action == "git_push":
            git_push(plan.get("project", ""), plan.get("message", ""))
        elif action == "chat" and not reply:
            speak("Ji?")
    except Exception as e:
        speak("Ye kaam karte hue masla aa gaya.")
        print(f"(Error: {e})")
        traceback.print_exc()  # poori tafseel log file mein
    return True


# ----------------------------------------------------------------- main loop
# check_ollama() ab huzaifa/brain.py mein (upar "dimagh" wale hisse mein import).


def check_setup():
    """Shuru mein chhoti si jaanch: jo cheez adhoori ho uski warning."""
    dummy = [n for n, num in CONTACTS.items() if str(num).endswith("1234567")]
    if dummy:
        print_private(f"(Note: contacts.json mein in ke numbers abhi namoona hain: {', '.join(dummy)}. Asal numbers likhein.)",
                      f"(Note: contacts.json mein {len(dummy)} number abhi namoona hain. Asal numbers likhein.)")
    for key in ("call_steps", "video_call_steps"):
        for img in CONFIG.get(key, []):
            if not (BASE / "images" / img).exists():
                print(f"(Note: images\\{img} nahi hai. Is ke baghair WhatsApp call ka button khud dabana parega. README step 6 dekhein.)")


# Naam se pehle ye chhote alfaaz chal sakte hain: "Hey Huzaifa", "Acha Huzaifa", "Suno Huzaifa"
WAKE_PREFIXES = ["hey", "hay", "hi", "hello", "ok", "okay", "acha", "achha", "accha", "acchha", "suno", "sunno",
                 "oye", "oy", "ae", "ay", "yaar", "اے", "ہے", "ہائے", "ہیلو", "سنو", "اچھا", "اوئے", "یار"]
_WAKE_ALT = "|".join(re.escape(w) for w in sorted(WAKE_WORDS, key=len, reverse=True))
_PREFIX_ALT = "|".join(re.escape(p) for p in sorted(WAKE_PREFIXES, key=len, reverse=True))
# Naam sirf shuru mein: zyada se zyada 2 chhote alfaaz pehle, phir naam (aage ke harf jaise "huzaifah" bhi)
_WAKE_AT_START = re.compile(rf"^[\s\W]*(?:(?:{_PREFIX_ALT})[\s\W]+){{0,2}}(?:{_WAKE_ALT})\w*")


def extract_command(heard: str):
    """Naam jumle ke SHURU mein ho (ya "hey/acha/suno" ke baad) to us ke baad ka hissa command.
    "Kal Huzaifa ne kaha tha..." jaise jumle mein naam beech mein hai: None (command nahi)."""
    low = heard.lower()
    m = _WAKE_AT_START.match(low)
    if not m:
        return None
    return low[m.end():].strip(" ,.،!?؟۔")


GREETING = "Assalam o Alaikum! Aap kaise hain? Main kaam ke liye tayyar hoon, bataiye kya karna hai."

# Baat-cheet mode: boli hui command ke jawab ke baad itne second naam ke baghair agli command suni jati hai
# (config "followup_seconds", 0 = band). Itne second mein bolna SHURU na karein to wapas naam ka intezar.
try:
    FOLLOWUP_SECONDS = max(0, min(15, int(CONFIG.get("followup_seconds", 6))))
except (TypeError, ValueError):
    FOLLOWUP_SECONDS = 6
FOLLOWUP_MAX_TURNS = 5  # lagataar itni commands bina naam ke, phir dobara naam (shor se bachne ke liye)


def follow_up() -> bool:
    """Jawab ke baad naam ke baghair agli command. False = Huzaifa band (exit). Mic band ho, likhi command
    aa gayi ho ya koi awaaz na aaye to chupchap wapas aam (naam wale) intezar mein."""
    for _ in range(FOLLOWUP_MAX_TURNS):
        if not FOLLOWUP_SECONDS or TEXT_MODE or ui_server.mic_muted.is_set() or not ui_server.commands.empty():
            return True
        ui_server.state("listening", "Aur kuch? Naam ke baghair boliye…")
        try:
            heard = listen(phrase_limit=12, timeout=FOLLOWUP_SECONDS)
        except Exception as e:  # mic ka masla: main loop apne tareeqe se sambhalta hai
            print(f"(Baat-cheet mein sunne ka masla: {e})")
            return True
        if not heard:
            return True
        command = extract_command(heard)  # naam phir bhi liya ho to us ke baad ka hissa
        command = (heard if command is None else command).strip(" ,.،!?؟۔")
        if len(command) < 3:
            continue
        if not run(command):
            return False
    return True


def _common_phrases() -> list:
    """Aam, tay shuda (bina niji data) jumle: shuru mein background mein in ki Urdu awaaz tayyar (tezi)."""
    return [GREETING, "Ji, boliye?", *dict.fromkeys(FIXED_REPLIES.values()), "Ji?", "Allah Hafiz!",
            "Maaf kijiye, ye kaam samajh nahi aaya.", "Maaf kijiye, ye command samajh nahi aayi.",
            "Command samajhne mein masla hua. Dobara boliye.", "Ye kaam karte hue masla aa gaya.",
            "Theek hai, bana raha hoon. Thora sa waqt lagega.", "Theek hai, tabdeeli kar raha hoon.",
            "Browser mein khol diya hai.", "Folder khol diya hai."]


def main():
    CONTACTS.update(load_contacts())  # mutex ke baad: doosri (ruki hui) copy kharab file ki copy na banaye
    check_setup()
    if not TEXT_MODE:  # background: aam jumlon ki Urdu awaaz pehle se tayyar, taake pehli dafa bhi foran bolein
        threading.Thread(target=prewarm_voice, args=(_common_phrases(),), daemon=True, name="voice-prewarm").start()
    if not TEXT_MODE and ui_server.start():  # interface pehle khule, taake Ollama/mic ka intezar wahan dikhe
        ui_server.set_stop_handler(lambda: (stop_speaking(), screen_agent.stop()))  # ROKO: awaaz + screen agent
        ui_server.set_memory_handler(add_many)  # Yaaddasht ke dabbe se ek saath kai baatein
        ui_server.info(brain=brain_label(), voice=TTS_VOICE, engine=TTS_ENGINE,
                       wake=", ".join(WAKE_WORDS[:3]), confirm=bool(CONFIRM), log=bool(CONFIG.get("log_enabled", True)),
                       memory=memory_items())  # yaaddasht sirf is laptop ke interface ko
        ui_server.state("thinking", "Shuru ho raha hoon…")
    check_ollama()
    threading.Thread(target=reminder_loop, daemon=True).start()
    if not TEXT_MODE:
        attempt = 0
        while True:  # mic abhi tayyar na ho (maslan laptop on hote waqt) to thori der baad phir koshish
            try:
                with sr.Microphone() as source:
                    print("(Kamre ka shor naap raha hoon, 1 second khamosh rahein...)")
                    recognizer.adjust_for_ambient_noise(source, duration=1)
                break
            except (OSError, AttributeError) as e:
                if not _mic_problem(e, attempt):
                    print("(Mic laga kar dobara chalayen, ya TEST_TEXT_MODE.bat se type kar ke chalayen.)")
                    speak("Microphone nahi mil raha. Mic laga kar mujhe dobara chalayen.")
                    return
                attempt += 1
        print(f'(Command ke liye pehle "{NAME}" kahein, ya interface mein likh dein.)')
        speak(GREETING)
    else:
        speak(f"{NAME} text mode mein tayyar hai. Command type karein (wake word ki zaroorat nahi).")

    wake = None if TEXT_MODE else load_wake_word()
    mic_failures = 0
    while True:
        typed = ui_server.next_command()  # interface mein likhi command: naam ki zaroorat nahi, wohi run() raasta
        if typed:
            set_typed_mode(True)  # haan/nahi ka jawab bhi interface se likha hua (mic nahi)
            try:
                if not run(typed):
                    break
            finally:
                set_typed_mode(False)
            continue
        if ui_server.mic_muted.is_set():  # interface se mic band: sunna nahi, sirf likhi command ka intezar
            ui_server.state("muted")  # likhi command ke jawab ke baad bhi "mic band" dikhe (wohi haalat ho to kuch nahi)
            time.sleep(0.2)
            continue
        try:
            if wake:
                heard = recognize(wake.wait())
            elif ui_server.enabled():  # thori thori der baad wapas aao, taake likhi command / mic band dikhe
                heard = listen(phrase_limit=8, timeout=UI_POLL_SECONDS, ui_state="idle")
            else:
                heard = listen(phrase_limit=8)
        except (OSError, AttributeError) as e:  # mic nikal gaya / device nahi mila
            if not _mic_problem(e, mic_failures):
                speak("Microphone nahi mil raha, is liye main sunna band kar raha hoon. "
                      "Mic laga kar mujhe dobara chalayen.")
                return  # exit 0: START_JARVIS.bat dobara chalane ka loop nahi chalata
            mic_failures += 1
            continue
        if mic_failures:
            mic_failures = 0
            print("(Microphone wapas mil gaya)")
            speak("Microphone wapas mil gaya.")
        if not heard:
            continue
        if TEXT_MODE:
            command = heard
        else:
            command = extract_command(heard)
            if command is None:
                if wake:  # local model ne naam suna lekin Google ki likhai mein naam nahi mila
                    print('(Naam nahi mila. Agar aap ne naam liya tha, to upar "Suna" mein jis tarah '
                          'likha hai wo lafz config.json ke wake_words mein daal dein.)')
                continue  # naam nahi liya, ignore
            if len(command) < 3:
                speak("Ji, boliye?")
                try:  # 8 s mein bolna shuru na karein to cancel: der se aane wali awaaz command na bane
                    command = listen(phrase_limit=12, timeout=FOLLOWUP_TIMEOUT)
                except Exception as e:
                    print(f"(Command sunne mein masla: {e})")
                    command = ""
                if not command:
                    print("(Waqt par koi command nahi mili, cancel)")
                    continue
        if not run(command):
            break
        if not TEXT_MODE and not follow_up():  # baat-cheet: jawab ke baad naam ke baghair agli command
            break
    ui_server.state("offline", "Huzaifa band ho gaya")
    time.sleep(0.3)  # page tak aakhri haalat pahunch jaye


_INSTANCE_MUTEX_NAME = "Local\\HuzaifaVoiceAssistant_SingleInstance"
_instance_mutex = None  # mutex ka handle: Huzaifa band hone tak zinda rahe (Windows band hone par khud chhorta hai)


def acquire_single_instance() -> bool:
    """Ek waqt mein sirf ek Huzaifa. Pehli copy Windows ka naam wala mutex banati hai; doosri ko wo pehle
    se mila to False. Mutex ban hi na sake to bhi False (hifazat: do copies ka khatra na lo)."""
    global _instance_mutex
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        ctypes.set_last_error(0)
        handle = k32.CreateMutexW(None, False, _INSTANCE_MUTEX_NAME)
        error = ctypes.get_last_error()
        if not handle:
            print(f"(Single-instance mutex nahi ban saka, Windows error {error})")
            return False
        if error == 183:  # ERROR_ALREADY_EXISTS: Huzaifa pehle se chal raha hai
            k32.CloseHandle(handle)
            return False
        _instance_mutex = handle
        return True
    except Exception as e:
        print(f"(Single-instance check mein masla: {e})")
        return False


if __name__ == "__main__":
    try:
        if "--voice-test" in sys.argv:
            voice_test()
        else:
            # Sab se pehle: doosri copy na mic khole, na bole, na log/reminders chhooe
            if not acquire_single_instance():
                print(f"\n{NAME} pehle se chal raha hai (ya check nahi ho saka), is liye ye doosri copy band ho rahi hai.")
                print("Pehli copy ki window band karke dobara chalayen.")
                sys.exit(0)  # 0: START_JARVIS.bat isay dobara chalane ka loop nahi chalata
            setup_logging()
            main()
    except KeyboardInterrupt:
        print("\nBand kar diya.")
