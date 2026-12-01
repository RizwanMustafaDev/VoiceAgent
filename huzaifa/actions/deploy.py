"""Code LIVE karna (server par deploy): "aban travels live karo", "naya project live karo".

Do raaste:
A) Maujooda live project mein naya code ("… live karo"): project ki LOCAL deploy profile
   (%LOCALAPPDATA%\\Huzaifa\\deploy\\<naam>.json, GitHub par kabhi nahi: us mein server ka address hai) aur project ki
   apni scripts (docs/deploy-guide/scripts) se, guide ke BILKUL wohi qadam. Huzaifa apni taraf se kuch nahi ghadta:
     1 tests + typecheck            2 live release + naye commits + migrations ki jaanch + lint (naye errors nahi)
     3 commit + push (git_push: niji files / secrets ki jaanch)   4 production build
     5 server backup (verify OK lazmi)   6 package (sirf manzoor files) + upload + stage (live abhi purana)
     7 migrations (sirf agar nayi hon)   8 switch (pehle aap se haan)   9 jaanch (URLs, doosri sites, check.sh)
     10 report (Roman Urdu) + local history
   STOP (ruk kar batana, aage nahi): test/typecheck fail, naye lint errors, migration jo data mitaye/badle (DROP,
   DELETE, UPDATE, TRUNCATE, type change, NOT NULL, rename), backup verify na ho, package mein "kabhi live nahi" wali
   file, kisi qadam ka ghair mamooli nateeja. Switch ke baad site kharab = PEHLE rollback, phir report.
B) Naya project pehli dafa live karna: server ki setting (Nginx, domain/SSL, database, user, env) badalti hai, jo guide
   ke mutabiq owner ki ijazat ke baghair nahi hoti. Huzaifa ye khud NAHI karta: VS Code project mein kholta hai aur
   Claude (VS Code) ke liye poori hidayat clipboard par rakhta hai.

Hard rules (guide se): force push kabhi nahi, server ke doosre projects / Nginx / certbot / SSH / env ko kabhi haath
nahi, drizzle-kit push kabhi nahi, database restore kabhi khud nahi, process naam se kabhi band nahi. Server ki koi bhi
maloomat (address, doosre projects) sirf local profile mein, is code mein nahi (ye GitHub par jata hai).
Privacy: server ka output sirf local log (%LOCALAPPDATA%\\Huzaifa\\deploy\\logs) aur interface mein; Gemini ya Huzaifa
ke log mein nahi. Import par koi kaam nahi. Dependency sirf neeche ki taraf: confirm, logsetup, tts, ui_server,
actions.git_push. Ye module jarvis.py ko import nahi karta.
"""

import datetime
import fnmatch
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pyperclip
import requests

from huzaifa import cancel as _cancel  # Batch C: ROKO (sirf standard library module)
from huzaifa import ui_server
from huzaifa.actions.git_push import git_push
from huzaifa.actions.git_push import pick_project as _pick_project  # Batch A: public naam
from huzaifa.common import PRIVATE_FILE_PATTERN as _PRIVATE_FILE  # Batch A: shared pattern (pehle git_push ka private)
from huzaifa.common import norm_name as _norm
from huzaifa.confirm import confirm
from huzaifa.logsetup import print_private
from huzaifa.tts import speak

DEPLOY_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Huzaifa" / "deploy"
LOG_DIR = DEPLOY_DIR / "logs"
_NO_WINDOW = 0x08000000
_SSH = 'ssh -o BatchMode=yes -o ConnectTimeout=20 "$1"'   # sirf key se (password kabhi nahi)
_SCRIPTS = ("stage.sh", "migrate.sh", "switch.sh", "check.sh", "rollback.sh")
# Data mitane / badalne wali migration: STOP (CHECK constraint hatana guide ke mutabiq theek hai)
_DANGER_SQL = re.compile(
    r"\b(?:DROP\s+(?:TABLE|COLUMN|SCHEMA|TYPE|VIEW|INDEX|DATABASE)|DELETE\s+FROM|UPDATE\s+[\w.\"]+\s+SET|TRUNCATE|"
    r"ALTER\s+COLUMN\s+[\w\"]+\s+(?:SET\s+DATA\s+)?TYPE|SET\s+NOT\s+NULL|RENAME\s+(?:COLUMN|TO))\b", re.I)
