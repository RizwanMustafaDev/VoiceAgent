"""'Bana kar do' (Qadam B): "mujhe login page bana do", "ek calculator app bana do", phir "is mein dark mode daal do".

Gemini (free tier) EK hi request mein poora chhota project (files) likhta hai; Huzaifa unhein NAYE folder mein rakh
kar browser (ya Explorer) mein khol deta hai. Aider ki nayi window se kai guna tez. Purane (maujooda) project mein
kaam ke liye coding_task (aider) pehle jaisa hai.

Hifazat:
- Files sirf build_folder (config, default "<home>\\Huzaifa Projects") ke andar ek NAYE folder mein; update sirf
  usi folder mein jo is session mein Huzaifa ne banaya. Kisi aur jagah koi file nahi likhi/badli jati.
- File ke naam ki sakht jaanch: sirf seedha relative path, ".." / drive / chhupi (.env jaisi) file nahi, sirf code
  aur text wali extensions (.bat, .ps1, .exe, .vbs waghaira kabhi nahi), Windows ke reserved naam nahi, had mein size.
- Bani hui cheez kabhi CHALAYI nahi jati: sirf .html browser mein khulta hai (web page ki tarah), baaqi ka folder
  Explorer mein. Python/script waghaira aap khud chalayein.
- Request mein contact ka naam ya phone number ho to bhejne se pehle haan/nahi. Key sirf GEMINI_API_KEY env se.
Import par koi network ya file ka kaam nahi. Dependency sirf neeche ki taraf: config, confirm, gemini_client,
logsetup, textutil, tts, ui_server, urdu_voice. Ye module jarvis.py ko import nahi karta.
"""

import datetime
import os
import re
import threading
import webbrowser
from pathlib import Path

from huzaifa import ui_server, urdu_voice
from huzaifa.config import CONFIG, NAME
from huzaifa.confirm import confirm
from huzaifa.gemini_client import ask_text, gemini_key
from huzaifa.logsetup import print_private, redact
from huzaifa.textutil import strict_true
from huzaifa.tts import looks_private, speak

MODEL = str(CONFIG.get("gemini_model") or "gemini-3.5-flash-lite")
BUILD_ROOT = Path(str(CONFIG.get("build_folder") or (Path.home() / "Huzaifa Projects")))
BUILD_TIMEOUT = 90
MAX_FILES = 8
MAX_FILE_CHARS = 150_000
MAX_TOTAL_CHARS = 300_000
MAX_TASK = 600
ALLOWED_EXT = {".html", ".htm", ".css", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".json", ".md", ".txt", ".svg",
               ".csv", ".xml", ".py", ".java", ".c", ".cpp", ".h", ".cs", ".php", ".sql", ".kt", ".dart"}
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\- .]{0,59}$")
_FILE_BLOCK = re.compile(r"^=== FILE: *(.+?) *===[ \t]*\r?\n(.*?)\r?\n=== END FILE ===", re.S | re.M)

_SYSTEM = """You are the builder inside {name}, a voice assistant on a Windows laptop. Build exactly what the user asks as a small, complete, working project.
Default to a single-page web app (index.html with CSS and JavaScript, no build step, no installs) unless the user asks for another language.
Reply EXACTLY in this format and nothing else:
SAY: <one short sentence in Roman Urdu (Latin letters) saying what you built>
URDU: <the same sentence in Urdu script>
NAME: <short folder name, lowercase English words joined with dashes>
OPEN: <the main file to open, e.g. index.html>
=== FILE: <relative path, e.g. index.html or css/style.css> ===
<full file content, no markdown fences>
=== END FILE ===
(repeat the FILE block for each file, at most {max_files} files)
Rules: modern, clean, good-looking, responsive design; short comments in simple English; never put real passwords, API keys or personal data; no code that deletes files, downloads or runs programs, or changes system settings. A login or signup page is front-end only, with a comment that real login needs a server.
When current project files are given, apply the change request and return EVERY file that changed with its full new content (same paths), plus SAY/URDU/NAME/OPEN."""

_last = {"folder": None}   # is session mein Huzaifa ka banaya aakhri folder (sirf memory mein)
_lock = threading.Lock()   # ek waqt mein ek hi build


def _safe_rel(path: str):
    """Model ka diya file path: mehfooz relative path (a/b.ext) ya None."""
    path = (path or "").strip().strip("`'\"").replace("\\", "/")
    if not path or len(path) > 120 or path.startswith("/") or ":" in path:
        return None
    parts = path.split("/")
    if len(parts) > 3:
        return None
    for part in parts:
        if not _PART.match(part) or part.endswith((".", " ")) or part.split(".")[0].lower() in _RESERVED:
            return None
    if Path(parts[-1]).suffix.lower() not in ALLOWED_EXT:
        return None
    return "/".join(parts)


def _strip_fences(content: str) -> str:
    text = content.strip("\r\n")
    if text.startswith("```") and text.rstrip().endswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rstrip()[:-3]
    return text.rstrip() + "\n"


def _parse(content: str):
    """(say, urdu, name, open_file, {path: text}, rad kiye gaye naam). Files na milen to files khaali."""
    head = content.split("=== FILE:", 1)[0]
    fields = {}
    for line in head.splitlines():
        key, sep, value = line.strip().strip("*").partition(":")
        if sep and key.strip().upper() in ("SAY", "URDU", "NAME", "OPEN"):
            fields[key.strip().upper()] = value.strip()
    files, rejected, total = {}, [], 0
    for raw_path, body in _FILE_BLOCK.findall(content):
        rel = _safe_rel(raw_path)
        body = _strip_fences(body)
        if rel is None or len(body) > MAX_FILE_CHARS or total + len(body) > MAX_TOTAL_CHARS or len(files) >= MAX_FILES:
            rejected.append(raw_path.strip()[:60])
            continue
        files[rel] = body
        total += len(body)
    name = re.sub(r"[^a-z0-9]+", "-", fields.get("NAME", "").lower()).strip("-")[:40] or "project"
    return fields.get("SAY", ""), fields.get("URDU") or None, name, _safe_rel(fields.get("OPEN", "")), files, rejected


