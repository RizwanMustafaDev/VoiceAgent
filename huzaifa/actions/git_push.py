"""Code push (GitHub): "mera Huzaifa ka code push kar do", "online academy ka code push karo".

Huzaifa wohi qadam uthata hai jo ek samajhdar developer push se pehle uthata hai:
1. Project sirf config "git_projects" ki list se (naam -> folder). Folder mein apna .git, branch aur "origin" lazmi.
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
Import par koi kaam nahi. Dependency sirf neeche ki taraf: config, confirm, logsetup, tts, ui_server.
Ye module jarvis.py ko import nahi karta.
"""

import ast
import datetime
import difflib
import os
import re
import shutil
import subprocess
from pathlib import Path

from huzaifa import ui_server
from huzaifa.config import BASE, CONFIG
from huzaifa.confirm import confirm
from huzaifa.logsetup import print_private
from huzaifa.tts import speak

_NO_WINDOW = 0x08000000
BIG_WARN = 50 * 1024 * 1024
SCAN_MAX_BYTES = 1_000_000
MAX_LIST = 25

# Niji ya faltu (kabhi push nahi): naam ya folder se
_PRIVATE_FILE = re.compile(
    r"(?:^|/)(?:\.env(?:\..+)?|[^/]*\.env|[^/]*\.(?:pem|key|pfx|p12|keystore|jks|ppk)|id_(?:rsa|ed25519|ecdsa|dsa)"
    r"|credentials?[^/]*\.json|client_secret[^/]*\.json|service[-_]account[^/]*\.json|secrets?(?:\.[^/]+)?"
    r"|[^/]*\.(?:sqlite3?|db|log)|contacts\.json|reminders\.json|memory\.json|\.git-credentials|\.netrc"
    r"|oauth-keys\.env)$", re.I)
_JUNK_DIRS = ("logs/", "wakeword_data/", "node_modules/", "__pycache__/", ".venv/", "venv/", ".aider", "dist/",
              "build/", ".idea/", ".vscode/")
_SECRETS = (
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
    ("OpenAI key", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{24,}")),
    ("Anthropic key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}")),
    ("Slack token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("AWS key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Password / token", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api_?key|access_?token|auth_?token)\b"
                                    r"\s*[:=]\s*['\"][^'\"\s]{6,}['\"]")),
)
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


