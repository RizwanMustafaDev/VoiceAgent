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
# extract_phone_numbers / find_contact / save_contacts ab contact_actions.py istemal karta hai; yahan sirf purane
# references ke liye (re-export).
from huzaifa.contacts import CONTACTS, extract_phone_numbers, find_contact, load_contacts, save_contacts  # noqa: F401
from huzaifa.contacts import CONTACTS_UNAVAILABLE  # M1/M2: contacts ki list maloom hai ya nahi (startup notice)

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
from huzaifa.speech import _mic_problem, listen, recognize, recognizer  # noqa: E402, F401
# STT P-1: markazi awaaz ki ijazat (rajamandi + local wake word + contacts + safety lock)
from huzaifa.speech import (lock_voice, set_console_input, set_wake_ready, typed_console,  # noqa: E402
                            voice_allowed, voice_block_reason)


# ----------------------------------------------------------------- local wake word
# Local wake word ab huzaifa/wakeword.py mein: WAKE_MODEL_FILE (wahi path), LocalWakeWord aur load_wake_word().
# Wahan bhi speech.py wala wahi EK recognizer istemal hota hai (koi naya nahi).
from huzaifa.wakeword import WAKE_MODEL_FILE, LocalWakeWord, load_wake_word  # noqa: E402, F401


# ----------------------------------------------------------------- haan/nahi (confirmation)
# confirm(), _ask_yes_no(), is_clear_yes(), YES_WORDS, YES_EXTRA_WORDS, NO_WORDS aur CONFIRM_TIMEOUT ab
# huzaifa/confirm.py mein. Wahan _CONFIRMING (tts) aur recognizer (speech) wahi EK EK object hain.
from huzaifa.confirm import (CONFIRM_TIMEOUT, NO_WORDS, YES_EXTRA_WORDS, YES_WORDS,  # noqa: E402, F401
                             _ask_yes_no, confirm, is_clear_yes, set_typed_mode)
from huzaifa.confirm import set_voice_command, voice_command_active  # noqa: E402  (M2 + voice action safety)


# ----------------------------------------------------------------- dimagh (Ollama)
# Ollama wala hissa ab huzaifa/brain.py mein: CHAT_HISTORY (wahi EK list), SYSTEM_PROMPT, KEYWORD_ACTIONS,
# expected_action(), BrainResponseError, _ask_brain() aur check_ollama(). ask_brain() yahin rehta hai,
# kyunke woh plan_for_log() (aur us ke zariye ALLOWED_ACTIONS) istemal karta hai.
from huzaifa.brain import (CHAT_HISTORY, KEYWORD_ACTIONS, SYSTEM_PROMPT, BrainResponseError,  # noqa: E402, F401
                           OllamaNotReady, _ask_brain, brain_label, check_ollama, expected_action,
                           forget_last_turn, start_ollama_init)


def ask_brain(command: str) -> dict:
    plan = _ask_brain(command)
    expected = expected_action(command)
    if expected and plan.get("action") != expected:
        print_private(f"(AI ne '{plan.get('action')}' samjha, '{expected}' ke ishare se dobara pooch raha hoon)",
                      f"(AI ne {plan_for_log(plan)} samjha, '{expected}' ke ishare se dobara pooch raha hoon)")
        forget_last_turn()  # ghalat jawab yaad na rakho (sirf isi koshish ki entries; pichli sahi baat nahi)
        plan = _ask_brain(f'{command}\n(Hint: the correct action is "{expected}".)', remember_as=command)
    return plan


# ----------------------------------------------------------------- kaam (actions)
# find_contact, CONTACTS_FILE, normalize_number, _NUMBER_RUN, _phone_from_digits aur extract_phone_numbers ab
# huzaifa/contacts.py mein (upar import).


# Contacts ke kaam (spoken_number, save_contact, delete_contact) ab huzaifa/actions/contact_actions.py mein (Batch A).
# Import isi jagah, jahan pehle ye functions bante the (modules ki tarteeb wahi: tts aur confirm upar pehle hi load).
from huzaifa.actions.contact_actions import delete_contact, save_contact, spoken_number  # noqa: E402, F401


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
# ab huzaifa/actions/system.py mein. open_website() aur google_search() huzaifa/actions/web.py mein. fixed_reply()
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
from huzaifa.actions.git_push import git_push, list_projects  # noqa: E402

# Live karna (server deploy): project ki LOCAL profile + apni scripts, guide ke wohi qadam, STOP shartein, rollback
from huzaifa.actions.deploy import deploy  # noqa: E402
from huzaifa.actions.memory import add_many, forget, memory_items, memory_plan, recall, remember  # noqa: E402
from huzaifa.actions.memory import memory_unavailable  # noqa: E402  (M2: startup notice)

# Subah ka khulasa (waqt, mausam, agli namaz, reminders) aur routines ("kaam shuru karo" = kai kaam ek saath)
from huzaifa.actions import routine  # noqa: E402
from huzaifa.actions.routine import brief_due_today, daily_brief, routine_plan, run_routine  # noqa: E402

# Relay: Claude Code ki report browser ki ChatGPT chat ko, aur agla prompt wapas (do haan/nahi; Enter hamesha aap)
from huzaifa.actions import relay  # noqa: E402

# Interface ki SKILLS list Registry se (Batch B; masla ho to None aur interface ki purani static list)
from huzaifa.agent.views import ui_skills  # noqa: E402

# Batch C: markazi ROKO (har kaam ka apna CancelToken) aur hifazati audit log (sirf metadata). Dono sirf standard
# library istemal karte hain (audit Registry ko function ke andar laata hai), is liye import ki tarteeb nahi badalti.
from huzaifa import audit, cancel  # noqa: E402


# Website kholna (haan/nahi ke baad) aur Google search ab huzaifa/actions/web.py mein (Batch A). Import isi jagah,
# FIXED_REPLIES se pehle (us mein website wala paigham web.OPEN_WEBSITE_REPLY se aata hai: ek hi jagah).
from huzaifa.actions.web import OPEN_WEBSITE_REPLY, google_search, open_website  # noqa: E402


