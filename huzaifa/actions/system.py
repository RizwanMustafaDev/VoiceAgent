"""Windows/system ke kaam: app kholna (list ya Windows Search), type_text, YouTube, volume, media keys,
screenshot aur power (lock/shutdown/restart/cancel).

Import par koi kaam nahi: sirf constants aur functions banti hain. Koi app, website, key, screenshot ya
network import par nahi chhuye jate.

Shared objects: koi nayi state nahi. Windows API helpers (_kernel32, foreground_window, is_same_window,
clipboard snapshot/restore) huzaifa.winapi wali wahi EK copy hain (koi naya WinDLL/handle nahi). power() ka
lock pehle ki tarah ctypes.windll.user32 (Python ki shared copy) se. confirm() huzaifa.confirm wala (wahi sakht
haan/nahi aur _CONFIRMING).

open_website() yahan nahi: woh FIXED_REPLIES (jarvis.py) istemal karta hai, is liye abhi jarvis.py mein hai.
Dependency sirf neeche ki taraf: config, confirm, logsetup, textutil, tts, winapi. Ye module jarvis.py ko
import nahi karta.
"""

import ctypes
import datetime
import os
import re
import subprocess
import time
import urllib.parse
import webbrowser
from pathlib import Path

import pyautogui
import pyperclip
import requests

from huzaifa import cancel as _cancel  # Batch C Completion Pass: audit ka nateeja (sirf standard library module)
from huzaifa.config import NAME
from huzaifa.confirm import confirm
from huzaifa.logsetup import print_private, redact
from huzaifa.textutil import strict_true
from huzaifa.tts import speak
from huzaifa.winapi import _clipboard_restore, _clipboard_snapshot, _kernel32, foreground_window, is_same_window


APP_COMMANDS = {
    "notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint",
    "file explorer": "explorer", "explorer": "explorer", "cmd": "cmd", "command prompt": "cmd",
    "settings": "ms-settings:", "chrome": "chrome", "google chrome": "chrome",
    "edge": "msedge", "vs code": "code", "vscode": "code", "visual studio code": "code",
    "task manager": "taskmgr", "whatsapp": "whatsapp:",
    # Qadam C: aur apps (Windows ke "App Paths" ya protocol se; na chale to pehle ki tarah Windows search)
    "word": "winword", "microsoft word": "winword", "excel": "excel", "microsoft excel": "excel",
    "powerpoint": "powerpnt", "control panel": "control", "camera": "microsoft.windows.camera:",
    "microsoft store": "ms-windows-store:", "store": "ms-windows-store:", "photos": "ms-photos:",
    "clock": "ms-clock:", "alarm": "ms-clock:", "snipping tool": "ms-screenclip:", "spotify": "spotify:",
    "maps": "bingmaps:", "calendar": "outlookcal:", "mail": "outlookmail:",
}


