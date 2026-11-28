"""Screen dekh kar kaam (Qadam D):
- screen_ask:  "screen par kya likha hai?", "ye error kya hai?"  -> ek screenshot, ek jawab (chat + khulasa awaaz).
- screen_task: "screen dekh kar YouTube par naat search karo"     -> qadam ba qadam: screenshot -> Gemini ek kaam
  batata hai (click / likhna / key / scroll) -> Huzaifa karta hai -> agla screenshot. Zyada se zyada MAX_STEPS.

Privacy: screenshot mein screen par jo kuch hai sab hota hai, aur wo Google (Gemini free tier) ko jata hai. Is liye
har Huzaifa session mein PEHLI dafa haan/nahi; "nahi" par kuch nahi jata. Screenshot kabhi disk ya log mein nahi.
Hifazat:
- ROKO button (interface) ya mouse screen ke kisi kone mein (pyautogui FAILSAFE): foran ruk jata hai.
- Bhejna / mitana / khareedna / install / submit jaisa click ya Enter: pehle aap se haan/nahi.
- Gemini ko hidayat: password, payment, OTP, message bhejna, files mitana kabhi nahi (aisa ho to "fail").
- Keys ki tay shuda list (Delete, Alt+F4, Win+R waghaira nahi). Terminal/console mein kabhi likhna ya key nahi.
- Likhne ki had 200 harf; Urdu ho to clipboard se paste, aur purana clipboard wapas.
Import par koi kaam nahi. Dependency sirf neeche ki taraf: config, confirm, gemini_client, logsetup, tts, ui_server,
urdu_voice, winapi, actions.ask (_parse), actions.system (TERMINAL_EXES). Ye module jarvis.py ko import nahi karta.
"""

import ctypes
import io
import json
import threading
import time

import pyautogui
import pyperclip

from huzaifa import ui_server, urdu_voice
from huzaifa.actions.ask import _parse as parse_answer
from huzaifa.actions.system import TERMINAL_EXES
from huzaifa.config import CONFIG, NAME
from huzaifa.confirm import confirm
from huzaifa.gemini_client import ask_vision, gemini_key
from huzaifa.logsetup import print_private, redact
from huzaifa.tts import speak
from huzaifa.winapi import _clipboard_restore, _clipboard_snapshot, _kernel32, foreground_window

MODEL = str(CONFIG.get("gemini_model") or "gemini-3.5-flash-lite")
MAX_STEPS = 10
MAX_SECONDS = 150
STEP_TIMEOUT = 30
SEND_WIDTH = 1280          # tasveer chhoti kar ke bhejo (tez); jagah 0-1000 ke hisaab se aati hai
MAX_TYPE = 200

_stop = threading.Event()
_consent = {"given": False}   # sirf is session ke liye (Huzaifa band = dobara poochega)

_RISKY_WORDS = ("send", "delete", "remove", "buy", "pay", "purchase", "order", "install", "uninstall", "submit",
                "confirm", "format", "erase", "post", "publish", "share", "transfer", "sign out", "log out",
                "bhej", "mita", "khareed", "hata")
_SINGLE_KEYS = {"enter", "tab", "esc", "escape", "backspace", "up", "down", "left", "right", "home", "end",
                "pageup", "pagedown", "space", "f5", "win"}
# Ctrl+W nahi: Huzaifa ka apna interface (Edge window) samne ho to wohi band ho jata
_COMBOS = {("ctrl", "a"), ("ctrl", "c"), ("ctrl", "v"), ("ctrl", "f"), ("ctrl", "l"), ("ctrl", "t"), ("ctrl", "z"), ("alt", "left"), ("alt", "right"), ("ctrl", "tab"), ("shift", "tab"), ("alt", "tab")}

_TASK_SYSTEM = """You operate a Windows laptop for the user by looking at screenshots, one step at a time.
Each turn you get the task, your previous steps, and a fresh screenshot. Reply with ONLY one JSON object:
{"action": "click|double_click|right_click|type|key|scroll|wait|done|fail",
 "x": <0-1000>, "y": <0-1000>,      (CENTER of the target, normalized across screenshot width and height; for clicks and scroll)
 "text": "<text to type>",           (for type; it is typed where the cursor is, so click the field first)
 "keys": ["ctrl","l"],               (for key: one key like ["enter"] or a combo)
 "amount": <-10..10>,                (for scroll: positive = up, negative = down)
 "risky": <true if this click/key sends, deletes, buys, pays, installs, submits or posts something>,
 "say": "<very short status in Roman Urdu, e.g. 'Search box par click kar raha hoon'>"}
Rules: never type passwords, OTPs, card or bank details; never send messages or emails, delete files, buy or pay; if the task needs that, reply fail with a say explaining why. If something unexpected is on screen (login, captcha, error), reply fail. Use the keyboard when easier (ctrl+l focuses the browser address bar). Reply done when the task is visibly finished, with a short say."""