# Mausam ab huzaifa/actions/weather.py mein: interface mein professional card + awaaz mein saaf jumla (wahi naam,
# is liye Registry binding aur purani do_action branch dono wese hi).
from huzaifa.actions.weather import weather  # noqa: E402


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
    "open_website": OPEN_WEBSITE_REPLY,  # "Theek hai, website khol raha hoon." (huzaifa/actions/web.py)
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
# Purani (haath se likhi) list: Registry ke naam is se bilkul barabar na hon to yahi istemal hoti hai.
LEGACY_ALLOWED_ACTIONS = {
    "whatsapp_open", "whatsapp_message", "whatsapp_call", "open_app", "open_website", "google_search",
    "youtube", "volume", "media", "screenshot", "power", "reminder", "weather", "coding_task",
    "type_text", "time", "exit", "save_contact", "delete_contact", "chat", "ask", "build",
    "open_folder", "find_file", "settings", "brightness", "battery", "window", "close_app", "theme",
    "remember", "recall", "forget", "screen_ask", "screen_task", "git_push", "git_projects", "deploy",
    "brief", "routine", "relay",
}

# Tool Registry (Phase 1, Qadam 2): naam Registry se, lekin SIRF jab legacy list se bilkul barabar hon. Import yahan,
# saare purane imports ke baad (tool_specs sirf standard library istemal karta hai, import ki tarteeb nahi badalti).
# Registry load na ho sake ya naamon mein koi kami/izafa/farq ho: purani list (Huzaifa pehle jaisa chalta hai).
try:
    from huzaifa.agent.tool_specs import REGISTRY  # noqa: E402
    _registry_names = set(REGISTRY.names())
except Exception as e:
    print(f"(Tool Registry load nahi hui, purani action list istemal ho rahi hai: {type(e).__name__})")
    _registry_names = None
if _registry_names == LEGACY_ALLOWED_ACTIONS:
    ALLOWED_ACTIONS = _registry_names
else:
    if _registry_names is not None:
        print(f"(Tool Registry ke naam purani list se mukhtalif hain, purani list istemal ho rahi hai: "
              f"kam {sorted(LEGACY_ALLOWED_ACTIONS - _registry_names)}, "
              f"zyada {sorted(_registry_names - LEGACY_ALLOWED_ACTIONS)})")
    ALLOWED_ACTIONS = LEGACY_ALLOWED_ACTIONS

# Handlers Registry ke saath (Phase 1, Qadam 3A): sirf jab Registry upar sahi load hui (naam barabar). Har adapter
# handler(plan, command) ki shakal mein purani do_action() branch wale bilkul wohi arguments aur defaults deta hai.
# Jorne mein koi bhi masla: Registry ke handlers band, sab kuch purane if/elif se (pehle jaisa).
_REGISTRY_OK = _registry_names is not None and _registry_names == LEGACY_ALLOWED_ACTIONS
if _REGISTRY_OK:
    try:
        REGISTRY.bind("volume", lambda plan, command: volume(plan.get("mode", "up"), plan.get("level")))
        REGISTRY.bind("media", lambda plan, command: media(plan.get("mode", "playpause")))
        REGISTRY.bind("screenshot", lambda plan, command: screenshot())
        REGISTRY.bind("brightness", lambda plan, command: brightness(plan.get("mode", "up"), plan.get("level")))
        REGISTRY.bind("battery", lambda plan, command: battery())
        # Qadam 3B
        REGISTRY.bind("open_app", lambda plan, command: open_app(plan.get("app", "")))
        REGISTRY.bind("open_folder", lambda plan, command: open_folder(plan.get("folder", "")))
        REGISTRY.bind("find_file", lambda plan, command: find_file(plan.get("name", "")))
        REGISTRY.bind("settings", lambda plan, command: open_settings(plan.get("page", "home")))
        REGISTRY.bind("window", lambda plan, command: window(plan.get("mode", "")))
        # Qadam 3C ("time" nahi: us ki do_action branch hi nahi, run() khud jawab deta hai)
        REGISTRY.bind("close_app", lambda plan, command: close_app(plan.get("app", "")))
        REGISTRY.bind("theme", lambda plan, command: theme(plan.get("mode", "")))
        REGISTRY.bind("type_text", lambda plan, command: type_text(plan.get("text", "")))
        REGISTRY.bind("power", lambda plan, command: power(plan.get("mode", "")))
        # Qadam 3D (23 actions). exit / time / chat nahi: run() inhein khud sambhalta hai, do_action mein branch nahi.
        REGISTRY.bind("whatsapp_open", lambda plan, command: whatsapp_open())
        REGISTRY.bind("whatsapp_message", lambda plan, command: whatsapp_message(plan.get("contact", ""),
                                                                                plan.get("message", "")))
        REGISTRY.bind("whatsapp_call", lambda plan, command: whatsapp_call(plan.get("contact", ""),
                                                                          strict_true(plan.get("video", False))))
        REGISTRY.bind("open_website", lambda plan, command: open_website(plan.get("url", "")))
        REGISTRY.bind("google_search", lambda plan, command: google_search(plan.get("query", "")))
        REGISTRY.bind("youtube", lambda plan, command: youtube(plan.get("query", ""), plan.get("play", True)))
        REGISTRY.bind("reminder", lambda plan, command: add_reminder(plan, command))
        REGISTRY.bind("weather", lambda plan, command: weather(plan.get("city", "")))
        REGISTRY.bind("save_contact", lambda plan, command: save_contact(plan.get("name", ""),
                                                                        str(plan.get("number", "")), command))
        REGISTRY.bind("delete_contact", lambda plan, command: delete_contact(plan.get("name", "")))
        REGISTRY.bind("coding_task", lambda plan, command: coding_task(plan.get("task", command)))
        REGISTRY.bind("ask", lambda plan, command: ask_question(plan, command))
        REGISTRY.bind("build", lambda plan, command: build_project(plan, command))
        REGISTRY.bind("remember", lambda plan, command: remember(plan.get("fact", "")))
        REGISTRY.bind("recall", lambda plan, command: recall(plan.get("query", command)))
        REGISTRY.bind("forget", lambda plan, command: forget(plan.get("query", ""),
                                                            strict_true(plan.get("all", False))))
        REGISTRY.bind("screen_ask", lambda plan, command: screen_agent.screen_ask(plan.get("question", ""), command))
        REGISTRY.bind("screen_task", lambda plan, command: screen_agent.screen_task(plan.get("task", ""), command))
        REGISTRY.bind("git_push", lambda plan, command: git_push(plan.get("project", ""), plan.get("message", "")))
        REGISTRY.bind("git_projects", lambda plan, command: list_projects())
        REGISTRY.bind("deploy", lambda plan, command: deploy(plan.get("project", ""),
                                                            strict_true(plan.get("new", False))))
        REGISTRY.bind("brief", lambda plan, command: daily_brief(greet=False))
        REGISTRY.bind("routine", lambda plan, command: run_routine(
            plan.get("name", ""), lambda step: do_action(step.get("action"), step, "")))
        REGISTRY.bind("relay", lambda plan, command: relay.relay_send())
    except Exception as e:
        print(f"(Registry handlers jor nahi saka, purana tareeqa istemal ho raha hai: {type(e).__name__})")
        _REGISTRY_OK = False