_lock = threading.Lock()


class Stop(Exception):
    """Qadam ka nateeja theek nahi: aage nahi barhna. args[0] = awaaz ke liye chhoti wajah, detail = interface."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason)
        self.detail = detail


class Cancelled(Stop):
    """Batch C: ROKO se ruka (Stop jaisa hi sambhala jata hai: report + awaaz, aage koi qadam nahi)."""


_ROKO_SAFE = "Theek hai, live karna rok diya. Live site purani hi hai, kuch switch nahi hua."
_ROKO_STAGED = ("Theek hai, live karna rok diya. Nayi release server par tayyar pari hai, lekin website purani hi "
                "chal rahi hai.")


def _checkpoint(reason: str = _ROKO_SAFE):
    """Batch C: ROKO aa chuka ho to Cancelled. SIRF switch se PEHLE ke qadmon ke darmiyan bulaya jata hai: chalti
    command (tests, build, server scripts) kabhi nahi maari jati, aur switch ke baad ki jaanch / rollback ROKO se
    kabhi nahi rukti (site ki hifazat)."""
    if _cancel.cancelled():
        _cancel.mark_stopped()  # audit: "cancelled"; asal Stop (test fail, backup fail...) par ye nahi: "failed"
        raise Cancelled(reason, "ROKO dabaya gaya")


# ----------------------------------------------------------------- profile
def _profiles() -> list:
    out = []
    for path in sorted(DEPLOY_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("name") and data.get("folder") and data.get("ssh_target"):
            out.append(data)
    return out


def _find_profile(project: str):
    want = _norm(re.sub(r"\b(?:ka|ki|ke|ko|mera|meri|project|code|website|site|wala|wali)\b", " ",
                        str(project or "").lower()))
    if not want:
        return None
    for prof in _profiles():
        names = {_norm(prof["name"]), *(_norm(a) for a in prof.get("aliases", []))}
        if want in names or any(n and (n in want or want in n) for n in names if len(n) > 3):
            return prof
    return None


# ----------------------------------------------------------------- commands chalana
def _bash_path():
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramW6432")):
        if base and Path(base, "Git", "bin", "bash.exe").is_file():
            return str(Path(base, "Git", "bin", "bash.exe"))
    git = shutil.which("git")  # ...\Git\cmd\git.exe -> ...\Git\bin\bash.exe (WSL wala bash kabhi nahi)
    if git:
        cand = Path(git).resolve().parent.parent / "bin" / "bash.exe"
        if cand.is_file():
            return str(cand)
    return None


class _Runner:
    """Git Bash mein commands (guide: PowerShell nahi). Har output local log file mein."""

    def __init__(self, prof: dict, log_path: Path):
        self.prof, self.folder, self.log_path = prof, Path(prof["folder"]), log_path
        self.bash = _bash_path()

    def log(self, text: str):
        try:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(text.rstrip() + "\n")
        except OSError:
            pass

    def sh(self, script: str, *args, timeout: float = 600, stdin_file=None):
        """bash -c script huzaifa args... -> (code, output). Args alag jate hain (quote ka masla nahi)."""
        self.log(f"\n$ {script}  {list(args)}")
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        stdin = open(stdin_file, "rb") if stdin_file else subprocess.DEVNULL
        try:
            r = subprocess.run([self.bash, "-c", script, "huzaifa", *args], cwd=str(self.folder), stdin=stdin,
                               capture_output=True, timeout=timeout, creationflags=_NO_WINDOW, env=env)
            out = (r.stdout + r.stderr).decode("utf-8", errors="replace")
            code = r.returncode
        except subprocess.TimeoutExpired:
            out, code = "(waqt khatam)", 124
        finally:
            if stdin_file:
                stdin.close()
        self.log(out)
        self.log(f"(exit {code})")
        return code, out

    def remote(self, remote_cmd: str, timeout: float = 120):
        return self.sh(_SSH + ' "$2"', self.prof["ssh_target"], remote_cmd, timeout=timeout)

    def remote_script(self, name: str, *args, timeout: float = 900):
        path = self.folder / self.prof.get("scripts_dir", "docs/deploy-guide/scripts") / name
        return self.sh(_SSH + ' bash -s -- "${@:2}"', self.prof["ssh_target"], *args, timeout=timeout,
                       stdin_file=str(path))


def _tail(text: str, n: int = 12) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


def _step(n: int, text: str):
    ui_server.state("thinking", f"Live: qadam {n}/9 · {text}")
    print(f"(Deploy qadam {n}: {text})")


# ----------------------------------------------------------------- qadam
def _preflight(run: _Runner):
    prof = run.prof
    code, branch = run.sh("git branch --show-current")
    if code != 0 or branch.strip() != prof["branch"]:
        raise Stop(f"Project {prof['branch']} branch par nahi, is liye live nahi kiya.",
                   f"Abhi branch: {branch.strip() or '?'}; live sirf {prof['branch']} se hota hai.")
    for test in prof.get("tests", []):
        _checkpoint()  # Batch C: har test se pehle
        code, out = run.sh(test["cmd"], timeout=1200)
        must = test.get("must_contain")
        if code != 0 or (must and must not in out):
            raise Stop("Tests ya typecheck fail hue. Pehle inhein theek karna hoga, is liye live nahi kiya.",
                       f"$ {test['cmd']}\n{_tail(out, 20)}")


def _live_state(run: _Runner) -> dict:
    prof = run.prof
    code, out = run.remote(f"readlink {prof['current_link']}")
    m = re.search(r"/(\d{8})_([0-9a-f]{7,40})\s*$", out.strip()) if code == 0 else None
    if not m:
        raise Stop("Server se live release ka pata nahi chala (SSH ya internet ka masla). Kuch nahi badla.",
                   _tail(out))
    live_release, live_sha = f"{m.group(1)}_{m.group(2)}", m.group(2)
    if run.sh(f"git cat-file -e {live_sha}^{{commit}}")[0] != 0:
        raise Stop("Live wala commit laptop ke git mein nahi mila, is liye mukabla nahi ho sakta. Kuch nahi badla.")
    commits = [c for c in run.sh(f"git log --oneline {live_sha}..HEAD")[1].splitlines() if c.strip()]
    dirty = [c for c in run.sh("git status --porcelain")[1].splitlines() if c.strip()]
    mdir = prof.get("migrations_dir", "server/migrations")
    changed = run.sh(f'git diff --name-only {live_sha} -- "{mdir}"')[1].split()
    changed += run.sh(f'git ls-files --others --exclude-standard -- "{mdir}"')[1].split()
    migrations = sorted({f for f in changed if f.endswith(".sql") and (run.folder / f).is_file()})
    lockfile = prof.get("lockfile")
    lock_changed = bool(lockfile) and run.sh(f'git diff --quiet {live_sha} -- "{lockfile}"')[0] != 0
    return {"release": live_release, "sha": live_sha, "commits": commits, "dirty": dirty,
            "migrations": migrations, "lock_changed": lock_changed}


def _check_migrations(run: _Runner, files: list):
    bad = []
    for rel in files:
        try:
            sql = (run.folder / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            bad.append(f"{rel}: parhi nahi ja saki")
            continue
        sql = re.sub(r"--[^\n]*", "", sql)  # comments ke alfaaz se dhoka na ho
        sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
        m = _DANGER_SQL.search(sql)
        if m:
            bad.append(f"{rel}: '{' '.join(m.group(0).split())}'")
    if bad:
        raise Stop("Nayi migration database ka data mita ya badal sakti hai. Guide ke mutabiq ye aap ki ijazat aur "
                   "dhyan se dekhne ka kaam hai, is liye main ne live nahi kiya.", "\n".join(bad))


def _eslint_json(out: str):
    """eslint -f json ka nateeja (list) ya None. Aage peeche ki doosri lines se dhoka na ho."""
    start = out.find('[{"filePath"')
    if start < 0:
        return [] if out.strip().startswith("[]") else None
    try:
        data, _ = json.JSONDecoder().raw_decode(out[start:])
        return data if isinstance(data, list) else None
    except ValueError:
        return None


def _eslint_counts(run: _Runner, files: list) -> dict:
    code, out = run.sh('npx eslint -f json "$@"', *files, timeout=600)
    data = _eslint_json(out)
    if data is None:
        raise Stop("Lint chal nahi saka, is liye live nahi kiya.", _tail(out))
    counts = {}
    for item in data:
        rel = os.path.relpath(item.get("filePath", ""), run.folder).replace("\\", "/")
        counts[rel] = int(item.get("errorCount", 0))
    return counts


def _lint(run: _Runner, live_sha: str):
    exts = tuple(run.prof.get("lint_ext", []))
    if not exts:
        return
    files = run.sh(f"git diff --name-only {live_sha}")[1].split() + \
        run.sh("git ls-files --others --exclude-standard")[1].split()
    files = sorted({f for f in files if f.endswith(exts) and (run.folder / f).is_file()})
    if not files:
        return
    now = _eslint_counts(run, files)
    worse = []
    for rel in files:
        new = now.get(rel, 0)
        if not new:
            continue
        _checkpoint()  # Batch C: har file ki purani lint se pehle
        old = 0
        if run.sh(f'git cat-file -e "{live_sha}:{rel}"')[0] == 0:
            code, out = run.sh('git show "$1:$2" | npx eslint -f json --stdin --stdin-filename "$2"', live_sha, rel,
                               timeout=300)
            data = _eslint_json(out)
            old = int(data[0].get("errorCount", 0)) if data else 0
        if new > old:
            worse.append(f"{rel}: {old} -> {new} errors")
    if worse:
        raise Stop("Nayi tabdeeli ne lint ke naye errors daale hain. Pehle inhein theek karein, is liye live nahi kiya.",
                   "\n".join(worse))


def _build(run: _Runner):
    prof = run.prof
    code, out = run.sh(prof["build"], timeout=1500)
    missing = [f for f in prof.get("build_files", []) if not (run.folder / f).is_file()]
    if code != 0 or missing:
        raise Stop("Production build nahi bana, is liye live nahi kiya.", _tail(out, 20))
    grep = prof.get("build_grep")
    if grep:
        hit = False
        for path in glob.glob(str(run.folder / grep["glob"])):
            try:
                if grep["text"] in Path(path).read_text(encoding="utf-8", errors="ignore"):
                    hit = True
                    break
            except OSError:
                pass
        if not hit:
            raise Stop("Build mein website ka API address nahi mila, build ghalat lagta hai. Live nahi kiya.")


def _backup(run: _Runner) -> str:
    code, out = run.remote(run.prof["backup_remote"], timeout=900)
    oks = re.findall(r"^(\S+): OK\s*$", out, re.M)
    if code != 0 or len(oks) < 2 or re.search(r"FAILED|No such file", out):
        raise Stop("Server ka backup verify nahi hua. Guide ke mutabiq backup ke baghair live nahi hota. Ruk gaya.",
                   _tail(out))
    dump = next((x for x in oks if x.endswith(".dump")), oks[0])
    return dump.rsplit(".", 1)[0]


def _check_package(run: _Runner):
    """Sirf manzoor files jayengi (package_paths). Un mein bhi 'kabhi live nahi' wali file ho to STOP."""
    patterns = run.prof.get("never_deploy", [])
    bad = []
    for entry in run.prof.get("package_paths", []):
        base = run.folder / entry
        if not base.exists():
            raise Stop("Package ki ek zaroori cheez maujood nahi, is liye live nahi kiya.", entry)
        files = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file()]
        for p in files:
            rel = p.relative_to(run.folder).as_posix()
            if _PRIVATE_FILE.search(rel.lower()) or any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(p.name, pat)
                                                         for pat in patterns):
                bad.append(rel)
    if bad:
        raise Stop("Package mein aisi files hain jo kabhi live nahi honi chahiyein (niji ya secret). Live nahi kiya.",
                   "\n".join(bad[:30]))


def _stage(run: _Runner) -> str:
    code, sha = run.sh("git rev-parse --short HEAD")
    release = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d") + "_" + sha.strip()
    pack = ('T="$TEMP/$2.tgz"; rm -f "$T"; tar -czf "$T" "${@:3}" && sha256sum "$T" | cut -d" " -f1 && '
            'scp -q -o BatchMode=yes "$T" "$1:/tmp/$2.tgz"; s=$?; rm -f "$T"; exit $s')
    code, out = run.sh(pack, run.prof["ssh_target"], release, *run.prof["package_paths"], timeout=900)
    digest = re.search(r"\b[0-9a-f]{64}\b", out)
    if code != 0 or not digest:
        raise Stop("Package ya upload nahi hua. Live site purani hi hai.", _tail(out))
    code, out = run.remote_script("stage.sh", release, digest.group(0), timeout=1500)
    if code != 0 or "build files OK" not in out or "live is still:" not in out or "STOP" in out:
        raise Stop("Server par nayi release tayyar nahi hui. Live site purani hi hai.", _tail(out))
    return release


def _migrate(run: _Runner, release: str):
    code, out = run.remote_script("migrate.sh", release, timeout=900)
    applied = re.search(r"applied migrations:\s*(\d+)", out)
    files = re.search(r"migration files:\s*(\d+)", out)
    if code != 0 or not applied or not files or applied.group(1) != files.group(1):
        raise Stop("Migrations theek se nahi chalin (ginti barabar nahi). Live site purani hi hai, switch nahi kiya.",
                   _tail(out))
    return int(applied.group(1))


def _switch(run: _Runner, release: str):
    """(purani release ka naam, theek?, output)."""
    code, out = run.remote_script("switch.sh", release, timeout=300)
    prev = re.search(r"previous release \(rollback target\):\s*(\S+)", out)
    prev_name = prev.group(1).rstrip("/").rsplit("/", 1)[-1] if prev else ""
    online = bool(re.search(rf"{re.escape(run.prof.get('service_name', ''))}.*online", out))
    return prev_name, code == 0 and online and "live is now:" in out, out


def _health(run: _Runner):
    """(public theek?, server ke andar theek?, restarts, rows)."""
    prof, rows, public_ok = run.prof, [], True
    for path in prof.get("health_paths", ["/"]):
        url = prof["site"].rstrip("/") + path
        try:
            r = requests.get(url, timeout=40)
            rows.append(f"{r.status_code} {path}")
            public_ok = public_ok and r.status_code == 200
        except requests.RequestException as e:
            rows.append(f"ERR {path} ({type(e).__name__})")
            public_ok = False
    for url in prof.get("other_sites", []):
        try:
            r = requests.get(url, timeout=40)
            rows.append(f"{r.status_code} {url}")
            public_ok = public_ok and r.status_code == 200
        except requests.RequestException as e:
            rows.append(f"ERR {url} ({type(e).__name__})")
            public_ok = False
    code, out = run.remote_script("check.sh", timeout=120)
    svc = re.search(rf"{re.escape(prof.get('service_name', ''))}\s+(\w+)\s+restarts\s+(\d+)", out)
    local_ok = len(re.findall(r"^local 200 ", out, re.M)) >= int(prof.get("local_checks", 1))
    server_ok = code == 0 and bool(svc) and svc.group(1) == "online" and local_ok
    restarts = int(svc.group(2)) if svc else -1
    rows.append(f"server: {svc.group(1) if svc else '?'}, restarts {restarts}, local checks "
                f"{'OK' if local_ok else 'FAIL'}")
    return public_ok, server_ok, restarts, rows


def _rollback(run: _Runner, prev_name: str) -> bool:
    if not prev_name:
        return False
    code, out = run.remote_script("rollback.sh", prev_name, timeout=300)
    return code == 0 and "live is now:" in out


# ----------------------------------------------------------------- naya project (B)
def _new_project_help(project: str):
    name, folder = _pick_project(project) if project else (None, None)
    folder = folder if isinstance(folder, str) else None
    guide = next((p for p in _profiles() if p.get("guide")), None)
    guide_path = str(Path(guide["folder"], guide["guide"])) if guide else "(deploy guide)"
    note = (guide or {}).get("server_note") or "Server par pehle se chalne wale projects ko kabhi haath mat lagana."
    prompt = (f"Is project ko mere server par PEHLI DAFA live karna hai. {note} {guide_path} mein server ke usool hain; usi andaz "
              "(releases folder + current symlink, apna Linux user, apna PM2, alag Nginx site, backups) mein naye "
              "project ka plan banao. Har server tabdeeli (Nginx, domain/SSL, firewall, database, env file, naya user) "
              "se PEHLE mujh se poocho. Mujhe Roman Urdu mein mukhtasar report do. Aakhir mein is project ki deploy "
              "guide aur scripts (stage/migrate/switch/check/rollback) bhi banao, taake Huzaifa agli dafa khud update "
              "live kar sake.")
    try:
        pyperclip.copy(prompt)
        copied = True
    except Exception:
        copied = False
    ui_server.message("hz", "Naya project live karne ke liye ye hidayat VS Code mein Claude ko dein"
                      + (" (clipboard par copy ho chuki hai, Ctrl+V karein):" if copied else ":") + "\n\n" + prompt)
    opened = False
    code_cmd = shutil.which("code")  # ...\Microsoft VS Code\bin\code.cmd -> ...\Microsoft VS Code\Code.exe
    if folder and code_cmd:
        exe = Path(code_cmd).resolve().parent.parent / "Code.exe"
        try:
            subprocess.Popen([str(exe) if exe.is_file() else code_cmd, folder])
            opened = True
        except OSError:
            pass
    speak("Naya project pehli dafa live karne mein server ki setting badalti hai, jaise Nginx, domain aur database. "
          "Ye main khud nahi karta. " + ("Project VS Code mein khol diya hai. " if opened else "") +
          "Claude ke liye hidayat interface mein hai" + (" aur clipboard par copy hai." if copied else "."))


# ----------------------------------------------------------------- asal kaam
@_cancel.reports("deploy")  # Batch C: True = success; ROKO / aakhri "nahi" = cancelled; baaqi = failed
def deploy(project: str = "", new: bool = False):
    """True sirf tab jab naya code live hua, ya pehle se wahi live tha (audit ke liye; binding return nahi dekhti)."""
    if not str(project or "").strip():
        names = ", ".join(p["name"] for p in _profiles()) or "koi nahi"
        speak(f"Kaunsa project live karna hai? Jin ki deploy guide mere paas hai: {names}.",
              sensitive=True)  # P-3: profiles ke naam sirf offline awaaz mein
        return
    prof = None if new else _find_profile(project)
    if prof is None:
        _new_project_help(project)
        return
    run_folder = Path(prof["folder"])
    scripts = run_folder / prof.get("scripts_dir", "docs/deploy-guide/scripts")
    missing = [s for s in _SCRIPTS if not (scripts / s).is_file()]
    if not run_folder.is_dir() or missing or _bash_path() is None:
        speak("Deploy ki zaroori cheezein nahi milin, jaise project folder, server scripts ya Git Bash. Kuch nahi kiya.")
        return
    crlf = [s for s in _SCRIPTS if b"\r\n" in (scripts / s).read_bytes()]
    if crlf:
        speak("Server ki scripts mein Windows wali line endings hain, server par fail hongi. Pehle unhein LF karein.")
        return
    if not _lock.acquire(blocking=False):
        speak("Ek deploy pehle hi chal raha hai.")
        return
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{datetime.datetime.now():%Y%m%d_%H%M%S}_{_norm(prof['name']).replace(' ', '-')}.log"
    run = _Runner(prof, log_path)
    name = prof["name"].title()
    report = [f"{name} — live karne ki report"]
    switched, prev_name = False, ""
    try:
        speak(f"Theek hai, {name} live karne se pehle tests aur jaanch shuru kar raha hoon. Is mein kuch minute "
              "lagenge. Live karne se pehle aap se poochunga. ROKO dabayen to chalta qadam poora ho kar rukunga.",
              sensitive=True)  # P-3; Completion Pass: ROKO checkpoint par asar karta hai (chalti command nahi rukti)
        _step(1, "tests aur typecheck")
        _preflight(run)
        _checkpoint()  # Batch C
        _step(2, "live release aur naya code")
        live = _live_state(run)
        if not live["commits"] and not live["dirty"]:
            speak(f"{name} par pehle se yahi code live hai ({live['release']}). Live karne ko kuch naya nahi.",
                  sensitive=True)  # P-3: project aur release ka naam offline
            return True
        _check_migrations(run, live["migrations"])
        _lint(run, live["sha"])
        _checkpoint()  # Batch C: pehle haan/nahi se pehle
        summary = [f"Abhi live: {live['release']}", f"Naye commits: {len(live['commits'])}",
                   *[f"  {c}" for c in live["commits"][:15]],
                   f"Bina commit tabdeeliyan: {len(live['dirty'])} files",
                   f"Nayi migrations: {', '.join(live['migrations']) or 'koi nahi'} (sab additive)",
                   f"Dependencies (lockfile) badli: {'haan, server par npm ci hoga' if live['lock_changed'] else 'nahi'}"]
        ui_server.message("hz", "Tests, typecheck aur lint theek hain.\n" + "\n".join(summary))
        report += summary
        if not confirm(f"Tests theek hain. {len(live['commits'])} naye commits aur {len(live['migrations'])} migrations "
                       f"{name} par live karun? Backup ke baad, switch se pehle phir poochunga.",
                       sensitive=True):  # P-3: project ka naam offline
            speak("Theek hai, live nahi kiya. Kuch nahi badla.")
            return
        _checkpoint()  # Batch C: haan ke baad bhi, commit/push se pehle
        _step(3, "commit aur push")
        if live["dirty"] or run.sh(f"git rev-list --count origin/{prof['branch']}..HEAD")[1].strip() not in ("", "0"):
            if not git_push(prof["name"], f"{name}: live update", folder=prof["folder"]):
                raise Stop("Code push nahi hua, is liye live nahi kiya. Live site purani hi hai.")
        heads = run.sh(f"git rev-parse HEAD origin/{prof['branch']}")[1].split()
        if len(heads) != 2 or heads[0] != heads[1]:
            raise Stop("Laptop aur GitHub ka code barabar nahi, is liye live nahi kiya.", " ".join(heads))
        _checkpoint()  # Batch C: build se pehle
        _step(4, "production build")
        _build(run)
        _checkpoint()  # Batch C: server ko chhoone (backup) se pehle
        _step(5, "server backup")
        backup = _backup(run)
        report.append(f"Backup: {backup} (verify OK)")
        _checkpoint()  # Batch C: upload / stage se pehle
        _step(6, "package, upload, stage")
        _check_package(run)
        release = _stage(run)
        report.append(f"Nayi release: {release} (server par tayyar, live abhi purana)")
        applied = None
        _checkpoint(_ROKO_STAGED)  # Batch C: migrations (database) se pehle
        if live["migrations"]:
            _step(7, "migrations")
            applied = _migrate(run, release)
            report.append(f"Migrations: {len(live['migrations'])} nayi chalin (kul {applied})")
        else:
            report.append("Migrations: koi nayi nahi")
        if not confirm(f"Backup {backup} ban gaya aur nayi release tayyar hai. Ab website ko nayi release par switch "
                       "karun?", sensitive=True):  # P-3: backup ka naam offline
            raise Stop("Switch nahi kiya. Nayi release server par tayyar pari hai, website purani hi chal rahi hai.")
        _checkpoint(_ROKO_STAGED)  # Batch C: AAKHRI checkpoint (switch ke baad ROKO jaanch/rollback ko nahi rokta)
        _step(8, "switch")
        ui_server.message("sys", "Switch shuru: is ke baad ki jaanch aur zaroorat pare to rollback ROKO se nahi rukte "
                                 "(website ki hifazat).")
        prev_name, ok, out = _switch(run, release)
        switched = True
        report.append(f"Rollback target: {prev_name or '?'}")
        if not ok:
            raise Stop("Switch ke baad service online nahi hui.", _tail(out))
        _step(9, "jaanch")
        time.sleep(5)
        public_ok, server_ok, restarts, rows = _health(run)
        if server_ok:
            time.sleep(60)  # guide: ek minute baad dobara, restarts barhne na chahiyein
            p2, server_ok, r2, rows2 = _health(run)
            public_ok = public_ok and p2
            rows += [f"(1 minute baad) {r}" for r in rows2[-1:]]
            if r2 > restarts >= 0:
                server_ok = False
                rows.append("restarts barh rahe hain")
        report += ["Jaanch:", *[f"  {r}" for r in rows]]
        if not server_ok:
            raise Stop("Nayi release server par theek nahi chal rahi.", "\n".join(rows))
        if not public_ok:
            report.append("Note: server ke andar sab theek, lekin laptop se kuch pages dheeme/fail — guide ke mutabiq "
                          "ye aksar laptop ke internet ka masla hota hai.")
        _finish(report, log_path, prof)
        speak(f"Mubarak ho! {name} ka naya code live ho gaya. Backup {backup} hai, aur zaroorat pare to purani "
              f"release {prev_name} par wapas ja sakte hain. Poori report interface mein hai.",
              sensitive=True)  # P-3: project, backup aur release ke naam offline
        return True
    except Stop as e:
        if switched:
            ui_server.state("thinking", "Website kharab: purani release wapas la raha hoon…")
            back = _rollback(run, prev_name)
            report.append(f"ROLLBACK: {'kamyab, ' + prev_name + ' wapas live' if back else 'NAKAAM — foran dekhna hoga'}")
            if back:
                _p, s_ok, _r, rows = _health(run)
                report += [f"  (rollback ke baad) {r}" for r in rows[-1:]]
            _finish(report + [f"WAJAH: {e.args[0]}", e.detail], log_path, prof)
            speak(("Nayi release mein masla tha, is liye main ne foran purani release wapas live kar di. "
                   if back else "Nayi release mein masla hai aur rollback bhi nahi hua. Foran dekhna hoga! ")
                  + "Tafseel interface mein hai.")
            return
        _finish(report + [f"RUKA: {e.args[0]}", e.detail], log_path, prof)
        speak(e.args[0], sensitive=True)  # P-3: kuch STOP paighamon mein branch ka naam hota hai (_preflight)
    except Exception as e:  # anjaana masla: aage kuch nahi
        _finish(report + [f"ANJAANA MASLA: {type(e).__name__}: {e}"], log_path, prof)
        speak("Deploy ke dauran anjaana masla aa gaya, main ruk gaya. " +
              ("Website par switch ho chuka tha, report dekhein." if switched else "Live site purani hi hai."))
    finally:
        _lock.release()


def _finish(report: list, log_path: Path, prof: dict):
    text = "\n".join(r for r in report if r)
    ui_server.message("hz", text + f"\n\nPoora log: {log_path}")
    print_private(f"({text})", f"(Deploy report: {len(report)} lines)")
    try:
        with open(DEPLOY_DIR / "history.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M} | {prof['name']} | " +
                     " | ".join(r.strip() for r in report[1:] if r and not r.startswith("  ")) + "\n")
    except OSError:
        pass