_ASK_SYSTEM = """You look at a screenshot of the user's Windows screen and answer their question about it.
Answer in simple Roman Urdu (Latin letters); keep technical words and code in English.
Reply EXACTLY in this format:
SAY: <1-2 short sentences in Roman Urdu: the core answer to speak aloud. No code, no URLs.>
URDU: <the same SAY sentences in Urdu script>
---
<details: short and clear; steps or code only if needed>
Never read out passwords, OTPs, card numbers or other secrets visible on the screen."""


def stop():
    """Interface ka ROKO: chalta screen agent agle qadam se pehle ruk jata hai."""
    _stop.set()


def _allowed() -> bool:
    """Is session mein screen ki tasveer Google ko bhejne ki ijazat (pehli dafa poochta hai)."""
    if _consent["given"]:
        return True
    if not gemini_key():
        speak("Screen dekhne ke liye Gemini key chahiye, wo nahi mili.")
        return False
    if not confirm("Screen dekhne ke liye us ki tasveer Google Gemini ko jayegi, aur screen par jo kuch hai wo bhi. "
                   "Is session mein ijazat hai?"):
        speak("Theek hai, screen ki tasveer kahin nahi bheji.")
        return False
    _consent["given"] = True
    return True


def _hide_own_ui():
    """Command interface mein likhi ho to samne Huzaifa ki apni window hoti hai: tasveer se pehle use chhota karo.
    Wapas: chhoti ki gayi window ka handle, ya None."""
    hwnd, title, exe = foreground_window()
    if hwnd and exe == "msedge.exe" and title.strip().startswith("Huzaifa"):
        ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), 6)  # SW_MINIMIZE
        time.sleep(0.5)  # neeche wali window samne aa jaye
        return hwnd
    return None


def _restore(hwnd):
    if hwnd:
        ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE


def _capture():
    """Screenshot (sirf memory mein): (jpeg bytes, asal chaurai, asal unchai)."""
    img = pyautogui.screenshot()
    w, h = img.size
    if w > SEND_WIDTH:
        img = img.resize((SEND_WIDTH, int(h * SEND_WIDTH / w)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=70)
    return buf.getvalue(), w, h


def screen_ask(question: str, command: str):
    question = (question if isinstance(question, str) and question.strip() else command).strip()[:500]
    if not _allowed():
        return
    ui_server.state("thinking", "Screen dekh raha hoon…")
    own = _hide_own_ui()
    try:
        image, _, _ = _capture()
    finally:
        _restore(own)  # jawab interface mein dikhe
    content, reason = ask_vision(MODEL, _ASK_SYSTEM, f"Question: {question}", image, STEP_TIMEOUT)
    if not content:
        print(f"(Screen ka jawab nahi mila: {reason})")
        speak("Abhi screen ka jawab nahi mil saka. Thori der baad dobara boliye.")
        return
    say, urdu, body = parse_answer(content)
    full = f"{say}\n\n{body}" if body and body != say else say
    print_private(f"\n{NAME} (screen):\n{full}", f"(Screen ka jawab: {len(full)} harf)")
    ui_server.message("hz", full)
    if urdu:
        urdu_voice.remember(say, urdu)
    # Screen par niji baat ho sakti thi: jawab sirf offline awaaz mein
    speak(say, sensitive=True, show=False)


# ----------------------------------------------------------------- qadam ba qadam kaam
def _num(value, low, high):
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return v if low <= v <= high else None


def _in_terminal() -> bool:
    hwnd, _, exe = foreground_window()
    own = _kernel32.GetConsoleWindow()
    return exe in TERMINAL_EXES or bool(own and hwnd == own)


def _type(text: str) -> bool:
    if text.isascii():
        pyautogui.write(text, interval=0.02)
        return True
    saved = _clipboard_snapshot()  # Urdu: clipboard se paste, phir purana clipboard wapas
    if saved is None:
        return False
    try:
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.6)
    finally:
        _clipboard_restore(saved)
    return True


def _is_risky(step: dict) -> bool:
    if step.get("risky") is True:
        return True
    words = f"{step.get('say', '')} {step.get('text', '')}".lower()
    return any(w in words for w in _RISKY_WORDS)


