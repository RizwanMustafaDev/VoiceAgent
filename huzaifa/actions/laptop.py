"""Laptop control (Qadam C): folder kholna, file dhoondna, Windows settings, brightness, battery, windows,
app band karna aur dark/light mode.

Hifazat:
- Har kaam ki tay shuda list (allowlist): AI sirf naam deta hai (jaise "downloads", "wifi", "chrome"); koi
  path, command ya program AI ki taraf se seedha nahi chalta.
- App band karna: pehle haan/nahi, phir Windows ko aam "band karo" ka paigham (taskkill bina /F): app bina save
  kiya kaam ho to khud poochti hai. Edge mana (Huzaifa ka interface Edge mein chalta hai).
- File dhoondna sirf aap ke apne folders (Desktop, Documents, Downloads, Pictures, Music, Videos, Huzaifa
  Projects, aur config "search_folders") mein. Program/script wali file (.exe, .bat, .py, .lnk...) KABHI nahi
  khulti: sirf Explorer mein select hoti hai. File ke naam sirf interface/console par, awaaz mein nahi.
- Brightness: PowerShell (WMI) ko sirf 0-100 ka number jata hai, koi AI ka text nahi.
Import par koi kaam nahi. Dependency sirf neeche ki taraf: config, confirm, logsetup, tts, ui_server,
actions.system (_volume_level). Ye module jarvis.py ko import nahi karta.
"""

import ctypes
import os
import re
import subprocess
import time
import winreg
from pathlib import Path

import pyautogui

from huzaifa import cancel as _cancel  # Batch C Completion Pass: audit ka nateeja (sirf standard library module)
from huzaifa import ui_server
from huzaifa.actions.system import _volume_level
from huzaifa.common import PowerStatus
from huzaifa.config import CONFIG, NAME
from huzaifa.confirm import confirm
from huzaifa.logsetup import print_private, redact
from huzaifa.tts import speak

_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: PowerShell/taskkill ki kaali window na chamke
HOME = Path.home()


# ----------------------------------------------------------------- folder kholna
def _user_folder(name: str):
    """Home ka folder; OneDrive backup ho to asal jagah OneDrive mein bhi dekho."""
    for base in (HOME, os.environ.get("OneDrive"), os.environ.get("OneDriveConsumer")):
        if base and Path(base, name).is_dir():
            return Path(base, name)
    return None


def _known_folders() -> dict:
    out = {key: _user_folder(sub) for key, sub in (("downloads", "Downloads"), ("documents", "Documents"),
           ("desktop", "Desktop"), ("pictures", "Pictures"), ("music", "Music"), ("videos", "Videos"))}
    pictures = out.get("pictures")
    out["screenshots"] = Path(pictures, f"{NAME} Screenshots") if pictures else None
    out["projects"] = Path(str(CONFIG.get("build_folder") or (HOME / "Huzaifa Projects")))
    return out


_FOLDER_ALIASES = {"download": "downloads", "document": "documents", "picture": "pictures", "photos": "pictures",
                   "video": "videos", "songs": "music", "screenshot": "screenshots", "huzaifa projects": "projects"}
_FOLDER_SPOKEN = {"downloads": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures",
                  "music": "Music", "videos": "Videos", "screenshots": "Screenshots", "projects": "Huzaifa Projects"}


def open_folder(folder: str):
    name = str(folder or "").lower().strip().removesuffix(" folder").strip()
    name = _FOLDER_ALIASES.get(name, name)
    drive = re.fullmatch(r"([a-z])(?::|:\\| drive)?", name)
    if drive:
        root = Path(f"{drive.group(1).upper()}:\\")
        if root.exists():
            os.startfile(str(root))
            speak(f"{drive.group(1).upper()} drive khol di.")
        else:
            speak("Ye drive laptop par nahi mili.")
        return
    path = _known_folders().get(name)
    if path is None:
        speak("Ye folder meri list mein nahi. Downloads, Documents, Desktop, Pictures, Music, Videos ya kisi drive "
              "ka naam lein.")
        return
    if not path.is_dir():
        speak(f"{_FOLDER_SPOKEN[name]} folder abhi bana hi nahi.")
        return
    os.startfile(str(path))
    speak(f"{_FOLDER_SPOKEN[name]} folder khol diya.")


# ----------------------------------------------------------------- file dhoondna
SEARCH_SECONDS = 4
SEARCH_MAX_DEPTH = 6
SEARCH_RESULTS = 5
_SKIP_DIRS = {"node_modules", "__pycache__", "venv", ".venv", "env", "site-packages", "appdata", "$recycle.bin",
              ".git", ".idea", ".vscode", "bin", "obj", "dist", "build", ".cache"}
_FILLER = {"file", "files", "wali", "wala", "ki", "ka", "ke", "ko", "the", "a", "my", "meri", "mera", "kholo",
           "khol", "do", "dhoondo", "dhoond", "open", "find", "فائل", "والی", "کی", "کا", "کو"}