# ----------------------------------------------------------------- voice action safety
# Awaaz se aayi command (confirm.voice_command_active) ke liye. Category C: Registry mein in par haan/nahi nahi
# (confirm NONE / aam request par CONDITIONAL), lekin ye kuch likhte / badalte / bhejte hain: yaaddasht mein likhna,
# reminder banana, screen ki tasveer save karna, Windows ka theme (registry) badalna, routine (kai qadam, theme samet),
# aur build (nayi files + Gemini), aur ask (awaaz se samjha sawal Gemini ko: pehle poora sawal dikha kar likha haan).
# Baaqi C kaam (WhatsApp, contacts, forget, shutdown, type, push, deploy, coding, close_app, website, screen) pehle se
# haan/nahi poochte (WhatsApp ka awaaz par lazmi: confirm.set_voice_command).
# Aap ka faisla (2026-12-01): halke kaam (remember, reminder, screenshot, theme, routine, ask) awaaz par bhi seedha
# chalte hain, haan/nahi nahi. Sirf build (nayi files + Gemini) par likha haan baaqi. Niji sawal par ask.py ki apni
# jaanch wese hi lagti hai.
VOICE_CONFIRM_ACTIONS = frozenset({"build"})
# Category B: query bahar jati hai. Sirf saaf irade par (command mein ye alfaaz), warna dobara kehne ko kaho.
_VOICE_INTENT = {
    "google_search": re.compile(r"google|gugal|گوگل|search|sarch|سرچ|dhoond|dhund|ڈھونڈ|talash|تلاش", re.I),
    "youtube": re.compile(r"you\s*tube|یو\s*ٹیوب|یوتوب|gaa?na|gaa?ne|song|music|video|naat|qawwali|گانا|گانے|ویڈیو|"
                          r"میوزک|نعت|قوالی", re.I),
}


def _voice_intent_unclear(action: str, command: str) -> bool:
    """Category B: awaaz ki command se Google/YouTube ka plan bana, magar command mein saaf irada nahi (shayad likhai
    ya samajh ki ghalti). True = kuch na kholo."""
    pattern = _VOICE_INTENT.get(action)
    return pattern is not None and not pattern.search(str(command or ""))


def _ask_question_text(plan: dict, command: str) -> str:
    """Wahi sawal jo ask_question() Gemini ko bhejega (actions/ask.py jaisa: plan ka "question", warna command; 500 harf)."""
    question = plan.get("question")
    return (question if isinstance(question, str) and question.strip() else str(command or "")).strip()[:500]


def _voice_confirm(action: str, plan: dict, command: str = "") -> bool:
    """Category C ka likha haan (confirm: interface / console, Google STT kabhi nahi). Sawal mein jo samjha gaya woh,
    sirf offline awaaz (sensitive=True). Na samjha jaye to bhi sawal (koi khud-kaar haan nahi). Nahi / waqt khatam /
    khaali / ghalat jawab = False (confirm ka sakht usool); confirm mein exception = run() ka except (kaam nahi chalta)."""
    questions = {
        "ask": lambda: (f"Awaaz se ye sawal samjha: {_ask_question_text(plan, command)}. Kya ye sawal online Google "
                        f"Gemini ko bhejun" + (", aur internet par search bhi karun" if strict_true(plan.get("web"))
                                               else "") + "?"),
        "remember": lambda: f"Awaaz se ye samjha: ye baat yaad rakhun: {str(plan.get('fact') or '')[:150]}?",
        "reminder": lambda: f"Awaaz se ye samjha: ye reminder lagaun: {str(plan.get('text') or '')[:150]}?",
        "screenshot": lambda: "Awaaz se ye samjha: screen ki tasveer le kar Pictures mein save karun?",
        "theme": lambda: f"Awaaz se ye samjha: {str(plan.get('mode') or '')[:20]} mode lagaun?",
        "routine": lambda: f"Awaaz se ye samjha: {str(plan.get('name') or '')[:40]} routine chalaun?",
        "build": lambda: f"Awaaz se ye samjha: ye bana kar dun: {str(plan.get('task') or '')[:150]}?",
    }
    question = questions.get(action, lambda: f"Awaaz se ye samjha: {action}. Karun?")()
    return confirm(question, sensitive=True)