def _inside(child: Path, folder: Path) -> bool:
    try:
        child.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def _write(folder: Path, files: dict):
    """Files folder ke andar likho (har path ki dobara jaanch). Wapas: likhi gayi files ke naam."""
    written = []
    for rel, text in files.items():
        target = folder / rel
        if not _inside(target.parent if target.parent.exists() else folder, folder):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not _inside(target, folder) or (target.exists() and not target.is_file()):
            continue
        target.write_text(text, encoding="utf-8")
        written.append(rel)
    return written


def _project_text(folder: Path) -> str:
    """Update ke liye maujooda files (sirf hamari ijazat wali, had mein) model ko dikhane ke liye."""
    blocks, total = [], 0
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or not _inside(path, folder):
            continue
        rel = _safe_rel(path.relative_to(folder).as_posix())
        if rel is None:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if total + len(text) > MAX_TOTAL_CHARS:
            break
        blocks.append(f"=== FILE: {rel} ===\n{text.rstrip()}\n=== END FILE ===")
        total += len(text)
    return "\n".join(blocks)


def _ask_in_background(user_input: str, ack: str):
    """Gemini ki request background mein; is dauran "bana raha hoon" bol do (koi extra intezar nahi)."""
    box = {}
    worker = threading.Thread(target=lambda: box.update(
        r=ask_text(MODEL, _SYSTEM.format(name=NAME, max_files=MAX_FILES), user_input, BUILD_TIMEOUT)), daemon=True)
    worker.start()
    speak(ack)
    ui_server.state("thinking", "Bana raha hoon…")
    worker.join(BUILD_TIMEOUT + 5)
    return box.get("r", (None, "waqt khatam"))


def _open(folder: Path, open_rel, written: list):
    """Sirf dekhne ke liye kholo, kabhi chalao nahi: .html browser mein, warna folder Explorer mein."""
    main = open_rel if open_rel in written else next((w for w in written if w.endswith((".html", ".htm"))), None)
    if main and main.endswith((".html", ".htm")):
        webbrowser.open((folder / main).resolve().as_uri())
        return "browser"
    os.startfile(str(folder))  # noqa: S606 (sirf folder: Explorer khulta hai)
    return "folder"


def build_project(plan: dict, command: str):
    """run() se: action "build". Naya project banao, ya update=true par pichla (isi session wala) badlo."""
    task = plan.get("task")
    task = (task if isinstance(task, str) and task.strip() else command).strip()[:MAX_TASK]
    update = strict_true(plan.get("update", False))
    if not task:
        speak("Kya banana hai, ye samajh nahi aaya. Dobara boliye.")
        return
    if not gemini_key():
        speak("Banane ke liye Gemini key chahiye, wo nahi mili.")
        return
    if (looks_private(command) or looks_private(task)) and not confirm(
            "Is request mein kisi ka naam ya number hai. Kya ise online bhej kar banwaun?", sensitive=True):
        speak("Theek hai, kuch nahi banaya.")
        return
    folder = _last["folder"] if update else None
    if update and (folder is None or not folder.is_dir()):
        update = False  # pichla project nahi: naya bana do
    if not _lock.acquire(blocking=False):
        speak("Ek cheez pehle hi ban rahi hai, us ke baad boliye.")
        return
    try:
        if update:
            user_input = f"Current project files:\n{_project_text(folder)}\n\nChange request: {task}"
            content, reason = _ask_in_background(user_input, "Theek hai, tabdeeli kar raha hoon.")
        else:
            content, reason = _ask_in_background(f"Build this: {task}", "Theek hai, bana raha hoon. Thora sa waqt lagega.")
        if not content:
            print(f"(Banane mein masla: Gemini se jawab nahi mila ({reason}))")
            speak("Abhi bana nahi saka, Gemini se jawab nahi mila. Thori der baad dobara boliye.")
            return
        say, urdu, name, open_rel, files, rejected = _parse(content)
        if rejected:
            print(f"(Ye files mehfooz nahi lagin, nahi likhin: {', '.join(rejected)})")
        if not files:
            print("(Banane mein masla: jawab mein koi mehfooz file nahi mili)")
            speak("Maaf kijiye, is dafa theek se nahi ban saka. Dobara boliye.")
            return
        if not update:
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            folder = BUILD_ROOT / f"{name}-{stamp}"
            folder.mkdir(parents=True, exist_ok=False)
        written = _write(folder, files)
        if not written:
            speak("Maaf kijiye, files likhi nahi ja sakin.")
            return
        _last["folder"] = folder
        where = _open(folder, open_rel, written)
    except OSError as e:
        print(f"(Banane mein masla: file/folder ({type(e).__name__}))")
        speak("Files rakhne mein masla aa gaya.")
        return
    finally:
        _lock.release()
    say = say or ("Tabdeeli kar di hai." if update else "Bana diya hai.")
    detail = f"{say}\n\nFolder: {folder}\nFiles: {', '.join(written)}"
    print_private(f"\n{NAME} (bana diya):\n{detail}", f"(Bana diya: {len(written)} files, {redact(str(folder))})")
    ui_server.message("hz", detail)
    if urdu:
        urdu_voice.remember(say, urdu)
    speak(say, show=False)
    speak("Browser mein khol diya hai." if where == "browser" else "Folder khol diya hai.")