# Ye files kabhi khud nahi khulti (khulte hi program/script chal sakta hai): sirf Explorer mein select
_NEVER_OPEN = {".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
               ".msi", ".msp", ".scr", ".pif", ".hta", ".reg", ".lnk", ".url", ".jar", ".py", ".pyw", ".cpl",
               ".appref-ms", ".application", ".msc", ".sys", ".dll", ".inf", ".iso", ".vhd", ".vhdx"}


def _search_roots() -> list:
    roots = [p for k, p in _known_folders().items() if p and k != "screenshots"]
    extra = CONFIG.get("search_folders")
    if isinstance(extra, list):
        roots += [Path(x) for x in extra if isinstance(x, str) and Path(x).is_absolute()]
    seen, out = set(), []
    for root in roots:
        key = os.path.normcase(str(root))
        if key not in seen and root.is_dir():
            seen.add(key)
            out.append(root)
    return out


def _search(words: list) -> list:
    """Naam mein saare lafz hon: [(mtime, path)] nayi pehle. Waqt ki had (SEARCH_SECONDS) ke saath."""
    found, deadline = [], time.monotonic() + SEARCH_SECONDS
    for root in _search_roots():
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            if time.monotonic() > deadline:
                break
            if len(Path(dirpath).parts) - base_depth >= SEARCH_MAX_DEPTH:
                dirnames[:] = []
            else:
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in _SKIP_DIRS]
            for fname in filenames:
                low = fname.lower()
                if all(w in low for w in words):
                    full = os.path.join(dirpath, fname)
                    try:
                        found.append((os.path.getmtime(full), full))
                    except OSError:
                        pass
    found.sort(reverse=True)
    return found[:SEARCH_RESULTS]


def find_file(name: str):
    words = [w for w in re.findall(r"\w+", str(name or "").lower()) if w not in _FILLER]
    if not words:
        speak("Kaunsi file chahiye, us ke naam ka koi lafz boliye.")
        return
    ui_server.state("thinking", "File dhoond raha hoon…")
    found = _search(words[:6])
    if not found:
        speak("Aap ke folders mein is naam ki koi file nahi mili.")
        return
    paths = [p for _, p in found]
    best = Path(paths[0])
    listing = "\n".join(f"{i}. {p}" for i, p in enumerate(paths, 1))
    print_private(f"(Mili files:\n{listing})", f"(Mili files: {len(paths)})")
    ui_server.message("hz", f"Ye files mili (nayi pehle):\n{listing}")
    more = f"{len(paths)} files mili, sab se nayi " if len(paths) > 1 else "File mil gayi, "
    if best.suffix.lower() in _NEVER_OPEN:
        subprocess.Popen(["explorer", f"/select,{best}"])
        speak(more + "Explorer mein dikha di hai. Program wali file main khud nahi kholta.")
        return
    os.startfile(str(best))
    speak(more + "khol di hai.")


# ----------------------------------------------------------------- Windows settings
SETTINGS_PAGES = {
    "home": "ms-settings:", "wifi": "ms-settings:network-wifi", "network": "ms-settings:network",
    "bluetooth": "ms-settings:bluetooth", "display": "ms-settings:display", "sound": "ms-settings:sound",
    "battery": "ms-settings:batterysaver", "power": "ms-settings:powersleep", "update": "ms-settings:windowsupdate",
    "apps": "ms-settings:appsfeatures", "storage": "ms-settings:storagesense", "notifications": "ms-settings:notifications",
    "privacy": "ms-settings:privacy", "personalization": "ms-settings:personalization",
    "background": "ms-settings:personalization-background", "mouse": "ms-settings:mousetouchpad",
    "keyboard": "ms-settings:typing", "language": "ms-settings:regionlanguage", "time": "ms-settings:dateandtime",
    "default_apps": "ms-settings:defaultapps", "about": "ms-settings:about", "vpn": "ms-settings:network-vpn",
}


def open_settings(page: str):
    key = str(page or "home").lower().strip().replace(" ", "_").replace("-", "_").replace("wi_fi", "wifi")
    uri = SETTINGS_PAGES.get(key)
    if uri is None:
        os.startfile(SETTINGS_PAGES["home"])
        speak("Woh khaas page nahi mila, Settings khol di hai.")
        return
    os.startfile(uri)
    speak("Settings khol di hai.")


# ----------------------------------------------------------------- brightness
_GET_B = ("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | "
          "Select-Object -First 1).CurrentBrightness")
_SET_B = ("Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | "
          "Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=[uint32]0;Brightness=[byte]$n}} | "
          "Out-Null; $n")
BRIGHTNESS_STEP = 20


def _powershell(script: str, timeout: float = 10):
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
    return r.returncode, (r.stdout or "").strip()