def run(command: str) -> bool:
    """Command chalao. False wapas aaye to program band."""
    if isinstance(sys.stdout, _Tee):
        sys.stdout.log_only(f"(Command: {redact(command)})")
    ui_server.message("me", command)  # interface par (sirf is laptop par, kisi file mein nahi)
    ui_server.state("thinking", "")
    try:
        plan = local_plan(command)  # poora jumla tay shuda list se mile to Ollama ki zaroorat nahi
        if plan is None:
            plan = relay.relay_plan(command)  # ChatGPT + report + bhejna: relay (AI aur WhatsApp se pehle, R-M4)
        if plan is None:
            plan = memory_plan(command)  # "yaad rakho / bhool jao / kya yaad hai": niji, bina AI
        if plan is None:
            plan = routine_plan(command)  # "kaam shuru karo", "good night": config ki routines, bina AI
        if plan is not None:
            print(f"(Offline command: {plan.get('action')})")
        else:
            plan = ask_brain(command)  # baaqi sab pehle ki tarah Ollama se
    except BrainResponseError as e:
        print(f"({e})")
        speak("Command samajhne mein masla hua. Dobara boliye.")
        return True
    except OllamaNotReady as e:  # Ollama ko koi request nahi gayi (niji command Gemini ko bhi nahi jati)
        if e.args and e.args[0] == "loading":
            speak("Laptop wala AI abhi tayyar ho raha hai. Thori der baad dobara boliye.")
        else:
            speak("Ollama se rabta nahi ho raha. Check karein ke Ollama chal raha hai.")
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

    # Voice safety (category B): awaaz ki likhai ghalat ho sakti hai. Google / YouTube par query tabhi bhejo jab
    # command mein saaf irada ho; warna kuch na kholo aur dobara kehne / likhne ko kaho (saaf irade par haan/nahi nahi).
    if voice_command_active() and _voice_intent_unclear(action, command):
        print(f"(Awaaz ki command mein '{action}' ka saaf irada nahi mila, kuch nahi khola)")
        speak("Awaaz se saaf samajh nahi aaya ke aap search karna chahte hain, is liye kuch nahi khola. Dobara saaf "
              "kahein, jaise: Google par search karo, ya YouTube par gaana lagao. Ya interface mein likh dein.")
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
        # Batch C: har kaam ka apna token (ROKO sirf isi chalte kaam ko; kaam khatam = token khatam, purana ROKO agle
        # kaam par asar nahi karta). Audit sirf metadata; us mein koi bhi masla ho to kaam par asar nahi.
        with cancel.operation(action) as op:
            audit.start(op)
            # Voice safety (category C): awaaz se aaye in kaamon par (Registry mein haan/nahi nahi) pehle likha haan,
            # sawal mein jo samjha gaya woh dikha kar. Routine ke andar ke qadam dobara nahi poochte (gate sirf yahan).
            # Contacts band hon to online AI kaam (ask / build) do_action ka M1 gate waise bhi rokta hai: bekaar haan/nahi nahi
            voice_c = (voice_command_active() and action in VOICE_CONFIRM_ACTIONS
                       and not (action in ONLINE_AI_ACTIONS and CONTACTS_UNAVAILABLE.is_set()))
            if voice_c and not _voice_confirm(action, plan, command):
                speak("Theek hai, ye kaam nahi kiya. Zaroorat ho to dobara kahein ya likh dein.")
                cancel.report(action, "cancelled")
                audit.finish(op)
                return True
            try:
                do_action(action, plan, command)
            except Exception:
                audit.finish(op, failed=True)
                raise  # neeche wala purana except: wahi paigham aur traceback
            audit.finish(op)
        if action == "chat" and not reply:
            speak("Ji?")
    except Exception as e:
        speak("Ye kaam karte hue masla aa gaya.")
        print(f"(Error: {e})")
        traceback.print_exc()  # poori tafseel log file mein
    return True


# M1 final policy: contacts dastyab na hon to ye online AI kaam bilkul nahi (aap ki haan ke bawajood). Har module mein
# bhi apni rukawat hai; relay ka code chhua nahi ja sakta, is liye us ki rukawat sirf yahan.
ONLINE_AI_ACTIONS = frozenset({"ask", "build", "screen_ask", "screen_task", "coding_task", "relay"})
from huzaifa.contacts import ONLINE_AI_BLOCKED_MESSAGE  # noqa: E402


def do_action(action: str, plan: dict, command: str):
    """Ek manzoor shuda kaam chalao (run() aur routine ke qadam, dono yahi raasta). Paigham kaam khud deta hai."""
    if action in ONLINE_AI_ACTIONS and CONTACTS_UNAVAILABLE.is_set():  # M1: handler tak pohanchne se pehle
        speak(ONLINE_AI_BLOCKED_MESSAGE)
        cancel.report(action, "failed")  # audit: kaam nahi hua (andaza nahi: policy ne roka)
        return
    # Registry ka handler jora ho (37 actions; exit / time / chat ka run() khud, un ka koi handler nahi) to wohi;
    # warna purana if/elif (har migrated action ki purani branch neeche fallback ke taur par maujood hai).
    handler = REGISTRY.handler(action) if _REGISTRY_OK else None
    if handler is not None:
        handler(plan, command)
        return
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
        google_search(plan.get("query", ""))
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
    elif action == "git_projects":
        list_projects()
    elif action == "deploy":
        deploy(plan.get("project", ""), strict_true(plan.get("new", False)))
    elif action == "brief":
        daily_brief(greet=False)
    elif action == "routine":
        run_routine(plan.get("name", ""), lambda step: do_action(step.get("action"), step, ""))
    elif action == "relay":
        relay.relay_send()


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
# STT P-1 (Design B): jawab ke baad bina naam ke sunna BAND. Har nayi command ke liye naam (laptop par pehchana gaya)
# zaroori, taake naam ke baghair koi awaaz Google ko na jaye. Aage alag rajamandi se hi khul sakta hai.
FOLLOWUP_ALLOWED = False


def follow_up() -> bool:
    """Jawab ke baad naam ke baghair agli command. False = Huzaifa band (exit). Mic band ho, likhi command
    aa gayi ho ya koi awaaz na aaye to chupchap wapas aam (naam wale) intezar mein.
    STT P-1: FOLLOWUP_ALLOWED False hai, is liye foran wapas (kuch suna nahi jata)."""
    if not FOLLOWUP_ALLOWED:
        return True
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
            "Browser mein khol diya hai.", "Folder khol diya hai.", "Routine poori ho gayi."]


ROKO_NOTE = ("ROKO mil gaya. Jo qadam abhi chal raha hai (jaise git, server ki command ya Gemini ka jawab) woh poora "
             "ho sakta hai; us ke baad agla qadam nahi chalega. Live karte waqt switch ke baad ki jaanch aur rollback "
             "nahi rukte.")