@_cancel.reports("open_app")  # list wali app khuli = success; Windows search ka Enter = unknown; baaqi failed
def open_app(app: str):
    app = (app or "").lower().strip()
    cmd = APP_COMMANDS.get(app)
    if cmd:
        try:
            os.startfile(cmd)
            return True  # audit: Windows ne kholna qubool kiya
        except OSError:
            pass
    # Warna Windows search se kholo: jo pehle aaye wohi khulta hai, is liye pehle pooch lo
    if not app:
        speak("Kaunsi app kholni hai, ye samajh nahi aaya.")
        return
    # App ka naam (AI ke zariye aap ka bola hua) online awaaz ko nahi: sirf console par, sawal tay shuda.
    print_private(f"(Windows search se kholne wali app: {app})", f"(Windows search se app: {redact(app)})")
    # pyautogui.write() Urdu/non-ASCII harf chupchap chhor deta hai (adhoora naam -> ghalat app), aur "\n"
    # jaise control harf par Enter daba deta hai. Aisa naam ho to koi key dabaye baghair mana.
    if not all(ch.isascii() and ch.isprintable() for ch in app):
        print("(App ke naam mein Urdu/non-ASCII ya control harf hain, Windows search se nahi khola)")
        speak("Is app ka naam Windows search se nahi khola ja sakta, is liye app nahi kholi.")
        return
    # Policy pehle jaisi (setting ke mutabiq): ye kaam M2 ki sensitive list mein nahi, faisla user ka
    if not confirm("Ye app Windows search se kholun?", setting_applies=True):
        speak("Theek hai, nahi khola.")
        return
    pyautogui.press("win")
    # Pakka karo ke samne waqai Windows Start/Search hai, warna naam aur Enter kisi aur window mein jate
    if not _wait_for_search():
        _, title, exe = foreground_window()
        print_private(f"(Windows Search samne nahi aaya: '{title}' / {exe})",
                      f"(Windows Search samne nahi aaya: {redact(title)} / {exe})")
        # Esc bhi nahi: samne anjaan window hai, us ko koi key nahi bhejni
        speak("Windows search theek se nahi khula, is liye app nahi kholi.")
        return
    for ch in app:  # har harf se pehle: likhte likhte window badli to baaqi harf kahin aur na jayein
        if not _search_is_active():
            speak("Likhte waqt Windows search samne se hat gaya, is liye app nahi kholi.")
            return
        pyautogui.write(ch)
        time.sleep(0.05)
    time.sleep(1.5)
    if not _search_is_active():  # Enter se foran pehle dobara
        speak("Windows search ab samne nahi, is liye Enter nahi dabaya aur app nahi kholi.")
        return
    pyautogui.press("enter")
    return _cancel.UNKNOWN  # audit: Enter dabaya, lekin kaunsi app khuli ye code pakka nahi karta


# Windows Start/Search ke program (Windows 10/11). Is ke ilawa koi bhi program ho to likhna mana (fail-closed).
SEARCH_EXES = {"searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe"}


def _search_is_active() -> bool:
    """Samne abhi Windows Start/Search hai? (program ke naam se; handle Start -> Search par badal jata hai)"""
    hwnd, _, exe = foreground_window()
    return bool(hwnd) and exe in SEARCH_EXES


