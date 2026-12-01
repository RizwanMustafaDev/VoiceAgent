"""Code push (GitHub): "mera Huzaifa ka code push kar do", "online academy ka code push karo".

Huzaifa wohi qadam uthata hai jo ek samajhdar developer push se pehle uthata hai:
1. Project: config "git_projects" ke naam, ya laptop par khud dhoonde git projects (config "git_search_folders" +
   Desktop/Documents/build_folder, folder ke naam se; ek naam ke kai hon to list dikha kar poochta hai). Folder mein
   apna .git, branch aur "origin" lazmi.
2. GitHub ki taaza haalat (git fetch): wahan naya code ho to pehle pull ki ijazat.
3. Hifazati jaanch, un SAB files par jo push hongi (nayi/badli hui, aur pehle se commit magar push na hui):
   - niji / faltu files: .env, keys (.pem/.key), credentials, contacts/reminders/memory json, logs, database,
     wakeword_data, node_modules, venv, __pycache__ ...
   - file ke andar secret: Google/OpenAI/GitHub/Slack/AWS keys, private key, password = "..." (sirf file ka naam
     aur line number batata hai, secret KABHI nahi parhta/bolta/dikhata)
   - bohat bari file (50 MB+; GitHub 100 MB se bari file rad karta hai)
   - adhoori merge ke nishan (<<<<<<< / >>>>>>>), aur Python files mein syntax ki ghalti
4. Masla mile to pehle batata hai, phir POOCHTA hai "theek karun?". Theek karna = file ko .gitignore mein dalna (aur
   pehle se track ho to "git rm --cached": file laptop par rehti hai, sirf git se hat-ti hai). Jo masla khud theek
   nahi ho sakta (secret pehle hi commit ho chuka, merge adhoori) wahan push ROK deta hai aur wajah batata hai.
5. Aakhir mein files ki list interface mein + "push karun?" tasdeeq, phir commit aur push. Force push kabhi nahi,
   sirf maujooda branch, history kabhi nahi badalta.
Privacy: file ke naam sirf interface/console par; awaaz mein sirf ginti. Log mein sirf ginti.
Import par koi kaam nahi. Dependency sirf neeche ki taraf: common, config, confirm, logsetup, tts, ui_server.
Ye module jarvis.py ko import nahi karta.
"""

import ast
import datetime
import difflib
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from huzaifa import cancel as _cancel  # Batch C: ROKO (sirf standard library module)
from huzaifa import ui_server
from huzaifa.common import PRIVATE_FILE_PATTERN, SECRET_PATTERNS, norm_name
from huzaifa.config import BASE, CONFIG
from huzaifa.confirm import confirm
from huzaifa.logsetup import print_private
from huzaifa.tts import speak

_NO_WINDOW = 0x08000000
BIG_WARN = 50 * 1024 * 1024
SCAN_MAX_BYTES = 1_000_000
MAX_LIST = 25

# Niji ya faltu file ka pattern aur secret patterns ab huzaifa/common.py mein (public: PRIVATE_FILE_PATTERN,
# SECRET_PATTERNS; deploy aur relay bhi wahi istemal karte hain). Is file ke andar purane naam wese hi.
_PRIVATE_FILE = PRIVATE_FILE_PATTERN
_SECRETS = SECRET_PATTERNS
_JUNK_DIRS = ("logs/", "wakeword_data/", "node_modules/", "__pycache__/", ".venv/", "venv/", ".aider", "dist/",
              "build/", ".idea/", ".vscode/")
_CONFLICT = re.compile(r"^(?:<<<<<<< |>>>>>>> )", re.M)