def brightness(mode: str, level=None):
    mode = str(mode or "up").lower()
    if mode == "set":
        value = _volume_level(level)  # wahi sakht 0-100 jaanch
        if value is None:
            speak("Brightness ka level samajh nahi aaya. Jaise kahen: brightness 50 kar do.")
            return
        script = f"$n={int(value)}; " + _SET_B.format()
    else:
        delta = -BRIGHTNESS_STEP if mode == "down" else BRIGHTNESS_STEP
        script = f"$b={_GET_B}; $n=[Math]::Max(0,[Math]::Min(100,$b+({int(delta)}))); " + _SET_B.format()
    try:
        code, out = _powershell(script)
    except (OSError, subprocess.TimeoutExpired):
        code, out = 1, ""
    if code != 0 or not out.strip().isdigit():
        speak("Is screen ki brightness yahan se nahi badal saki.")
        return
    speak(f"Brightness {int(out.strip())} percent kar di.")


# ----------------------------------------------------------------- battery
# PowerStatus (SYSTEM_POWER_STATUS) ab huzaifa/common.py mein (routine bhi istemal karta hai).
def battery():
    s = PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)) or s.BatteryFlag == 128 \
            or s.BatteryLifePercent == 255:
        speak("Battery ki maloomat nahi mil saki.")
        return
    text = f"Battery {s.BatteryLifePercent} percent hai"
    if s.ACLineStatus == 1:
        text += ", charger laga hua hai."
    else:
        secs = s.BatteryLifeTime
        if secs not in (0xFFFFFFFF, 0) and secs < 24 * 3600:
            h, m = divmod(secs // 60, 60)
            text += f", takreeban {h} ghante {m} minute chalegi." if h else f", takreeban {m} minute chalegi."
        else:
            text += ", charger nahi laga."
    speak(text)


# ----------------------------------------------------------------- windows
WINDOW_KEYS = {"show_desktop": ("win", "d"), "switch": ("alt", "tab"), "minimize": ("win", "down"),
               "maximize": ("win", "up"), "task_view": ("win", "tab")}
_WINDOW_SPOKEN = {"show_desktop": "Desktop dikha diya.", "switch": "Agli window par chala gaya.",
                  "minimize": "Window chhoti kar di.", "maximize": "Window bari kar di.", "task_view": "Theek hai."}


def window(mode: str):
    mode = str(mode or "").lower().strip()
    keys = WINDOW_KEYS.get(mode)
    if keys is None:
        speak("Window ki ye command samajh nahi aayi.")
        return
    pyautogui.hotkey(*keys)
    speak(_WINDOW_SPOKEN[mode])


# ----------------------------------------------------------------- app band karna
CLOSE_PROCESSES = {
    "chrome": ("chrome.exe",), "notepad": ("notepad.exe",), "calculator": ("CalculatorApp.exe", "calc.exe"),
    "paint": ("mspaint.exe",), "vs code": ("Code.exe",), "whatsapp": ("WhatsApp.exe", "WhatsApp.Root.exe"),
    "word": ("WINWORD.EXE",), "excel": ("EXCEL.EXE",), "powerpoint": ("POWERPNT.EXE",), "spotify": ("Spotify.exe",),
    "vlc": ("vlc.exe",), "telegram": ("Telegram.exe",), "zoom": ("Zoom.exe",), "photos": ("Photos.exe",),
}
_CLOSE_ALIASES = {"google chrome": "chrome", "vscode": "vs code", "visual studio code": "vs code", "calc": "calculator",
                  "microsoft word": "word", "ms word": "word", "microsoft excel": "excel", "ms excel": "excel"}


@_cancel.reports("close_app")  # taskkill ne kamyabi batayi = success; "nahi" = cancelled; baaqi failed
def close_app(app: str):
    name = str(app or "").lower().strip()
    name = _CLOSE_ALIASES.get(name, name)
    if name in ("edge", "microsoft edge", "msedge"):
        speak("Edge band karne se mera interface bhi band ho jayega, is liye Edge aap khud band karein.")
        return
    exes = CLOSE_PROCESSES.get(name)
    if exes is None:
        speak("Ye app band karna abhi meri list mein nahi.")
        return
    spoken = name.title() if name != "vs code" else "VS Code"
    if not confirm(f"{spoken} band kar dun? Bina save kiya kaam ho to app khud poochegi."):
        speak("Theek hai, band nahi kiya.")
        return
    closed = False
    for exe in exes:
        try:  # bina /F: aam "band karo" paigham, zabardasti nahi
            r = subprocess.run(["taskkill", "/IM", exe], capture_output=True, timeout=10, creationflags=_NO_WINDOW)
            closed = closed or r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    speak(f"{spoken} band kar diya." if closed else f"{spoken} abhi chal hi nahi raha tha, ya band nahi hua.")
    return closed or None  # audit: taskkill ka exit code 0


# ----------------------------------------------------------------- dark / light mode
_THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def theme(mode: str):
    mode = str(mode or "").lower().strip()
    if mode not in ("dark", "light"):
        speak("Dark ya light, kaunsa mode chahiye?")
        return
    value = 0 if mode == "dark" else 1
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _THEME_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, value)
            winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, value)
    except OSError as e:
        print_private(f"(Theme nahi badla: {e})", f"(Theme nahi badla: {redact(e)})")
        speak("Mode nahi badal saka.")
        return
    speak("Dark mode laga diya." if mode == "dark" else "Light mode laga diya.")