def _wait_for_search(timeout: float = 2.5) -> bool:
    """Win dabane ke baad Start/Search ke samne aane ka intezar (zyada se zyada timeout second)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if _search_is_active():
            return True
        time.sleep(0.1)
    return False


# Terminal/console mein paste hua text (line break ke sath) command ban kar chal sakta hai: wahan likhna mana
TERMINAL_EXES = {
    "cmd.exe", "powershell.exe", "powershell_ise.exe", "pwsh.exe", "windowsterminal.exe", "wt.exe",
    "conhost.exe", "openconsole.exe", "mintty.exe", "git-bash.exe", "bash.exe", "sh.exe", "wsl.exe",
    "wslhost.exe", "ubuntu.exe", "alacritty.exe", "wezterm-gui.exe", "putty.exe", "kitty.exe",
}
# GetConsoleWindow.restype aur is_same_window() ab huzaifa/winapi.py mein (upar import).


def _short_window_name(title: str, exe: str) -> str:
    """Bolne ke liye window ka chhota naam: title (40 harf tak), warna program ka naam."""
    name = (title or "").strip() or os.path.splitext(exe or "")[0]
    return name if len(name) <= 40 else name[:37].rstrip() + "..."


@_cancel.reports("type_text")  # paste hua = unknown (app ne liya ya nahi pakka nahi); "nahi" = cancelled
def type_text(text: str):
    """Jis window mein likhna hai us ka naam aur poora text suna kar haan/nahi, phir clipboard se paste
    (Urdu bhi theek aati hai). Haan ke baad aur paste se foran pehle wohi window pakki ki jati hai.
    Clipboard ka poora purana data pehle bachaya aur baad mein wapas rakha jata hai."""
    text = text if isinstance(text, str) else ""
    if not text.strip():
        speak("Kya likhna hai, ye samajh nahi aaya.")
        return
    # 1) Haan/nahi se pehle samne wali window yaad karo; pehchani na jaye ya terminal ho to mana
    hwnd, title, exe = foreground_window()
    if not hwnd or not exe:
        print(f"(type_text: window pehchani nahi gayi: hwnd={hwnd}, exe='{exe}')")
        speak("Samne wali window pehchani nahi ja saki, is liye nahi likha.")
        return
    own_console = _kernel32.GetConsoleWindow()
    if exe in TERMINAL_EXES or (own_console and hwnd == own_console):
        print_private(f"(type_text: terminal/console window: '{title}' / {exe})",
                      f"(type_text: terminal/console window: {redact(title)} / {exe})")
        speak("Samne terminal ya console window hai. Us mein likhna mehfooz nahi, is liye nahi likha.")
        return
    where = _short_window_name(title, exe)
    if not confirm(f"{where} mein ye likhun: {text}?", sensitive=True):
        speak("Theek hai, nahi likha.")
        return
    # 2) Haan ke baad: wohi window samne ho
    if not is_same_window(hwnd):
        speak(f"Window badal gayi, {where} ab samne nahi, is liye nahi likha.", sensitive=True)
        return
    # 3) Clipboard bachao; na bach sake to use chhedo hi mat
    saved = _clipboard_snapshot()
    if saved is None:
        speak("Clipboard abhi kisi aur program ke paas hai, is liye nahi likha.")
        return
    pasted, error = False, None
    try:
        pyperclip.copy(text)
        # 4) Ctrl+V se bilkul pehle dobara wohi window
        if is_same_window(hwnd):
            pyautogui.hotkey("ctrl", "v")
            pasted = True
            time.sleep(1.0)  # app clipboard parh le, phir purana clipboard wapas
    except Exception as e:
        error = e
        print(f"(type_text: paste mein masla: {e})")
    finally:
        restored = _clipboard_restore(saved)  # har raaste mein wapas rakhne ki koshish
        if not restored:
            print("(type_text: purana clipboard poori tarah wapas nahi rakh saka)")
    clip_note = "" if restored else " Aap ka purana clipboard bhi poori tarah wapas nahi aa saka."
    if error is not None and not pasted:
        speak(f"Likhte waqt masla aa gaya, is liye nahi likha.{clip_note}")
    elif not pasted:
        speak(f"Paste se pehle window badal gayi, is liye {where} mein nahi likha.{clip_note}", sensitive=True)
    elif error is not None:
        speak(f"{where} mein paste kar diya tha, lekin baad mein masla aaya.{clip_note}", sensitive=True)
        return _cancel.UNKNOWN  # audit: Ctrl+V dab chuka tha
    else:
        speak(f"{where} mein likh diya.{clip_note}", sensitive=True)
        return _cancel.UNKNOWN  # audit: sahi window mein Ctrl+V, lekin text pahuncha ya nahi code pakka nahi karta


def youtube(query: str, play: bool = True):
    play = strict_true(play)  # sirf saaf true ("true"/1/"yes"); "false", "0", "no", None, "" = sirf search
    search = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query or "")
    if play and query:
        try:  # search page se pehli video ka id nikal kar seedha chala do
            html = requests.get(search, timeout=10,
                                headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}).text
            m = re.search(r'"videoId":"([\w-]{11})"', html)
            if m:
                webbrowser.open(f"https://www.youtube.com/watch?v={m.group(1)}")
                return
        except requests.RequestException:
            pass
    webbrowser.open(search)


def _volume_level(level):
    """Volume "set" ka level: 0 se 100 tak ka saaf number (jaise 40, 40.0, "40", "40%"), warna None.
    None, True/False, ghair numeric, NaN ya 0-100 se bahar = None (volume nahi badlega)."""
    if level is None or isinstance(level, bool):
        return None
    try:
        value = float(str(level).strip().rstrip("%").strip())
    except ValueError:
        return None
    if not 0 <= value <= 100:  # NaN bhi yahan ruk jata hai
        return None
    return int(round(value))


def volume(mode: str, level=None):
    # Har volume key 2% badalti hai
    if mode == "mute":
        pyautogui.press("volumemute")
    elif mode == "set":
        value = _volume_level(level)
        if value is None:  # level na ho ya ghalat ho: awaaz bilkul na badlo
            speak("Volume ka level samajh nahi aaya, is liye volume nahi badla. Jaise kahen: volume 40 kar do.")
            return
        pyautogui.press("volumedown", presses=50, interval=0.01)  # pehle 0 par
        pyautogui.press("volumeup", presses=value // 2, interval=0.01)
    elif mode == "down":
        pyautogui.press("volumedown", presses=5, interval=0.02)  # 10% kam
    else:
        pyautogui.press("volumeup", presses=5, interval=0.02)    # 10% zyada


MEDIA_KEYS = {"playpause": "playpause", "next": "nexttrack", "previous": "prevtrack"}  # sirf yahi modes


def media(mode: str):
    key = MEDIA_KEYS.get(mode) if isinstance(mode, str) else None
    if key is None:  # anjaan mode: koi key nahi dabani
        print_private(f"(Media ka anjaan mode '{mode}', koi key nahi dabayi)",
                      f"(Media ka anjaan mode {redact(mode)}, koi key nahi dabayi)")
        speak("Maaf kijiye, ye media command samajh nahi aayi.")
        return
    pyautogui.press(key)


def screenshot():
    folder = Path.home() / "Pictures" / f"{NAME} Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now()
    base = now.strftime("screenshot_%Y-%m-%d_%H-%M-%S") + f"-{now.microsecond // 1000:03d}"  # milliseconds
    n = 0
    while True:  # naam pehle apne liye pakka karo ("xb": sirf nayi file), maujood ho to _1, _2 ...
        path = folder / (f"{base}.png" if n == 0 else f"{base}_{n}.png")
        try:
            with open(path, "xb"):
                pass
            break
        except FileExistsError:
            n += 1
    try:
        pyautogui.screenshot(str(path))  # apni hi banayi khaali file par, kisi purani tasveer ke upar nahi
    except Exception:
        try:
            path.unlink()  # sirf apni khaali jagah hatao
        except OSError:
            pass
        raise
    speak(f"Screenshot le liya, Pictures mein {NAME} Screenshots folder mein save hai.")
    print_private(f"({path})", f"(Screenshot: {path.name})")  # poore path mein Windows username hai


@_cancel.reports("power")  # Completion Pass: Windows ka jawab / shutdown ka exit code = success, warna failed
def power(mode: str):
    # Audit ke liye sirf Windows ke apne jawab pakre jate hain (wohi calls, wohi arguments, wohi paigham).
    if mode == "lock":
        return bool(ctypes.windll.user32.LockWorkStation()) or None  # non-zero = lock hua
    elif mode == "sleep":
        if not confirm("Laptop ko sleep kar dun?"):
            speak("Theek hai, sleep nahi kiya.")
            return
        speak("Theek hai, sleep kar raha hoon.")
        return bool(ctypes.windll.powrprof.SetSuspendState(False, False, False)) or None  # sleep (hibernate nahi)
    elif mode == "cancel":
        if not confirm("Laptop ka shutdown ya restart rok dun?"):
            speak("Theek hai, kuch nahi roka.")
            return
        r = subprocess.run(["shutdown", "/a"], capture_output=True)
        speak("Theek hai, shutdown rok diya.")
        return r.returncode == 0 or None  # 0 = Windows ne shutdown roka (koi shutdown tha hi nahi = non-zero)
    elif mode in ("shutdown", "restart"):
        word = "band" if mode == "shutdown" else "restart"
        if not confirm(f"Laptop {word} kar dun?"):
            speak("Theek hai, kuch nahi kiya.")
            return
        # 60 s: "shutdown cancel karo" + us ke haan/nahi ke liye kaafi waqt
        r = subprocess.run(["shutdown", "/s" if mode == "shutdown" else "/r", "/t", "60"], capture_output=True)
        speak(f"Laptop 60 second mein {word} ho jayega. Rokna ho to kahen, shutdown cancel karo.")
        return r.returncode == 0 or None  # success = Windows ne 60 s wala shutdown/restart tay kar diya