def _on_roko():
    """Interface ka ROKO (server ke thread se). Pehle markazi token (kabhi exception nahi), phir purane stop bilkul
    pehle wali tarteeb mein. Koi kaam chal raha ho to interface mein saaf batao ke kaam agle checkpoint par rukega
    (chalti git/bash/ssh command beech mein nahi maari jati). Awaaz nahi: main thread ki awaaz se takraao na ho."""
    active = cancel.cancel_all()
    stop_speaking()
    screen_agent.stop()
    routine.stop()
    relay.stop()
    if active:
        ui_server.message("sys", ROKO_NOTE)


def _storage_notice():
    """M2: contacts / yaaddasht mehfooz storage ki ghalti se dastyab na hon to SIRF EK dafa (startup par) interface aur
    awaaz mein aam paigham. Koi path, ghalti ki tafseel ya data nahi (tafseel pehle hi console mein)."""
    missing = [label for label, gone in (("contacts", CONTACTS_UNAVAILABLE.is_set()),
                                         ("yaaddasht", memory_unavailable())) if gone]
    if not missing:
        return
    text = (f"Dhyan dein: {' aur '.join(missing)} abhi dastyab nahi, mehfooz storage mein masla hai. Data mitaya nahi "
            f"gaya. Is dauran niji baatein sirf laptop par rahengi. Recovery ke liye console ka paigham dekhein.")
    ui_server.message("sys", text)
    speak(text, show=False)  # interface mein upar "sys" paigham aa chuka


# STT P-1: awaaz band hone ki wajah (speech.voice_block_reason) ke mutabiq paigham. Koi path / data nahi.
_VOICE_OFF_REASONS = {
    "consent": ("aap ki rajamandi nahi mili. Awaaz mode mein naam laptop par hi pehchana jata hai, lekin naam ke baad "
                "ki command ki awaaz Google Speech ko jati hai, aur aam commands ka text (likhi commands ki tarah) "
                "Gemini ko ja sakta hai. Ye manzoor ho to likhein: mic on karo"),
    "wake_engine": ("laptop wala naam-pehchan (wake_engine local) set nahi. Har baat Google ko bhejne wala purana "
                    "tareeqa ab band hai"),
    "wake_model": ("laptop wala naam-pehchan ka model, ya us ki zaroori files, tayyar ya durust nahi (Huzaifa khud kuch "
                   "download nahi karta; tafseel console mein)"),
    "contacts": "contacts dastyab nahi, is liye hifazat ke liye mic aur online awaaz-pehchan band hai",
    "lock": "mic ya naam-pehchan mein masla aaya. Awaaz ke liye Huzaifa dobara chalayein",
}
_voice_notice_done = {"off": False, "on": False}


def _voice_notice(on: bool):
    """Awaaz mode ka paigham, har qisam ka SIRF EK dafa (interface + awaaz). on=True: rajamandi se awaaz chal rahi hai,
    phir bhi har start par saaf batao ke command ki awaaz Google ko jati hai (sirf config ko rajamandi na samjho)."""
    key = "on" if on else "off"
    if _voice_notice_done[key]:
        return
    _voice_notice_done[key] = True
    if on:
        # L3: saaf batao kya kahan jata hai (har cheez ko offline / niji hone ka dawa nahi)
        text = (f"Awaaz mode on hai. Naam laptop par hi pehchana jata hai; naam ke baad ki command ki awaaz Google Speech "
                f"ko jati hai. Aam commands aur sawalon ka text samajhne ke liye Gemini ko bhi ja sakta hai; niji lagne "
                f"wali baaton par privacy ki jaanch lagti hai. Har command se pehle naam lein, haan ya nahi likh kar dein. "
                f"Mic button sirf filhaal, is session ke liye, mic band karta hai; rajamandi wapas lene ke liye "
                f"'mic band karo' likhein ya kahein.")
    else:
        where = "console mein" if typed_console() else "interface mein"
        why = _VOICE_OFF_REASONS.get(voice_block_reason() or "lock", _VOICE_OFF_REASONS["lock"])
        text = f"Awaaz band hai: {why}. Abhi {where} likh kar command dein."
    ui_server.message("sys", text)  # poori tafseel sirf likhi (interface / console); awaaz mein chhota jumla
    print(f"({text})")
    if on:
        speak(f"Mic on hai. Command se pehle '{NAME}' kahein.", show=False)
    elif voice_block_reason() == "consent":
        speak("Mic band hai. Chalane ke liye likhein: mic on karo.", show=False)
    else:
        speak("Mic band hai. Likh kar command dein.", show=False)


def _voice_off():
    """Text-only (Design A): interface ho to mic band (aur mic button guard ke peechay), warna console se likhna."""
    if ui_server.enabled():
        ui_server.mic_muted.set()
        ui_server.info(mic=False)
    else:
        set_console_input(True)
    _voice_notice(on=False)


def _wake_should_stop() -> bool:
    """M1: wake.wait() ko foran rokne ki shart (har 80 ms): interface se mic band, awaaz ki ijazat khatam (contacts /
    lock / rajamandi), ya interface par likhi command aa gayi (wohi foran chale, naam ka intezar nahi). Queue ko sirf
    dekhta hai (empty), command nikaalta nahi: main loop wese hi next_command() se leta hai."""
    return ui_server.mic_muted.is_set() or not voice_allowed() or not ui_server.commands.empty()


def _start_voice():
    """Design B ki tayyari: baaqi sharten (rajamandi, wake_engine local, contacts, lock) poori hon tabhi laptop wala
    naam-pehchan load karo. Wapas: LocalWakeWord ya None (None = awaaz band; Google wala tareeqa kabhi nahi)."""
    if voice_block_reason() != "wake_model":  # koi aur shart poori nahi: model load ki zaroorat hi nahi
        return None
    wake = load_wake_word()
    set_wake_ready(wake is not None)
    return wake


