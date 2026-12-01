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
- Request niji lage (contact ka naam / number, ya markazi brain._is_private: anjaan contact, paigham, type/likh...)
  to bhejne se pehle har dafa haan/nahi (B-1). Update par jo file Huzaifa ke likhne ke baad badli ya nayi ho, us ke
  online jane se pehle bhi haan/nahi (B-2). Key sirf GEMINI_API_KEY env se.
Import par koi network ya file ka kaam nahi. Dependency sirf neeche ki taraf: config, confirm, gemini_client,
logsetup, textutil, tts, ui_server, urdu_voice. Ye module jarvis.py ko import nahi karta.
"""

import datetime
import hashlib
import os
import re
import threading
import webbrowser
from pathlib import Path

from huzaifa import cancel as _cancel  # Batch C: ROKO (sirf standard library module)
from huzaifa import ui_server, urdu_voice
from huzaifa.config import CONFIG, NAME
from huzaifa.confirm import confirm
from huzaifa.contacts import CONTACTS_UNAVAILABLE, ONLINE_AI_BLOCKED_MESSAGE  # M1 final policy
from huzaifa.gemini_client import ask_text, gemini_key
from huzaifa.logsetup import print_private, redact
from huzaifa.textutil import strict_true
from huzaifa.tts import looks_private, speak

# Markazi privacy faisla (brain._is_private, wahi jo dimagh Gemini se pehle lagata hai). brain kisi action ko import
# nahi karta, is liye circular import nahi. Na mil sake to fail-closed: har request niji maani jati hai.
try:
    from huzaifa.brain import is_private as _is_private  # Batch A: public naam
except Exception:  # noqa: BLE001
    _is_private = None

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

# Is session mein Huzaifa ka banaya aakhri folder, aur us ki har file ka hash jo Huzaifa ne khud likha (sirf memory
# mein). Update par jo file is hash se mukhtalif ya nayi ho, us mein aap ki daali hui baat ho sakti hai (B-2).
_last = {"folder": None, "hashes": {}}
_lock = threading.Lock()   # ek waqt mein ek hi build


def _text_private(*texts) -> bool:
    """Markazi _is_private se: koi text niji lagta hai? Helper na ho ya ghalti de to True (fail-closed)."""
    if _is_private is None:
        return True
    try:
        return any(_is_private(t) for t in texts if isinstance(t, str) and t.strip())
    except Exception:  # noqa: BLE001
        return True


def _digest(text: str) -> str:
    """File ke text ka hash (line endings ek jaisi kar ke, taake Windows ki CRLF se farq na pare)."""
    return hashlib.sha256(text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")).hexdigest()


def _project_upload_ok(seen: dict) -> bool:
    """Update ke liye files Gemini ko jane se pehle (B-2). Sirf wohi files jo Huzaifa ne is session mein likhin aur
    tab se nahi badlin: koi nayi maloomat nahi, bina pooche. Koi bhi file badli ya nayi ho: hamesha haan/nahi (us mein
    aap ka number, pata, password ya koi aur niji baat ho sakti hai; har qisam pehchanne ka dawa nahi). Jaanch mein
    koi ghalti: sab files badli hui maano (fail-closed). File ka text kabhi print/log nahi hota."""
    try:
        known = _last.get("hashes") or {}
        changed = [rel for rel, text in seen.items() if known.get(rel) != _digest(text)]
        flagged = any(looks_private(seen[rel]) for rel in changed)
    except Exception:  # noqa: BLE001
        changed, flagged = list(seen) or ["?"], True
    if not changed:
        return True
    note = " Un mein phone number ya contact ka naam jaisa kuch bhi hai." if flagged else ""
    return confirm(f"Pichle project ki {len(changed)} files mere likhne ke baad badli ya nayi aayi hain, un mein aap "
                   f"ki koi niji baat ho sakti hai.{note} Tabdeeli ke liye ye files online Google Gemini ko jayengi. "
                   f"Bhejun?", sensitive=True)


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


def _project_text(folder: Path, seen: dict = None) -> str:
    """Update ke liye maujooda files (sirf hamari ijazat wali, had mein) model ko dikhane ke liye. seen (dict) diya ho
    to us mein wohi files (rel -> text) bhar di jati hain jo is text mein shamil hain (B-2 ki jaanch ke liye)."""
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
        if seen is not None:
            seen[rel] = text
    return "\n".join(blocks)


def _ask_in_background(user_input: str, ack: str):
    """Gemini ki request background mein; is dauran "bana raha hoon" bol do (koi extra intezar nahi)."""
    box = {}
    worker = threading.Thread(target=lambda: box.update(
        r=ask_text(MODEL, _SYSTEM.format(name=NAME, max_files=MAX_FILES), user_input, BUILD_TIMEOUT)), daemon=True)
    worker.start()
    speak(ack)
    ui_server.state("thinking", "Bana raha hoon…")
    # Batch C: join ki jagah har 0.2 s ROKO dekhte hue (wohi BUILD_TIMEOUT + 5 had). ROKO par request chhor di jati
    # hai (daemon thread; us ka jawab kabhi istemal nahi hota) aur caller koi file nahi likhta.
    if not _cancel.wait_for(worker, BUILD_TIMEOUT + 5) and _cancel.cancelled():
        return None, "ROKO"
    return box.get("r", (None, "waqt khatam"))


def _open(folder: Path, open_rel, written: list):
    """Sirf dekhne ke liye kholo, kabhi chalao nahi: .html browser mein, warna folder Explorer mein."""
    main = open_rel if open_rel in written else next((w for w in written if w.endswith((".html", ".htm"))), None)
    if main and main.endswith((".html", ".htm")):
        webbrowser.open((folder / main).resolve().as_uri())
        return "browser"
    os.startfile(str(folder))  # noqa: S606 (sirf folder: Explorer khulta hai)
    return "folder"


def _roko() -> bool:
    """Batch C checkpoint: ROKO aa chuka ho to batao aur True (caller aage koi qadam nahi uthata)."""
    if not _cancel.cancelled():
        return False
    print("(Banana ROKO se roka gaya)")
    _cancel.mark_stopped()  # audit: "cancelled" (sirf yahan; ROKO ke saath asal ghalti ho to "failed" hi)
    speak("Theek hai, rok diya. Koi file nahi likhi.")
    return True


@_cancel.reports("build")  # Batch C: True = success; ROKO / "nahi" = cancelled; baaqi = failed
def build_project(plan: dict, command: str):
    """run() se: action "build". Naya project banao, ya update=true par pichla (isi session wala) badlo.
    True sirf tab jab files likh kar khol di gayin (audit ke liye; Registry binding return nahi dekhti)."""
    if CONTACTS_UNAVAILABLE.is_set():  # M1: haan/nahi se PEHLE: Gemini ko kuch nahi, koi file nahi
        speak(ONLINE_AI_BLOCKED_MESSAGE)
        return None
    task = plan.get("task")
    task = (task if isinstance(task, str) and task.strip() else command).strip()[:MAX_TASK]
    update = strict_true(plan.get("update", False))
    if not task:
        speak("Kya banana hai, ye samajh nahi aaya. Dobara boliye.")
        return
    if not gemini_key():
        speak("Banane ke liye Gemini key chahiye, wo nahi mili.")
        return
    # B-1: purana jaal (contact ka naam / number) + markazi _is_private (anjaan contact, paigham, type/likh...).
    # Niji lage to har dafa haan/nahi, Gemini request se PEHLE; "haan" ke baghair kuch nahi bheja jata.
    if (looks_private(command) or looks_private(task) or _text_private(command, task)) and not confirm(
            "Is request mein niji baat lag rahi hai, jaise kisi ka naam, number ya paigham. Ye kaam online Google "
            "Gemini ko bheja jayega. Bhejun?", sensitive=True):
        speak("Theek hai, kuch nahi banaya.")
        return
    folder = _last["folder"] if update else None
    if update and (folder is None or not folder.is_dir()):
        update = False  # pichla project nahi: naya bana do
    if not _lock.acquire(blocking=False):
        speak("Ek cheez pehle hi ban rahi hai, us ke baad boliye.")
        return
    try:
        if _roko():  # Batch C: Gemini ko bhejne se pehle
            return None
        if update:
            seen = {}
            project = _project_text(folder, seen)
            if not _project_upload_ok(seen):  # B-2: badli/nayi files online jane se pehle haan/nahi
                speak("Theek hai, kuch nahi bheja.")
                return
            if _roko():  # Batch C: haan ke baad, bhejne se pehle
                return None
            user_input = f"Current project files:\n{project}\n\nChange request: {task}"
            content, reason = _ask_in_background(user_input, "Theek hai, tabdeeli kar raha hoon.")
        else:
            content, reason = _ask_in_background(f"Build this: {task}", "Theek hai, bana raha hoon. Thora sa waqt lagega.")
        if _roko():  # Batch C: jawab aa gaya ho tab bhi: folder banane / file likhne (destructive) se pehle
            return None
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
        hashes = dict(_last.get("hashes") or {}) if update else {}
        for rel in written:  # jo Huzaifa ne abhi khud likha (B-2: baad mein badla ho to pata chale)
            hashes[rel] = _digest(files[rel])
        _last["hashes"] = hashes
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
    return True