# ----------------------------------------------------------------- git chalana
def _git(folder: Path, *args, timeout: float = 30):
    """git command (shell nahi, koi window nahi, terminal mein password na maange). (code, stdout, stderr)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(folder), *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=_NO_WINDOW, env=env)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "waqt khatam"
    except OSError as e:
        return 127, "", type(e).__name__


def _count(folder: Path, revs: str) -> int:
    code, out, _ = _git(folder, "rev-list", "--count", revs)
    out = out.strip()
    return int(out) if code == 0 and out.isdigit() else 0


# ----------------------------------------------------------------- projects: config + khud dhoondna
DISCOVER_SECONDS = 4
DISCOVER_DEPTH = 4
_SKIP_SCAN = {"node_modules", "vendor", "venv", ".venv", "env", "dist", "build", "__pycache__", "$recycle.bin",
              "system volume information", "windows", "program files", "program files (x86)", "programdata",
              "appdata", "site-packages", ".cache", ".gradle", ".idea", ".vscode", "target", "bin", "obj"}
_found_cache = {"list": None}


_norm = norm_name  # naam ka normalize ab huzaifa/common.py mein (deploy bhi istemal karta hai)


def _search_roots() -> list:
    roots = CONFIG.get("git_search_folders")
    roots = [str(r) for r in roots if isinstance(r, str)] if isinstance(roots, list) else []
    home = Path.home()
    roots += [str(home / "Desktop"), str(home / "Documents"), str(CONFIG.get("build_folder") or "")]
    seen, out = set(), []
    for r in roots:
        if r and os.path.isdir(r) and os.path.normcase(r) not in seen:
            seen.add(os.path.normcase(r))
            out.append(Path(r))
    return out


def _discover(refresh: bool = False) -> list:
    """Laptop ke git projects (jin mein .git ho): [(naam, parent naam, folder)]. Waqt ki had ke saath, session cache.
    Repo mil jaye to us ke andar nahi utarte."""
    if _found_cache["list"] is not None and not refresh:
        return _found_cache["list"]
    found, seen, deadline = [], set(), time.monotonic() + DISCOVER_SECONDS
    for root in _search_roots():
        base = len(root.parts)
        for dirpath, dirnames, _files in os.walk(root):
            if time.monotonic() > deadline:
                break
            if ".git" in dirnames:
                key = os.path.normcase(dirpath)
                if key not in seen:
                    seen.add(key)
                    p = Path(dirpath)
                    found.append((_norm(p.name), _norm(p.parent.name), p))
                dirnames[:] = []
                continue
            if len(Path(dirpath).parts) - base >= DISCOVER_DEPTH:
                dirnames[:] = []
            else:
                dirnames[:] = [d for d in dirnames if not d.startswith((".", "$")) and d.lower() not in _SKIP_SCAN]
    _found_cache["list"] = found
    return found


def _projects() -> dict:
    """Naam -> folder: pehle config "git_projects" (aap ke rakhe naam), phir khud dhoonde gaye (folder ka naam)."""
    raw = CONFIG.get("git_projects")
    projects = {_norm(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    projects.setdefault("huzaifa", str(BASE))
    for name, _parent, folder in _discover():
        projects.setdefault(name, str(folder))
    return projects


def pick_project(name: str):
    """(naam, folder), ya (None, None) agar na mile, ya ("?", [folders]) agar ek naam ke kai projects hon.
    Naam thora mukhtalif ho to bhi (difflib); "vue tut studio 5" jaise parent ke naam se bhi.
    Public (Batch A): deploy bhi isi se project dhoondhta hai."""
    want = re.sub(r"\b(?:ka|ki|ke|ko|mera|meri|mere|project|code|wala|wali|folder|repo)\b", " ", str(name or "").lower())
    want = _norm(want)
    if not want:
        return None, None
    explicit = CONFIG.get("git_projects") if isinstance(CONFIG.get("git_projects"), dict) else {}
    for key, folder in explicit.items():  # aap ke rakhe naam sab se pehle
        if _norm(key) == want:
            return _norm(key), str(folder)
    if want == "huzaifa":
        return "huzaifa", str(BASE)
    for attempt in (False, True):  # na mile to ek dafa dobara dhoondo (naya project bana ho)
        found = _discover(refresh=attempt)
        exact = [f for f in found if want in (f[0], f"{f[1]} {f[0]}")]
        if not exact:
            exact = [f for f in found if want in f"{f[1]} {f[0]}" or (len(f[0]) > 2 and f[0] in want)]
        if not exact:
            names = list({f[0] for f in found})
            close = difflib.get_close_matches(want, names, n=1, cutoff=0.7)
            exact = [f for f in found if close and f[0] == close[0]]
        if len(exact) == 1:
            return exact[0][0], str(exact[0][2])
        if len(exact) > 1:
            return "?", [str(f[2]) for f in exact]
    for key, folder in explicit.items():  # config ke naam thore mukhtalif bole hon
        if _norm(key) in want or want in _norm(key):
            return _norm(key), str(folder)
    return None, None


_pick_project = pick_project  # purana naam (isi file ke andar aur purane references ke liye)


def list_projects():
    """'kaun kaun se projects hain': interface mein list, awaaz mein ginti."""
    ui_server.state("thinking", "Projects dhoond raha hoon…")
    found = _discover(refresh=True)
    explicit = CONFIG.get("git_projects") if isinstance(CONFIG.get("git_projects"), dict) else {}
    rows = [f"{k} → {v}" for k, v in explicit.items()] + [f"{n} → {p}" for n, _, p in found]
    _show("Ye projects push ho sakte hain (naam → folder):", rows)
    speak(f"Mujhe {len(found)} git projects mile. List interface mein hai. Kisi ka naam le kar kahein: "
          "is ka code push kar do.")


def _status(folder: Path) -> list:
    """[(XY, path)] nayi/badli/hati files (porcelain -z, Unicode naam theek)."""
    code, out, _ = _git(folder, "status", "--porcelain=v1", "-z", "-uall")
    if code != 0:
        return []
    parts, items, i = out.split("\0"), [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, path = entry[:2], entry[3:]
        if xy[0] in "RC":  # rename/copy: agla hissa purana naam
            i += 1
        items.append((xy, path))
    return items


# ----------------------------------------------------------------- jaanch
def _scan_file(folder: Path, rel: str) -> list:
    """Ek file ke masle: [(qisam, tafseel)]. Secret ki value kabhi wapas nahi aati, sirf qisam aur line."""
    issues = []
    low = rel.replace("\\", "/").lower()
    if _PRIVATE_FILE.search(low):
        issues.append(("private", "niji ya secret wali file"))
    elif any(low.startswith(d) or f"/{d}" in low for d in _JUNK_DIRS):
        issues.append(("junk", "faltu/niji folder ki file"))
    path = folder / rel
    try:
        size = path.stat().st_size
    except OSError:
        return issues
    if size > BIG_WARN:
        issues.append(("big", f"{size // (1024 * 1024)} MB ki file"))
        return issues
    if size > SCAN_MAX_BYTES:
        return issues
    try:
        data = path.read_bytes()
    except OSError:
        return issues
    if b"\0" in data[:8192]:
        return issues  # binary (tasveer waghaira)
    text = data.decode("utf-8", errors="replace")
    for label, pattern in _SECRETS:
        m = pattern.search(text)
        if m:
            issues.append(("secret", f"{label}, line {text.count(chr(10), 0, m.start()) + 1}"))
            break
    m = _CONFLICT.search(text)
    if m:
        issues.append(("conflict", f"adhoori merge ke nishan, line {text.count(chr(10), 0, m.start()) + 1}"))
    if low.endswith(".py"):
        try:
            ast.parse(text, rel)
        except SyntaxError as e:
            issues.append(("syntax", f"Python ki ghalti, line {e.lineno}"))
    return issues


def _ignore(folder: Path, files: list, tracked: set):
    """Files ko .gitignore mein dalo; pehle se track hon to git se hatao (laptop par rehti hain)."""
    gitignore = folder / ".gitignore"
    try:
        existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    except OSError:
        existing = ""
    lines = [f"/{f}" for f in files if f"/{f}" not in existing.splitlines()]
    if lines:
        block = ("\n" if existing and not existing.endswith("\n") else "") + \
                "\n# Huzaifa ne push se pehle jora (niji/faltu files)\n" + "\n".join(lines) + "\n"
        with open(gitignore, "a", encoding="utf-8") as fh:
            fh.write(block)
    for f in files:
        if f in tracked:
            _git(folder, "rm", "--cached", "--quiet", "--", f)


def _show(title: str, rows: list):
    text = title + "\n" + "\n".join(f"- {r}" for r in rows[:MAX_LIST])
    if len(rows) > MAX_LIST:
        text += f"\n… aur {len(rows) - MAX_LIST}"
    ui_server.message("hz", text)
    print_private(f"({text})", f"({title.split(':')[0]}: {len(rows)})")


# ----------------------------------------------------------------- push
def _roko(note: str = "") -> bool:
    """Batch C checkpoint (sirf do git commands ke DARMIYAN; chalti git command kabhi nahi maari jati, taake repo
    adhoori haalat mein na rahe). ROKO aa chuka ho to batao aur True: caller agla qadam nahi uthata."""
    if not _cancel.cancelled():
        return False
    print("(Push ROKO se roka gaya)")
    _cancel.mark_stopped()  # audit: "cancelled" (deploy ke andar ho to deploy bhi); asal ghalti par ye nahi chalta
    speak("Theek hai, push rok diya." + note)
    return True


_COMMIT_SAFE = " Commit laptop par mehfooz hai, GitHub par kuch nahi gaya."


@_cancel.reports("git_push")  # Batch C: True = success; ROKO / aakhri "nahi" = cancelled; baaqi = failed
def git_push(project: str = "", message: str = "", folder=None) -> bool:
    """True = code GitHub par hai (push hua, ya pehle se tha). False = push nahi hua (masla, ya aap ne mana kiya).
    folder: deploy jaisa caller seedha folder de (naam dhoondne ki zaroorat nahi).
    Batch C: ROKO har qadam ke darmiyan dekha jata hai; return value (bool) pehle jaisi."""
    if shutil.which("git") is None:
        speak("Is laptop par git install nahi hai, is liye push nahi ho sakta.")
        return False
    if folder is not None:
        name = str(project or Path(folder).name)
    elif not str(project or "").strip():
        speak("Kaunse project ka code push karna hai? Naam boliye, ya kahein: projects ki list dikhao.")
        return False
    else:
        ui_server.state("thinking", "Project dhoond raha hoon…")
        name, folder = _pick_project(project)
    if name == "?":
        _show("Is naam ke kai projects hain:", folder)
        speak(f"Is naam ke {len(folder)} projects hain, list interface mein hai. Saath mein upar wale folder ka naam "
              "bhi boliye, jaise: vue tut studio 5.")
        return False
    if not name:
        speak("Ye project nahi mila. Kahein: projects ki list dikhao, phir us mein se naam boliye.")
        return False
    folder = Path(folder)
    if not (folder / ".git").exists():
        speak(f"{name} ka folder abhi git repo nahi hai. Pehli dafa us ka GitHub repo bana kar link set karna hoga.",
              sensitive=True)  # P-3: project ka naam sirf offline awaaz mein
        return False
    ui_server.state("thinking", f"{name}: push se pehle jaanch…")
    code, branch, _ = _git(folder, "branch", "--show-current")
    branch = branch.strip()
    if code != 0 or not branch:
        speak("Project kisi branch par nahi hai, is liye push nahi kiya.")
        return False
    if _git(folder, "remote", "get-url", "origin")[0] != 0:
        speak("Is project ka GitHub link, yani origin, set nahi hai. Is liye push nahi ho sakta.")
        return False

    # GitHub ki taaza haalat
    _git(folder, "fetch", "origin", "--quiet", timeout=60)
    if _roko():  # Batch C: fetch (60 s tak) ke baad; ab tak kuch nahi badla
        return False
    has_upstream = _git(folder, "rev-parse", "--abbrev-ref", "@{u}")[0] == 0
    behind = ahead = 0
    if has_upstream:
        ahead, behind = _count(folder, "@{u}..HEAD"), _count(folder, "HEAD..@{u}")

    changes = _status(folder)
    if not changes and has_upstream and ahead == 0:
        speak(f"{name} mein push karne ke liye kuch naya nahi. Sab pehle se GitHub par hai.", sensitive=True)  # P-3
        return True
    tracked = set(_git(folder, "ls-files", "-z")[1].split("\0")) - {""}
    to_add = [p for xy, p in changes if "D" not in xy and (folder / p).is_file()]
    if has_upstream:  # pehle se commit, magar push nahi hui
        committed = set(_git(folder, "diff", "--name-only", "-z", "@{u}..HEAD")[1].split("\0")) - {""}
    else:  # pehla push: saari tracked files jayengi
        committed = set(tracked)
    committed = {p for p in committed if (folder / p).is_file()}

    # Hifazati jaanch
    found = {}
    for rel in sorted(set(to_add) | committed):
        if _cancel.cancelled():  # Batch C: bohat si files ki jaanch beech mein ruk sake
            break
        for kind, detail in _scan_file(folder, rel):
            found.setdefault(kind, []).append((rel, detail, rel in committed and rel not in to_add))
    if _roko():  # adhoori jaanch par kabhi aage nahi
        return False

    # 1) Jo khud theek nahi ho sakta: rok do
    stuck = [f"{r}: {d}" for kind in ("private", "junk", "secret", "big") for r, d, old in found.get(kind, []) if old]
    if stuck:
        _show("Push roka: ye masle pehle se COMMIT ho chuke hain (history mein hain):", stuck)
        speak(f"Push rok diya. {len(stuck)} masle pehle se commit ho chuke hain, is liye sirf gitignore se hal nahi "
              "honge, commit ki history saaf karni paregi. Ye main khud nahi karta. Tafseel interface mein hai.")
        return False
    for kind, title in (("conflict", "Adhoori merge"), ("syntax", "Code mein ghalti")):
        rows = [f"{r}: {d}" for r, d, _ in found.get(kind, [])]
        if rows:
            _show(f"{title}:", rows)
            if kind == "conflict":
                speak("Push rok diya: kuch files mein adhoori merge ke nishan hain. Pehle unhein theek karna hoga.")
                return False
            if not confirm(f"{len(rows)} Python files mein ghalti hai, code shayad chalega nahi. Phir bhi push karun?"):
                speak("Theek hai, push nahi kiya. Pehle ghalti theek kar lein, ya coding agent se karwa lein.")
                return False

    # 2) Niji / faltu / bari files: batao, phir poocho theek karun?
    excl = sorted({r for kind in ("private", "junk", "big") for r, _, _ in found.get(kind, [])})
    if excl:
        _show("Ye files push nahi honi chahiyein (niji, faltu ya bohat bari):",
              [f"{r}: {d}" for kind in ("private", "junk", "big") for r, d, _ in found.get(kind, [])])
        if confirm(f"{len(excl)} files niji ya faltu hain. Kya inhein gitignore mein daal kar push se bahar rakhun?"):
            if _roko():  # Batch C: .gitignore / git rm --cached se pehle
                return False
            _ignore(folder, excl, tracked)
            speak("Theek kar diya, ye files ab push nahi hongi. Laptop par wohi rahengi.")
        elif found.get("private"):  # .env, keys, contacts...: in ke saath push kabhi nahi
            speak("Theek hai, push nahi kiya, kyunke niji files GitHub par chali jatin.")
            return False
        elif not confirm("Ye sirf faltu ya bari files hain. Phir bhi in ke saath push karun?"):
            speak("Theek hai, push nahi kiya.")
            return False

    # 3) Secret wali code files
    secrets = [(r, d) for r, d, _ in found.get("secret", []) if r not in excl]
    if secrets:
        _show("In files mein secret (key / password) likha lagta hai:", [f"{r}: {d}" for r, d in secrets])
        if confirm(f"{len(secrets)} files mein key ya password jaisa kuch likha hai. Kya inhein push se bahar rakhun?",
                   sensitive=True):
            if _roko():  # Batch C: .gitignore / git rm --cached se pehle
                return False
            _ignore(folder, [r for r, _ in secrets], tracked)
            speak("Theek hai, wo files push se bahar kar di. Behtar hai key ko environment variable mein rakhein.")
        elif not confirm("Kya aap ko yaqeen hai ke ye asal secret nahi, aur phir bhi push karun?", sensitive=True):
            speak("Theek hai, push nahi kiya. Key code se nikal kar environment variable mein rakhein, phir push karein.")
            return False

    # 4) Aakhri list aur tasdeeq
    changes = _status(folder)
    rows = [f"{'naya' if xy == '??' else 'hataya' if 'D' in xy else 'badla'}: {p}" for xy, p in changes]
    if not rows and has_upstream and ahead == 0:
        speak("Ab push karne ke liye kuch naya nahi bacha.")
        return True
    _show(f"{name} ({branch}) par ye jayega:", rows or [f"{ahead} pehle se bane commit"])
    pull_note = f" GitHub par {behind} naye commit hain, pehle unhein le aaunga." if behind else ""
    what = f"{len(rows)} files ki tabdeeli" if rows else f"{ahead} pehle se bane commit"
    if not confirm(f"{what} {name} ke {branch} branch par push karun?{pull_note}", sensitive=True):  # P-3: naam offline
        speak("Theek hai, push nahi kiya.")
        return False
    if _roko():  # Batch C: aakhri haan ke baad bhi, commit se pehle
        return False

    # 5) Commit, zaroorat ho to pull, phir push
    if rows:
        msg = " ".join(str(message or "").split())[:120] or \
            f"Update {datetime.datetime.now():%Y-%m-%d %H:%M} ({len(rows)} files)"
        _git(folder, "add", "-A")
        code, _, err = _git(folder, "commit", "-q", "-m", msg)
        if code != 0:
            print(f"(git commit nahi hua: {err.strip()[:200]})")
            speak("Commit nahi ho saka. Shayad git mein aap ka naam aur email set nahi. Tafseel console mein hai.")
            return False
        if _roko(_COMMIT_SAFE):  # Batch C: commit ho gaya, pull/push se pehle
            return False
    if behind:
        ui_server.state("thinking", "GitHub ka naya code la raha hoon…")
        code, _, err = _git(folder, "pull", "--rebase", "--quiet", "origin", branch, timeout=120)
        if code != 0:
            _git(folder, "rebase", "--abort")
            print(f"(git pull nahi hua: {err.strip()[:200]})")
            speak("GitHub ke naye code se takraao, yani conflict hai. Main ne kuch nahi bigara, commit laptop par "
                  "mehfooz hai. Ye conflict khud dekhna hoga.")
            return False
        if _roko(_COMMIT_SAFE):  # Batch C: pull (120 s tak) ke baad, push se pehle
            return False
    ui_server.state("thinking", "GitHub par push kar raha hoon…")
    args = ("push", "--quiet") if has_upstream else ("push", "--quiet", "-u", "origin", branch)
    code, _, err = _git(folder, *args, timeout=180)
    if code != 0:
        print(f"(git push nahi hua: {err.strip()[:300]})")
        reason = ("GitHub ka login nahi hua" if re.search(r"auth|credential|403|denied", err, re.I) else
                  "GitHub ne mana kar diya" if "rejected" in err else "internet ya GitHub ka masla")
        speak(f"Push nahi ho saka: {reason}. Commit laptop par mehfooz hai. Tafseel console mein hai.")
        return False
    speak(f"Ho gaya! {name} ka code GitHub par push ho gaya.", sensitive=True)  # P-3: project ka naam offline
    return True