# ----------------------------------------------------------------- "mic on karo" / "mic band karo"
# Mic ko command se on/off karna. ON sirf LIKHI command se (mic band ho to awaaz aa hi nahi sakti) aur rajamandi na ho
# to pehle saaf batata hai ke kya Google/Gemini ko jayega, phir LIKHA "haan" maangta hai; haan = aap ki rajamandi,
# config.json mein yaad (voice_cloud_consent true, wake_engine local). OFF likh kar ya bol kar: mic foran band aur
# rajamandi wapas false (agli dafa shuru hone par bhi mic band). Contacts / safety lock / model ki shart wese hi.
# L-1: sirf wazeh mic ke alfaaz; akela "voice" / "sunna" nahi (jaise "voice band karo" Huzaifa ka bolna bhi ho sakta hai)
_MIC_WORD = r"(?:mic|mike|maik|microphone|awaa?z\s+mode|voice\s+mode)"
_MIC_TAIL = (r"(?:\s+(?:kar|kr)(?:o|do|dein|den|en|ain|na)?)?(?:\s+(?:do|dein|den|dain|dijiye|dena))?"
             r"(?:\s+(?:please|plz|pls))?")
_MIC_ON_RE = re.compile(rf"(?:please\s+)?{_MIC_WORD}(?:\s+ko)?\s+"
                        rf"(?:on|chalu|chaalu|start|shuru|enable|khol(?:o|do|dein|den)?){_MIC_TAIL}")
_MIC_OFF_RE = re.compile(rf"(?:please\s+)?{_MIC_WORD}(?:\s+ko)?\s+(?:off|band|bandh|bund|bnd|stop|disable){_MIC_TAIL}")


def _mic_intent(text: str):
    """Poori command sirf mic on/off ho to "on" / "off", warna None (lambi command, jaise "mic band kar ke X", run()
    ko hi jati hai)."""
    t = " ".join(re.sub(r"[,،.!?؟۔]", " ", str(text or "").lower()).split())
    for w in WAKE_WORDS:  # "huzaifa, mic on karo"
        if t.startswith(w + " "):
            t = t[len(w) + 1:]
            break
    if _MIC_ON_RE.fullmatch(t):
        return "on"
    if _MIC_OFF_RE.fullmatch(t):
        return "off"
    return None