def _projects() -> dict:
    raw = CONFIG.get("git_projects")
    projects = {str(k).lower().strip(): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    projects.setdefault("huzaifa", str(BASE))
    return projects


def _pick_project(name: str):
    """(naam, folder) ya (None, None). Naam thora mukhtalif ho to bhi (difflib) mil jaye."""
    projects = _projects()
    want = re.sub(r"\b(?:ka|ki|ke|mera|meri|project|code|wala|wali)\b", " ", str(name or "").lower())
    want = " ".join(want.split())
    if not want:
        return (next(iter(projects.items())) if len(projects) == 1 else (None, None))
    for key, folder in projects.items():
        if key == want or key in want or want in key:
            return key, folder
    close = difflib.get_close_matches(want, list(projects), n=1, cutoff=0.6)
    return (close[0], projects[close[0]]) if close else (None, None)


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
def git_push(project: str = "", message: str = ""):
    if shutil.which("git") is None:
        speak("Is laptop par git install nahi hai, is liye push nahi ho sakta.")
        return
    name, folder = _pick_project(project)
    if not name:
        speak("Kaunsa project push karna hai? Ye naam meri list mein hain: " + ", ".join(_projects()) + ".")
        return
    folder = Path(folder)
    if not (folder / ".git").exists():
        speak(f"{name} ka folder git repo nahi hai. Pehli dafa repo aur GitHub ka link set karna hoga.")
        return
    ui_server.state("thinking", f"{name}: push se pehle jaanch…")
    code, branch, _ = _git(folder, "branch", "--show-current")
    branch = branch.strip()
    if code != 0 or not branch:
        speak("Project kisi branch par nahi hai, is liye push nahi kiya.")
        return
    if _git(folder, "remote", "get-url", "origin")[0] != 0:
        speak("Is project ka GitHub link, yani origin, set nahi hai. Is liye push nahi ho sakta.")
        return

    # GitHub ki taaza haalat
    _git(folder, "fetch", "origin", "--quiet", timeout=60)
    has_upstream = _git(folder, "rev-parse", "--abbrev-ref", "@{u}")[0] == 0
    behind = ahead = 0
    if has_upstream:
        ahead, behind = _count(folder, "@{u}..HEAD"), _count(folder, "HEAD..@{u}")

    changes = _status(folder)
    if not changes and has_upstream and ahead == 0:
        speak(f"{name} mein push karne ke liye kuch naya nahi. Sab pehle se GitHub par hai.")
        return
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
        for kind, detail in _scan_file(folder, rel):
            found.setdefault(kind, []).append((rel, detail, rel in committed and rel not in to_add))

    # 1) Jo khud theek nahi ho sakta: rok do
    stuck = [f"{r}: {d}" for kind in ("private", "junk", "secret", "big") for r, d, old in found.get(kind, []) if old]
    if stuck:
        _show("Push roka: ye masle pehle se COMMIT ho chuke hain (history mein hain):", stuck)
        speak(f"Push rok diya. {len(stuck)} masle pehle se commit ho chuke hain, is liye sirf gitignore se hal nahi "
              "honge, commit ki history saaf karni paregi. Ye main khud nahi karta. Tafseel interface mein hai.")
        return
    for kind, title in (("conflict", "Adhoori merge"), ("syntax", "Code mein ghalti")):
        rows = [f"{r}: {d}" for r, d, _ in found.get(kind, [])]
        if rows:
            _show(f"{title}:", rows)
            if kind == "conflict":
                speak("Push rok diya: kuch files mein adhoori merge ke nishan hain. Pehle unhein theek karna hoga.")
                return
            if not confirm(f"{len(rows)} Python files mein ghalti hai, code shayad chalega nahi. Phir bhi push karun?"):
                speak("Theek hai, push nahi kiya. Pehle ghalti theek kar lein, ya coding agent se karwa lein.")
                return

    # 2) Niji / faltu / bari files: batao, phir poocho theek karun?
    excl = sorted({r for kind in ("private", "junk", "big") for r, _, _ in found.get(kind, [])})
    if excl:
        _show("Ye files push nahi honi chahiyein (niji, faltu ya bohat bari):",
              [f"{r}: {d}" for kind in ("private", "junk", "big") for r, d, _ in found.get(kind, [])])
        if confirm(f"{len(excl)} files niji ya faltu hain. Kya inhein gitignore mein daal kar push se bahar rakhun?"):
            _ignore(folder, excl, tracked)
            speak("Theek kar diya, ye files ab push nahi hongi. Laptop par wohi rahengi.")
        elif found.get("private"):  # .env, keys, contacts...: in ke saath push kabhi nahi
            speak("Theek hai, push nahi kiya, kyunke niji files GitHub par chali jatin.")
            return
        elif not confirm("Ye sirf faltu ya bari files hain. Phir bhi in ke saath push karun?"):
            speak("Theek hai, push nahi kiya.")
            return

    # 3) Secret wali code files
    secrets = [(r, d) for r, d, _ in found.get("secret", []) if r not in excl]
    if secrets:
        _show("In files mein secret (key / password) likha lagta hai:", [f"{r}: {d}" for r, d in secrets])
        if confirm(f"{len(secrets)} files mein key ya password jaisa kuch likha hai. Kya inhein push se bahar rakhun?",
                   sensitive=True):
            _ignore(folder, [r for r, _ in secrets], tracked)
            speak("Theek hai, wo files push se bahar kar di. Behtar hai key ko environment variable mein rakhein.")
        elif not confirm("Kya aap ko yaqeen hai ke ye asal secret nahi, aur phir bhi push karun?", sensitive=True):
            speak("Theek hai, push nahi kiya. Key code se nikal kar environment variable mein rakhein, phir push karein.")
            return

    # 4) Aakhri list aur tasdeeq
    changes = _status(folder)
    rows = [f"{'naya' if xy == '??' else 'hataya' if 'D' in xy else 'badla'}: {p}" for xy, p in changes]
    if not rows and has_upstream and ahead == 0:
        speak("Ab push karne ke liye kuch naya nahi bacha.")
        return
    _show(f"{name} ({branch}) par ye jayega:", rows or [f"{ahead} pehle se bane commit"])
    pull_note = f" GitHub par {behind} naye commit hain, pehle unhein le aaunga." if behind else ""
    what = f"{len(rows)} files ki tabdeeli" if rows else f"{ahead} pehle se bane commit"
    if not confirm(f"{what} {name} ke {branch} branch par push karun?{pull_note}"):
        speak("Theek hai, push nahi kiya.")
        return

    # 5) Commit, zaroorat ho to pull, phir push
    if rows:
        msg = " ".join(str(message or "").split())[:120] or \
            f"Update {datetime.datetime.now():%Y-%m-%d %H:%M} ({len(rows)} files)"
        _git(folder, "add", "-A")
        code, _, err = _git(folder, "commit", "-q", "-m", msg)
        if code != 0:
            print(f"(git commit nahi hua: {err.strip()[:200]})")
            speak("Commit nahi ho saka. Shayad git mein aap ka naam aur email set nahi. Tafseel console mein hai.")
            return
    if behind:
        ui_server.state("thinking", "GitHub ka naya code la raha hoon…")
        code, _, err = _git(folder, "pull", "--rebase", "--quiet", "origin", branch, timeout=120)
        if code != 0:
            _git(folder, "rebase", "--abort")
            print(f"(git pull nahi hua: {err.strip()[:200]})")
            speak("GitHub ke naye code se takraao, yani conflict hai. Main ne kuch nahi bigara, commit laptop par "
                  "mehfooz hai. Ye conflict khud dekhna hoga.")
            return
    ui_server.state("thinking", "GitHub par push kar raha hoon…")
    args = ("push", "--quiet") if has_upstream else ("push", "--quiet", "-u", "origin", branch)
    code, _, err = _git(folder, *args, timeout=180)
    if code != 0:
        print(f"(git push nahi hua: {err.strip()[:300]})")
        reason = ("GitHub ka login nahi hua" if re.search(r"auth|credential|403|denied", err, re.I) else
                  "GitHub ne mana kar diya" if "rejected" in err else "internet ya GitHub ka masla")
        speak(f"Push nahi ho saka: {reason}. Commit laptop par mehfooz hai. Tafseel console mein hai.")
        return
    speak(f"Ho gaya! {name} ka code GitHub par push ho gaya.")