def _do(step: dict, w: int, h: int):
    """Ek qadam chalao. Wapas: (theek?, history ke liye chhota bayan)."""
    action = step.get("action")
    if action in ("click", "double_click", "right_click", "scroll"):
        x, y = _num(step.get("x"), 0, 1000), _num(step.get("y"), 0, 1000)
        if x is None or y is None:
            return False, f"{action}: jagah ghalat"
        px, py = min(w - 2, max(1, int(x * w / 1000))), min(h - 2, max(1, int(y * h / 1000)))  # kone se door
        if action == "scroll":
            amount = _num(step.get("amount", -5), -10, 10) or -5
            pyautogui.moveTo(px, py, duration=0.15)
            pyautogui.scroll(amount * 120)
            return True, f"scroll {amount} at ({x},{y})"
        clicks = {"click": 1, "double_click": 2, "right_click": 1}[action]
        pyautogui.click(px, py, clicks=clicks, interval=0.1, button="right" if action == "right_click" else "left",
                        duration=0.15)
        return True, f"{action} at ({x},{y})"
    if action == "type":
        text = str(step.get("text") or "")[:MAX_TYPE]
        if not text or "\n" in text or "\r" in text:
            return False, "type: text khaali ya nayi line"
        if _in_terminal():
            return False, "type: terminal samne hai, nahi likha"
        return (_type(text), f"typed {len(text)} chars")
    if action == "key":
        keys = step.get("keys")
        keys = [str(k).lower().strip() for k in keys] if isinstance(keys, list) else []
        ok = (len(keys) == 1 and keys[0] in _SINGLE_KEYS) or (len(keys) == 2 and tuple(keys) in _COMBOS)
        if not ok:
            return False, f"key {keys}: list mein nahi"
        if _in_terminal():
            return False, "key: terminal samne hai, nahi dabayi"
        pyautogui.hotkey(*keys)
        return True, f"key {'+'.join(keys)}"
    if action == "wait":
        time.sleep(1.5)
        return True, "wait"
    return False, f"anjaan action {action}"


def screen_task(task: str, command: str):
    task = (task if isinstance(task, str) and task.strip() else command).strip()[:400]
    if not task:
        speak("Screen par kya karna hai, ye samajh nahi aaya.")
        return
    if not _allowed():
        return
    _stop.clear()
    speak("Theek hai, screen dekh kar kar raha hoon. Rokna ho to ROKO dabayein ya mouse screen ke kone mein le jayen.")
    _hide_own_ui()  # interface chhota: kaam neeche wali window mein (nateeja wahin dikhe, is liye wapas bara nahi)
    history, started = [], time.monotonic()
    try:
        for n in range(1, MAX_STEPS + 1):
            if _stop.is_set():
                speak("Theek hai, rok diya.")
                return
            if time.monotonic() - started > MAX_SECONDS:
                speak("Kaafi waqt lag gaya, is liye rok diya.")
                return
            image, w, h = _capture()
            prompt = (f"Task: {task}\nStep {n} of {MAX_STEPS}.\nPrevious steps:\n" +
                      ("\n".join(history) if history else "(none)"))
            content, reason = ask_vision(MODEL, _TASK_SYSTEM, prompt, image, STEP_TIMEOUT, json_mode=True)
            try:
                step = json.loads(content) if content else None
                if isinstance(step, list) and step:
                    step = step[0]
            except ValueError:
                step = None
            if not isinstance(step, dict):
                print(f"(Screen agent: qadam {n} ka jawab nahi mila ({reason}))")
                speak("Gemini se jawab nahi mila, is liye rok diya.")
                return
            say = str(step.get("say") or "")[:150]
            action = step.get("action")
            print_private(f"(Screen qadam {n}: {action} {say})", f"(Screen qadam {n}: {redact(action)})")
            if action == "done":
                speak(say or "Kaam ho gaya.", sensitive=True)
                return
            if action == "fail":
                speak(say or "Ye kaam screen se nahi ho saka.", sensitive=True)
                return
            ui_server.state("thinking", f"Qadam {n}: {say}" if say else f"Qadam {n}")
            if _is_risky(step) and not confirm(f"Ye qadam ahem hai: {say or action}. Karun?", sensitive=True):
                speak("Theek hai, yahin rok diya.")
                return
            if _stop.is_set():
                speak("Theek hai, rok diya.")
                return
            ok, note = _do(step, w, h)
            history.append(f"{n}. {note}{'' if ok else ' (FAILED)'} - {say}")
            time.sleep(1.0)  # screen ko badalne ka waqt
        speak("Das qadam ho gaye lekin kaam poora nahi hua, is liye rok diya.")
    except pyautogui.FailSafeException:
        speak("Mouse kone mein gaya, is liye foran rok diya.")
    finally:
        _stop.clear()