def _save_voice_config(consent: bool):
    """config.json mein sirf voice_cloud_consent (aur on par wake_engine "local") badlo; baaqi file bilkul wesi (sirf
    ye values, formatting nahi chhedi). Naya matn pehle JSON ke taur par jaancha jata hai, phir temp file + os.replace
    (aadhi likhi file kabhi nahi). Masla = exception; caller batata hai ke faisla sirf is session ke liye hai."""
    path = BASE / "config.json"
    text = path.read_text(encoding="utf-8")
    want = {"voice_cloud_consent": bool(consent)}
    if consent:
        want["wake_engine"] = "local"
    for key, value in want.items():
        value_json = json.dumps(value)
        pat = re.compile(r'("' + re.escape(key) + r'"\s*:\s*)(?:true|false|null|"[^"\n]*")')
        if pat.search(text):
            text = pat.sub(lambda m: m.group(1) + value_json, text, count=1)
        else:  # key nahi: file ke shuru mein jor do
            text, n = re.subn(r"\A(\s*\{[ \t]*\r?\n)", lambda m: m.group(1) + f'  "{key}": {value_json},\n', text,
                              count=1)
            if not n:
                raise ValueError("config.json ki shakal anjaani")
    data = json.loads(text)
    if any(data.get(k) != v for k, v in want.items()):
        raise ValueError("config.json mein value theek nahi bethi")
    tmp = path.with_name("config.json.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _voice_turn_on(wake):
    """Likhi "mic on karo". Wapas: wake (naya load hua ho to wohi), taake main loop usay istemal kare."""
    if TEXT_MODE:
        speak("Text mode mein mic nahi chalta. Huzaifa ko aam tareeqe se chalayein.")
        return wake
    reason = voice_block_reason()
    if reason == "contacts":
        speak("Mic on nahi ho sakta, contacts dastyab nahi.")
        return wake
    if reason == "lock":
        speak("Mic on nahi ho sakta. Huzaifa dobara chalayein.")
        return wake
    already = voice_allowed() and wake is not None
    if reason in ("consent", "wake_engine"):
        # Aap ka faisla (2026-12-01): aap ki apni LIKHI "mic on karo" hi rajamandi hai, alag haan/nahi nahi. Tafseel
        # har startup ke notice (chat) mein likhi hoti hai; yahan awaaz mein sirf chhota jawab.
        CONFIG["voice_cloud_consent"] = True
        CONFIG["wake_engine"] = "local"
        try:
            _save_voice_config(True)
        except (OSError, ValueError) as e:
            print(f"(config.json mein rajamandi save nahi hui ({type(e).__name__}): sirf is session ke liye)")
            ui_server.message("sys", "Rajamandi config mein save nahi ho saki, is liye sirf is session ke liye hai.")
    if wake is None:
        if not WAKE_MODEL_FILE.exists():
            speak("Mic on nahi ho saka. Pehle TRAIN_WAKEWORD.bat chala kar naam sikhayein.")
            return wake
        ui_server.state("thinking", "Naam-pehchan tayyar kar raha hoon…")
        wake = load_wake_word()
        set_wake_ready(wake is not None)
    if not voice_allowed():
        why = _VOICE_OFF_REASONS.get(voice_block_reason() or "lock", _VOICE_OFF_REASONS["lock"])
        ui_server.message("sys", f"Mic on nahi ho saka: {why}.")
        speak("Mic on nahi ho saka. Wajah chat mein hai.", show=False)
        return wake
    if not already:
        try:  # sirf laptop par kamre ka shor naapna (Google ko kuch nahi)
            with sr.Microphone() as source:
                print("(Kamre ka shor naap raha hoon, 1 second khamosh rahein...)")
                recognizer.adjust_for_ambient_noise(source, duration=1)
        except (OSError, AttributeError) as e:
            print(f"(Microphone nahi mila ({type(e).__name__}), is session mein awaaz band)")
            lock_voice("mic")
            speak("Mic on nahi ho saka, microphone nahi mila.")
            return wake
    set_console_input(False)
    if ui_server.enabled():
        ui_server.mic_muted.clear()
        ui_server.info(mic=True)
        ui_server.state("idle", "")
    _voice_notice_done["on"] = True  # startup wala lamba "on" notice is session mein dobara nahi
    speak("Mic on kar diya.")
    return wake


_consent_off_unsaved = {"pending": False}  # M-2: "mic band karo" config mein save na ho saka (agli dafa phir koshish)


def _voice_turn_off():
    """'mic band karo' (likh kar ya bol kar): mic foran band, aur rajamandi wapas false (agli dafa bhi band).
    M-2: config.json save na ho to session mein mic phir bhi band, lekin interface + awaaz mein saaf batao ke agli dafa
    awaaz dobara on ho sakti hai (mukammal kamyabi ka paigham nahi)."""
    if ui_server.enabled():
        ui_server.mic_muted.set()
        ui_server.info(mic=False)
        ui_server.state("muted", "")
    elif not TEXT_MODE:
        set_console_input(True)
    was = CONFIG.get("voice_cloud_consent") is True
    CONFIG["voice_cloud_consent"] = False
    _voice_notice_done["off"] = True  # main loop ka "awaaz band hai" wala lamba paigham dobara nahi
    if was or _consent_off_unsaved["pending"]:
        try:
            _save_voice_config(False)
            _consent_off_unsaved["pending"] = False
        except (OSError, ValueError) as e:
            _consent_off_unsaved["pending"] = True
            print(f"(config.json mein rajamandi wapas save nahi hui ({type(e).__name__}))")
            ui_server.message("sys", "Mic is session mein band hai, lekin ye setting config.json mein save nahi ho saki, "
                                     "is liye agli dafa Huzaifa shuru hone par mic dobara on ho sakta hai. config.json "
                                     "mein voice_cloud_consent false kar dein, ya baad mein phir likhein: mic band karo.")
            speak("Mic band kar diya, lekin setting save nahi hui. Tafseel chat mein hai.", show=False)
            return
    speak("Mic band kar diya.")


def main():
    CONTACTS.update(load_contacts())  # mutex ke baad: doosri (ruki hui) copy kharab file ki copy na banaye
    check_setup()
    if not TEXT_MODE:  # background: aam jumlon ki Urdu awaaz pehle se tayyar, taake pehli dafa bhi foran bolein
        threading.Thread(target=prewarm_voice, args=(_common_phrases(),), daemon=True, name="voice-prewarm").start()
    if not TEXT_MODE and ui_server.start():  # interface pehle khule, taake Ollama/mic ka intezar wahan dikhe
        ui_server.set_stop_handler(_on_roko)  # ROKO (Batch C)
        ui_server.set_memory_handler(add_many)  # Yaaddasht ke dabbe se ek saath kai baatein
        skills = ui_skills()  # Batch B: SKILLS list Registry se; None ho to interface purani static list dikhata hai
        ui_server.info(brain=brain_label(), voice=TTS_VOICE, engine=TTS_ENGINE,
                       wake=", ".join(WAKE_WORDS[:3]), confirm=bool(CONFIRM), log=bool(CONFIG.get("log_enabled", True)),
                       memory=memory_items(),  # yaaddasht sirf is laptop ke interface ko
                       **({"skills": skills} if skills else {}))
        ui_server.state("thinking", "Shuru ho raha hoon…")
    _storage_notice()  # M2: contacts / yaaddasht dastyab na hon to ek dafa batao
    start_ollama_init()  # background mein: model load (180 s tak) shuru hone ko nahi rokta
    threading.Thread(target=reminder_loop, daemon=True).start()
    wake = None
    if not TEXT_MODE:
        ui_server.set_unmute_guard(voice_allowed)  # STT P-1: mic button bhi markazi ijazat ke peechay
        wake = _start_voice()  # sirf jab baaqi sharten poori hon; warna None (awaaz band)
        if voice_allowed():
            # Ijazat ke BAAD hi mic khulta hai (sirf laptop par shor naapna, Google ko kuch nahi)
            try:
                with sr.Microphone() as source:
                    print("(Kamre ka shor naap raha hoon, 1 second khamosh rahein...)")
                    recognizer.adjust_for_ambient_noise(source, duration=1)
            except (OSError, AttributeError) as e:  # mic nahi / ijazat nahi: text-only (Google fallback kabhi nahi)
                print(f"(Microphone nahi mila ({type(e).__name__}), is session mein awaaz band)")
                lock_voice("mic")
        if voice_allowed():
            _voice_notice(on=True)
            print(f'(Command ke liye pehle "{NAME}" kahein, ya interface mein likh dein.)')
        else:
            _voice_off()  # Design A: mic band, saaf paigham, likhi command chalti rahe
        if brief_due_today():  # din mein pehli dafa: salaam ke saath aaj ka khulasa (config "auto_brief")
            try:
                daily_brief(greet=True)
            except Exception as e:
                print(f"(Khulasa nahi ho saka: {e})")
                speak(GREETING)
        else:
            speak(GREETING)
    else:
        speak(f"{NAME} text mode mein tayyar hai. Command type karein (wake word ki zaroorat nahi).")

    while True:
        typed = ui_server.next_command()  # interface mein likhi command: naam ki zaroorat nahi, wohi run() raasta
        if typed:
            set_typed_mode(True)  # haan/nahi ka jawab bhi interface se likha hua (mic nahi)
            try:
                toggle = _mic_intent(typed)
                if toggle == "on":
                    wake = _voice_turn_on(wake)
                    continue
                if toggle == "off":
                    _voice_turn_off()
                    continue
                if not run(typed):
                    break
            finally:
                set_typed_mode(False)
            continue
        if not typed_console() and not voice_allowed():
            # STT P-1: awaaz ki ijazat nahi (rajamandi / local wake word / contacts / lock): mic kabhi nahi khulta.
            # Mic button guard ke bawajood kisi tarah on ho gaya ho to yahan dobara band (dohri hifazat).
            if not ui_server.mic_muted.is_set():
                _voice_off()
            ui_server.state("muted")
            time.sleep(0.2)
            continue
        if ui_server.mic_muted.is_set():  # interface se mic band: sunna nahi, sirf likhi command ka intezar
            ui_server.state("muted")  # likhi command ke jawab ke baad bhi "mic band" dikhe (wohi haalat ho to kuch nahi)
            time.sleep(0.2)
            continue
        try:
            if typed_console():  # text mode / console: sirf likhna (mic nahi)
                heard = listen(phrase_limit=8)
            elif wake:  # Design B: naam sirf laptop par; us ke BAAD ki awaaz hi recognize() (ijazat ke saath) ko
                ui_server.state("idle")
                audio = wake.wait(_wake_should_stop)  # M1: har 80 ms mic band / ijazat / likhi command dekhta hai
                if audio is None:  # cancel (ghalti nahi): Google ko kuch nahi; likhi command ho to loop foran lega
                    continue
                if ui_server.mic_muted.is_set() or not voice_allowed():
                    # Intezar ke dauran mic band hua (ya ijazat gayi): ye awaaz Google ko bheje baghair chhor do
                    print("(Mic band ho chuka tha, is liye ye awaaz kahin nahi bheji)")
                    continue
                heard = recognize(audio)
            else:  # ijazat hai magar wake nahi (hona nahi chahiye): fail-closed
                lock_voice("wake_missing")
                continue
        except (OSError, AttributeError) as e:  # mic nikal gaya / device ya ijazat nahi: text-only, Google nahi
            print(f"(Microphone ka masla ({type(e).__name__}), is session mein awaaz band)")
            lock_voice("mic")
            _voice_off()
            continue
        except Exception as e:  # naam-pehchan (wake word) chalte hue toota: text-only, Google fallback nahi
            print(f"(Naam-pehchan mein masla ({type(e).__name__}), is session mein awaaz band)")
            lock_voice("wake_runtime")
            _voice_off()
            continue
        if not heard:
            continue
        if typed_console():
            command = heard
        else:
            # Naam laptop par pehchana ja chuka; Google ko sirf us ke baad ki awaaz gayi. Transcript mein naam phir bhi
            # ho to us ke baad ka hissa, warna poora transcript hi command.
            command = extract_command(heard)
            command = (heard if command is None else command).strip(" ,.،!?؟۔")
            if len(command) < 3:
                speak("Ji, boliye?")
                # 8 s mein bolna shuru na karein to cancel. Wahi local pyaudio raasta (wake.record_command): har 80 ms
                # mic band / ijazat / likhi command dekhta hai; cancel ya kuch na bola = None, aur None recognize() ko
                # kabhi nahi jata (likhi command loop agle chakkar mein foran leta hai).
                try:
                    audio = wake.record_command(_wake_should_stop, FOLLOWUP_TIMEOUT)
                except (OSError, AttributeError) as e:  # mic ka masla: text-only, Google fallback nahi
                    print(f"(Microphone ka masla ({type(e).__name__}), is session mein awaaz band)")
                    lock_voice("mic")
                    _voice_off()
                    continue
                except Exception as e:  # noqa: BLE001
                    print(f"(Command sunne mein masla ({type(e).__name__}), is session mein awaaz band)")
                    lock_voice("wake_runtime")
                    _voice_off()
                    continue
                if audio is None or ui_server.mic_muted.is_set() or not voice_allowed():
                    print("(Waqt par koi command nahi mili, ya rok di gayi: kuch nahi bheja)")
                    continue
                command = recognize(audio).strip(" ,.،!?؟۔")
                if not command:
                    print("(Command samajh nahi aayi, cancel)")
                    continue
        toggle = _mic_intent(command)
        if toggle == "off":  # likh kar (console) ya bol kar: band karna hamesha mehfooz
            _voice_turn_off()
            continue
        if toggle == "on":
            if typed_console():  # console mein likha "mic on karo": rajamandi likhe haan se
                wake = _voice_turn_on(wake)
            else:
                speak("Mic pehle se on hai.")
            continue
        # Awaaz se aayi command ka nishan (confirm.set_voice_command): screen jaise kaam har dafa poochte hain, build par
        # likha haan; confirm_before_send ab awaaz par bhi wese hi lagta hai (aap ka faisla, 2026-12-01)
        set_voice_command(not typed_console())
        try:
            keep_running = run(command)
        finally:
            set_voice_command(False)
        if not keep_running:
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


def _secure_paths() -> dict:
    """Batch D: har category ki purani plaintext file (wahi constants jo modules istemal karte hain)."""
    from huzaifa.actions.memory import MEMORY_FILE
    from huzaifa.contacts import CONTACTS_FILE  # purani plaintext jagah (migration ke baad backup)
    return {"memory": MEMORY_FILE, "contacts": CONTACTS_FILE, "reminders": REMINDERS_FILE}


def secure_status():
    """`py jarvis.py --secure-status`: sirf haalat (koi data nahi, kuch nahi badalta)."""
    from huzaifa import secure_storage
    print(f"Windows DPAPI: {'maujood' if secure_storage.available() else 'NAHI'}")
    for category, path in _secure_paths().items():
        s = secure_storage.status(category, path)
        print(f"- {category}: mode={s['mode']}, encrypted file={'haan' if s['encrypted_file'] else 'nahi'}, "
              f"purani plaintext {path.name}={'haan' if s['plain_file'] else 'nahi'}")


def secure_migrate():
    """`py jarvis.py --secure-migrate`: SIRF aap ke kehne par (startup par kabhi nahi). Har category ke liye alag
    likhi hui "haan"; ek ka masla doosri ko nahi rokta. Asal plaintext files kabhi nahi mitti (backup)."""
    from huzaifa import secure_storage

    def approve(question: str) -> bool:
        try:
            answer = input(f"{question} (haan/nahi): ")
        except EOFError:
            return False
        return answer.strip().lower() in ("haan", "han", "yes")

    print("Huzaifa secure storage migration (Windows DPAPI, sirf is Windows user ke liye).")
    print("Asal plaintext files nahi mitengi aur nahi badlengi; wohi backup rahengi. Mitana ho to alag faisla.")
    for category, path in _secure_paths().items():
        print(f"- {category}: {secure_storage.migrate(category, path, approve)}")
    secure_status()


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
            # Batch D: migration / haalat sirf in flags se (chalta Huzaifa band ho: upar wala mutex), phir band
            if "--secure-migrate" in sys.argv:
                secure_migrate()
                sys.exit(0)
            if "--secure-status" in sys.argv:
                secure_status()
                sys.exit(0)
            setup_logging()
            main()
    except KeyboardInterrupt:
        print("\nBand kar diya.")
