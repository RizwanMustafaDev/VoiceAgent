"""Coding agent ka kaam: config.json ke coding_project_folder ki sakht jaanch, aur haan/nahi ke baad config wali
coding_agent_command (jaise aider) ko usi folder mein nayi window mein chalana.

Import par koi kaam nahi: sirf constants aur functions banti hain. Koi program, folder ya network import par nahi
chhua jata.

Folder ki jaanch (_coding_folder) sirf filesystem dekhti hai, koi Git command nahi chalti:
- absolute path, UNC/network (\\\\...) mana, phir resolve(strict=True) (symlink, junction aur subst ki asal jagah);
- asal jagah par deny-list: drive root, Windows, Program Files, ProgramData, AppData, C:\\Users, home, home ke
  Desktop/Documents/Downloads/Pictures/OneDrive khud, aur Huzaifa ka BASE (us ke parents aur andar ke folder);
- kisi parent mein .git ho to mana (bara repo), aur folder mein apna .git (folder ya file) lazmi.
Aider chalane se pehle (haan/nahi se pehle aur baad) .gitignore / .git/info/exclude mein saaf .aider* rule
lazmi (sirf parhna). Project ya home mein .env / .aider.conf.yml / .aider.model.*.{yml,json} (home mein
.aider/oauth-keys.env bhi), ya environment mein AIDER_* / OLLAMA_API_BASE / OPENAI_API_BASE / OLLAMA_HOST /
HTTP(S)_PROXY / ALL_PROXY / SSL_* / REQUESTS_CA_BUNDLE / CURL_CA_BUNDLE / LITELLM_* ho, ComSpec asal cmd.exe na
ho, registry mein CMD AutoRun ho, ya Windows system proxy set ho to bhi aider nahi chalta (sirf maujoodgi aur naam;
koi content ya value nahi; registry na parh sake to mana). Ye aider ke liye sandbox NAHI hai: aider Huzaifa ke user ki ijazaton se chalta hai. Ye jaanch sirf ghalat ya bohat
bare folder mein kaam shuru hone se rokti hai.

Shared state: koi nahi. CONFIG sirf parha jata hai; confirm() huzaifa.confirm wala (wahi sakht haan/nahi aur
_CONFIRMING), speak() huzaifa.tts wala, print_private()/redact() huzaifa.logsetup wale.

Online privacy (C-1, 2026-11-30): haan/nahi ke sawal mein saaf bataya jata hai ke kaam Aider ke zariye hoga, aur kaam
aur Aider ke chune hue project files/code ka hissa online AI (config mein Gemini ho to Google Gemini) ko ja sakta hai.
Kaam niji lage (markazi brain._is_private), ya ye jaanch na ho sake, to usi EK sawal mein izafi warning.

Dependency sirf neeche ki taraf: config, confirm, logsetup, tts, brain (_is_private). Ye module jarvis.py ko import
nahi karta.
"""

import os
import re
import shutil
import subprocess
import winreg
from pathlib import Path

from huzaifa import cancel as _cancel  # Batch C Completion Pass: audit ka nateeja (sirf standard library module)
from huzaifa.config import BASE, CONFIG
from huzaifa.confirm import confirm
from huzaifa.contacts import CONTACTS_UNAVAILABLE, ONLINE_AI_BLOCKED_MESSAGE  # M1 final policy
from huzaifa.logsetup import print_private, redact
from huzaifa.tts import speak

# Markazi privacy faisla (brain._is_private). brain kisi action ko import nahi karta, is liye circular import nahi.
# Na mil sake to chupchap nahi: haan/nahi ke sawal mein bataya jata hai ke privacy ki jaanch nahi ho saki.
try:
    from huzaifa.brain import is_private as _is_private  # Batch A: public naam
except Exception:  # noqa: BLE001
    _is_private = None

TASK_MAX_CHARS = 500       # is se lamba kaam nahi bheja jata (haan/nahi mein poora suna bhi jata hai)
COMMAND_MAX_CHARS = 8000   # Windows CMD ki had 8191 harf; "cmd.exe /c" waghaira ke liye thori gunjaish
TASK_PLACEHOLDER = "{task}"


# ----------------------------------------------------------------- folder ki jaanch
def _norm(path) -> str:
    """Muqable ke liye path: normpath + normcase (Windows par chhote harf aur "\\")."""
    return os.path.normcase(os.path.normpath(str(path)))


def _variants(path) -> set:
    """Path ki muqable wali shakal, aur resolve ho sake to us ki asal jagah ki bhi (junction, OneDrive waghaira).
    Khaali/None par khaali set."""
    if not path:
        return set()
    p = Path(path)
    out = {_norm(p)}
    try:
        out.add(_norm(p.resolve()))
    except (OSError, RuntimeError):
        pass
    return out


def _inside(path: str, parent: str) -> bool:
    """path wohi hai ya parent ke andar hai? (dono _norm wali shakal mein)"""
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def _is_blocked_folder(resolved: Path) -> bool:
    """Asal (resolve shuda) folder mana jagah hai? Drive root, system folders, home ya Huzaifa ka apna folder."""
    if resolved.parent == resolved:  # drive root (C:\, D:\ ...)
        return True
    here = _norm(resolved)
    env = os.environ.get
    home = Path.home()
    system_drive = env("SystemDrive", "C:") + "\\"
    # Ye folder aur in ke andar ki har cheez mana
    inside_blocked = set()
    for p in (env("SystemRoot"), env("windir"), Path(system_drive, "Windows"),
              env("ProgramFiles"), env("ProgramFiles(x86)"), env("ProgramW6432"), env("ProgramData"),
              env("APPDATA"), env("LOCALAPPDATA"), home / "AppData", BASE):
        inside_blocked |= _variants(p)
    # Sirf yahi folder khud mana (in ke andar ka project folder chal sakta hai)
    onedrives = [env("OneDrive"), env("OneDriveConsumer"), env("OneDriveCommercial"), home / "OneDrive"]
    exact = [home, home.parent, Path(system_drive, "Users"),
             home / "Desktop", home / "Documents", home / "Downloads", home / "Pictures", *onedrives]
    # OneDrive backup on ho to asal Desktop/Documents/Pictures OneDrive ke andar hote hain
    exact += [Path(o, sub) for o in onedrives if o for sub in ("Desktop", "Documents", "Pictures")]
    exact_blocked = set()
    for p in exact:
        exact_blocked |= _variants(p)
    if here in exact_blocked:
        return True
    if any(_inside(here, b) for b in inside_blocked):
        return True
    # Is folder ke andar home ya Huzaifa ka folder ho (yani un ka koi parent, jaise C:\Users): bohat bara
    contains = _variants(home) | _variants(BASE)
    return any(_inside(c, here) for c in contains)


def _has_git(folder: Path) -> bool:
    """folder mein .git hai? (folder ho ya file: worktree/submodule mein .git file hoti hai). Sirf filesystem."""
    marker = folder / ".git"
    return marker.is_dir() or marker.is_file()


def _coding_folder():
    """config.json ka coding_project_folder: (asal resolve shuda Path, None) agar har jaanch paas ho; warna
    (None, wajah ka chhota code). Wajah mein path NAHI hota (log ki privacy, L1). Koi fallback nahi
    (Home/Desktop/Documents kabhi nahi), aur ~ ya adhoora path ka koi andaza nahi lagaya jata."""
    raw = CONFIG.get("coding_project_folder", "")
    if not isinstance(raw, str) or not raw.strip():
        return None, "khaali"
    folder = Path(raw.strip())
    if not folder.is_absolute():
        return None, "poora path nahi"
    if str(folder).startswith("\\\\"):  # UNC/network (ya \\?\ wala): resolve se pehle hi, taake network na chhuye
        return None, "network"
    try:
        resolved = folder.resolve(strict=True)  # symlink, junction aur subst drive ki asal jagah
    except FileNotFoundError:
        return None, "maujood nahi"
    except (OSError, RuntimeError):
        return None, "pahunch nahi"
    if str(resolved).startswith("\\\\"):  # asal jagah network par nikli (jaise mapped drive)
        return None, "network"
    try:
        if not resolved.is_dir():
            return None, "folder nahi"
        if _is_blocked_folder(resolved):
            return None, "mana jagah"
        if any(_has_git(parent) for parent in resolved.parents):
            return None, "bara repo"
        if not _has_git(resolved):
            return None, "git nahi"
    except OSError:  # koi jaanch hi na ho saki: kaam nahi (fail-closed)
        return None, "pahunch nahi"
    return resolved, None


_FOLDER_PROBLEM_SPEECH = {
    "khaali": ("Coding agent ke liye pehle config.json mein coding project folder likhein. "
               "Us ke baghair main coding agent nahi chalaunga."),
    "poora path nahi": ("config.json mein coding project folder ka poora pata likhein, drive ke naam se shuru kar "
                        "ke. Is liye coding agent nahi chalaya."),
    "pahunch nahi": ("config.json mein likha coding project folder khul nahi saka, "
                     "is liye coding agent nahi chalaya."),
    "network": ("Network wala folder coding agent ke liye mana hai. Laptop par kisi project folder ka pata likhein. "
                "Is liye coding agent nahi chalaya."),
    "mana jagah": ("Ye folder bohat bara ya hifazati hai, jaise poori drive, Windows, home, Desktop ya Huzaifa ka "
                   "apna folder. Coding agent sirf kisi alag project folder mein chalega, is liye nahi chalaya."),
    "bara repo": ("Ye project folder kisi bare git repo ke andar hai. Coding agent sirf us folder mein chalega jo "
                  "khud git repo ka root ho, is liye nahi chalaya."),
    "git nahi": ("Is project folder mein git repo nahi hai. Pehle us folder mein git shuru karein, phir coding agent "
                 "chalega. Is liye abhi nahi chalaya."),
}
_FOLDER_NOT_FOUND_SPEECH = ("config.json mein likha coding project folder nahi mila. Sahi folder likhein, "
                            "is liye coding agent nahi chalaya.")


def _coding_folder_problem(reason: str):
    """Folder ki jaanch fail: console par poora path (aap samne dekh saken), log mein sirf chhupaya hua (L1).
    Awaaz mein kabhi path nahi, sirf tay shuda paigham."""
    raw = CONFIG.get("coding_project_folder", "")
    shown = raw if isinstance(raw, str) else repr(raw)
    print_private(f"(Coding agent: project folder theek nahi ({reason}: {shown}), coding agent nahi chalaya)",
                  f"(Coding agent: project folder theek nahi ({reason}: {redact(shown)}), coding agent nahi chalaya)")
    speak(_FOLDER_PROBLEM_SPEECH.get(reason, _FOLDER_NOT_FOUND_SPEECH))


# ----------------------------------------------------------------- aider ki history files (.aider*) ka ignore
# Aider project ke root par .aider.chat.history.md, .aider.input.history aur .aider.tags.cache.* bana sakta hai
# (aap ke kaam, code aur paths). Aider chalane se pehle pakka karo ke .aider* git ke liye ignored hai. Sirf
# .gitignore aur .git/info/exclude PARHE jate hain: koi file likhi nahi jati, koi Git command nahi chalti.
# .gitignore ke saare usool parse karne ka dawa nahi: sirf saaf rule maana jata hai, shak ho to mana.
IGNORE_FILE_MAX_BYTES = 1_000_000
_AIDER_IGNORE_RULES = {".aider*", "/.aider*", "**/.aider*"}  # root ki .aider* files ko pakka pakadne wale


def _read_ignore_lines(path: Path):
    """Ignore file ki lines: (lines, None). File na ho to ([], None) (us se koi rule nahi milta). Folder ho,
    bohat bari ho, parhi na ja sake ya UTF-8 na ho to (None, wajah): fail-closed."""
    try:
        if not path.exists():
            return [], None
        if not path.is_file():
            return None, "file nahi"
        if path.stat().st_size > IGNORE_FILE_MAX_BYTES:
            return None, "bohat bari"
        text = path.read_bytes().decode("utf-8-sig")  # git bhi shuru ka UTF-8 BOM chhor deta hai
    except (OSError, UnicodeDecodeError):
        return None, "parh nahi saka"
    return [line[:-1] if line.endswith("\r") else line for line in text.split("\n")], None


def _scan_ignore_lines(lines) -> tuple:
    """(saaf .aider* rule mila?, shak wala negation mila?). Negation (!) jis mein glob (* ? [), "\\", "aider" ya
    "." se shuru hone wala naam ho, .aider* files ko wapas shamil kar sakta hai: us ka hisaab nahi lagate, shak."""
    rule = uncertain = False
    for line in lines:
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            pattern = line[1:].rstrip(" ")
            if (any(ch in pattern for ch in "*?[\\") or "aider" in pattern.lower()
                    or pattern.lstrip("/").startswith(".")):
                uncertain = True
            continue
        if line.endswith("\\ "):  # "\ " wala aakhri space pattern ka hissa hai: hamara saaf rule nahi
            continue
        if line.rstrip(" ") in _AIDER_IGNORE_RULES:  # git aakhir ke (bina "\" wale) spaces chhor deta hai
            rule = True
    return rule, uncertain


def _aider_files_ignored(folder: Path):
    """(True, None) agar project ki .gitignore ya .git/info/exclude mein saaf .aider* rule ho aur kahin shak
    wala negation na ho; warna (False, wajah). Kisi maujood file ki parhai fail ho to bhi False. .git file ho
    (worktree/submodule) to asal exclude doosri jagah hai: tab sirf .gitignore ka rule kaam aata hai.
    Pehle se tracked .aider* files ka pata NAHI chalta (us ke liye Git chahiye)."""
    gi_lines, error = _read_ignore_lines(folder / ".gitignore")
    if error:
        return False, f".gitignore {error}"
    ex_lines = []
    try:
        git_is_dir = (folder / ".git").is_dir()
    except OSError:
        return False, ".git parh nahi saka"
    if git_is_dir:
        ex_lines, error = _read_ignore_lines(folder / ".git" / "info" / "exclude")
        if error:
            return False, f".git/info/exclude {error}"
    gi_rule, gi_uncertain = _scan_ignore_lines(gi_lines)
    ex_rule, ex_uncertain = _scan_ignore_lines(ex_lines)
    if gi_uncertain or ex_uncertain:
        return False, "negation"
    if gi_rule or ex_rule:
        return True, None
    return False, "rule nahi"


def _ignore_problem(reason: str):
    """.aider* ignore pakka nahi: console par wajah (koi path nahi), awaaz mein seedha hal."""
    print(f"(Coding agent: aider ki .aider* files git ke liye ignored pakki nahi ({reason}). Project ki .gitignore "
          f"mein '.aider*' ki line likhein. Coding agent nahi chalaya.)")
    if reason == "negation":
        speak("Project ki gitignore mein ulta, yani exclamation wala, rule hai jo aider ki files ko shayad wapas git "
              "mein shamil kar de. Is liye coding agent nahi chalaya.")
    elif reason == "rule nahi":
        speak("Project ki gitignore file mein dot aider star, yani .aider*, likhein, taake aider ki history files git "
              "mein na jayen. Phir coding agent chalega. Is liye abhi nahi chalaya.")
    else:
        speak("Project ki gitignore ya git ki exclude file parhi nahi ja saki, is liye coding agent nahi chalaya.")


# ----------------------------------------------------------------- aider ki settings badalne wali files aur env
# Aider 0.86.2 (source se tasdeeq): .aider.conf.yml, .env, .aider.model.settings.yml aur .aider.model.metadata.json
# cwd, git root aur home se load karta hai (.env override=True ke saath, aur ~/.aider/oauth-keys.env bhi). In se
# yes-always, load (shuru hote hi /run commands bina pooche), model ka endpoint (OLLAMA_API_BASE, extra_params
# api_base) waghaira badal sakte hain, aur template ke flags inhein nahi rokte. Is liye ye hon to aider nahi chalta.
# Files sirf maujoodgi se dekhi jati hain (lstat): kabhi kholi, parhi ya badli nahi jatin. Environment mein sirf
# variables ke NAAM dekhe jate hain, value kabhi nahi.
AIDER_RISKY_FILES = (".env", ".aider.conf.yml", ".aider.model.settings.yml", ".aider.model.metadata.json")
AIDER_RISKY_HOME_EXTRA = (os.path.join(".aider", "oauth-keys.env"),)
AIDER_RISKY_ENV_NAMES = {"OLLAMA_API_BASE", "OPENAI_API_BASE", "OLLAMA_HOST", "HTTP_PROXY", "HTTPS_PROXY",
                         # httpx/requests/litellm: proxy, certificate aur SSL jaanch (Qadam 14.1 ka audit)
                         "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
                         "SSL_VERIFY", "SSL_CERTIFICATE"}
AIDER_ENV_PREFIX = "AIDER_"
RISKY_ENV_PREFIXES = (AIDER_ENV_PREFIX, "LITELLM_")  # litellm ke saare LITELLM_* (raasta, log waghaira)

# Windows registry (sirf parhna). KEY_WOW64_64KEY: 32-bit Python par bhi asal (64-bit) HKLM\Software dekha jaye.
_REG_READ = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
_AUTORUN_KEYS = (  # cmd.exe har dafa shuru hote hi inka AutoRun chalata hai (cmd /? ke mutabiq), /D ke baghair
    ("HKCU", winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Command Processor"),
    ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Command Processor"),
    ("HKLM WOW6432Node", winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Command Processor"),
)
_INTERNET_SETTINGS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"  # urllib.getproxies()
_WINDOWS_NT_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"  # asal SystemRoot (environment se nahi)
_MISSING = object()


def _present(folder: Path, names) -> list:
    """folder mein in naamon mein se jo maujood hain. File, folder ya toota link: sab shak (maujood). Dekhna hi na
    ho sake (permission waghaira) to bhi maujood samjho (fail-closed). Kuch khola ya parha nahi jata."""
    found = []
    for name in names:
        try:
            os.lstat(folder / name)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            pass
        found.append(name)
    return found


def _risky_env_names() -> list:
    """Huzaifa ke environment mein khatre wale variables ke sirf NAAM (Windows par naam bare harf mein)."""
    found = []
    for name in os.environ:  # sirf keys par chakkar: koi value parhi nahi jati
        upper = name.upper()
        if upper.startswith(RISKY_ENV_PREFIXES) or upper in AIDER_RISKY_ENV_NAMES:
            found.append(upper)
    return sorted(found)


def _reg_value(hive, path: str, name: str):
    """Registry value sirf parhna. Key ya value na ho to _MISSING. Koi aur ghalti (permission waghaira): OSError
    upar jati hai, taake bulane wala fail-closed kare."""
    try:
        with winreg.OpenKey(hive, path, 0, _REG_READ) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return value
    except FileNotFoundError:
        return _MISSING


def _comspec_problem():
    """None agar ComSpec (shell=True isi ko chalata hai) asal Windows cmd.exe hai: registry ke SystemRoot +
    System32\\cmd.exe, normcase/normpath ke saath; 8.3 chhota naam ya link ho to asal jagah ka muqabla. Warna chhoti
    wajah. ComSpec ki value kabhi lautai, print ya log nahi hoti."""
    comspec = os.environ.get("ComSpec")
    if not comspec:
        return "maujood nahi"
    try:
        root = _reg_value(winreg.HKEY_LOCAL_MACHINE, _WINDOWS_NT_KEY, "SystemRoot")
    except OSError:
        return "verify nahi ho saki"
    if not isinstance(root, str) or not root.strip():
        return "verify nahi ho saki"
    expected = Path(root.strip(), "System32", "cmd.exe")
    if _norm(comspec) == _norm(expected):
        return None
    try:
        if _norm(Path(comspec).resolve(strict=True)) == _norm(expected.resolve(strict=True)):
            return None
    except (OSError, RuntimeError, ValueError):
        return "verify nahi ho saki"
    return "asal cmd.exe nahi"


def _autorun_found() -> list:
    """CMD AutoRun jin jagahon par maujood hai un ke naam (command kabhi nahi parhi/dikhayi jati, sirf maujoodgi).
    Registry parhne mein ghalti: OSError (bulane wala fail-closed)."""
    found = []
    for label, hive, path in _AUTORUN_KEYS:
        if _reg_value(hive, path, "AutoRun") is not _MISSING:
            found.append(f"{label} Command Processor\\AutoRun")
    return found


def _system_proxy_found() -> list:
    """Windows system proxy (Internet Settings) mein jo set hai un ke naam (value kabhi nahi). ProxyEnable 0 ke
    ilawa kuch bhi, aur ProxyServer/AutoConfigURL (PAC) khaali ke ilawa kuch bhi = set. Ghalti: OSError."""
    found = []
    enable = _reg_value(winreg.HKEY_CURRENT_USER, _INTERNET_SETTINGS_KEY, "ProxyEnable")
    if enable is not _MISSING and not (isinstance(enable, int) and enable == 0):
        found.append("ProxyEnable")
    for name in ("ProxyServer", "AutoConfigURL"):
        value = _reg_value(winreg.HKEY_CURRENT_USER, _INTERNET_SETTINGS_KEY, name)
        if value is not _MISSING and not (isinstance(value, str) and not value.strip()):
            found.append(name)
    return found


def _aider_settings_risk(folder: Path):
    """(None, None) agar aider ki settings ya command badalne wali koi cheez nahi; warna (jagah, naamon ki list).
    Jagah: "project" (folder = git root = aider ka cwd), "home", "environment", "comspec", "autorun" ya "proxy".
    Registry na parh sake to bhi mana (fail-closed)."""
    found = _present(folder, AIDER_RISKY_FILES)
    if found:
        return "project", found
    try:
        home = Path.home()  # aider bhi yahi home istemal karta hai
    except (RuntimeError, OSError, KeyError):
        return "home", ["(home folder maloom nahi ho saka)"]
    found = _present(home, AIDER_RISKY_FILES + AIDER_RISKY_HOME_EXTRA)
    if found:
        return "home", found
    names = _risky_env_names()
    if names:
        return "environment", names
    problem = _comspec_problem()
    if problem:
        return "comspec", [f"ComSpec ({problem})"]
    try:
        found = _autorun_found()
    except OSError:
        return "autorun", ["(registry parh nahi saka)"]
    if found:
        return "autorun", found
    try:
        found = _system_proxy_found()
    except OSError:
        return "proxy", ["(registry parh nahi saka)"]
    if found:
        return "proxy", found
    return None, None


def _settings_risk_problem(where: str, names: list):
    """Console par sirf jagah aur file/variable ke naam (koi path, value ya content nahi). Awaaz mein seedha paigham."""
    place = {"project": "project folder", "home": "Windows home folder", "environment": "Huzaifa ke environment",
             "comspec": "Windows ki ComSpec setting", "autorun": "Windows registry (CMD AutoRun)",
             "proxy": "Windows system proxy settings"}
    print(f"(Coding agent: hifazati check fail, {place.get(where, where)}: {', '.join(names)}. Is se aider ki "
          f"settings, traffic ya chalne wali command badal sakti hai, is liye coding agent nahi chalaya. Huzaifa ne "
          f"kuch badla nahi, aur koi value dikhayi nahi gayi.)")
    if where == "project":
        speak("Project folder mein aider ki settings badalne wali file hai, jaise dot env ya aider config. "
              "Hifazat ke liye coding agent nahi chalaya.")
    elif where == "home":
        speak("Aap ke Windows home folder mein aider ki settings badalne wali file hai. "
              "Hifazat ke liye coding agent nahi chalaya.")
    elif where == "comspec":
        speak("Windows ki ComSpec setting asli cmd ki taraf ishara nahi kar rahi, ya check nahi ho saki. "
              "Hifazat ke liye coding agent nahi chalaya.")
    elif where == "autorun":
        speak("Windows registry mein CMD AutoRun set hai, ya check nahi ho saka. Hifazat ke liye coding agent nahi "
              "chalaya.")
    elif where == "proxy":
        speak("Windows mein system proxy set hai, ya check nahi ho saki. Hifazat ke liye coding agent nahi chalaya.")
    else:
        speak("Huzaifa ke mahol mein aider, proxy, certificate ya LiteLLM ki koi setting set hai. Hifazat ke liye "
              "coding agent nahi chalaya.")


# ----------------------------------------------------------------- command aur kaam
def _template_problem(template):
    """coding_agent_command ki jaanch. None = theek; warna wajah (template khud nahi, us mein path/username ho
    sakta hai). Shart: {task} bilkul ek dafa, akela double quotes ke andar ("{task}" ya --message="{task}"), aur
    poore template ke quotes aise hon ke cmd.exe (do dafa: cmd /c, phir start wala cmd /k) aur program ke
    arguments (Windows ka CommandLineToArgvW usool) dono unhein ek hi tarah samjhein. Shak ho to mana (fail-closed):
    - nayi line: cmd use command ka khatma samajhta hai (ek se zyada commands);
    - ^ : cmd ka escape (^" cmd ke liye quote nahi, arguments ke liye quote) -> dono ka hisaab alag;
    - \\" : arguments ke liye escaped quote, cmd ke liye aam quote -> hisaab alag;
    - "" : quotes ke andar/bahar is ka matlab usool par munhasir -> andaza mushkil;
    - quotes ki taaq ginti: koi quote akela, baaqi line ulti tarah parse hoti;
    - /k ya /c ke foran baad quote: cmd pehla aur aakhri quote khud hata deta hai."""
    if not isinstance(template, str):
        return "command text nahi"
    if template.count(TASK_PLACEHOLDER) != 1:
        return "{task} bilkul ek dafa nahi"
    if "\r" in template or "\n" in template:
        return "command mein nayi line"
    if "^" in template:
        return "^ (cmd ka escape) mana"
    if '\\"' in template:
        return '\\" mana'
    if '""' in template:
        return '"" mana'
    if template.count('"') % 2:
        return "quotes jore mein nahi (taaq ginti)"
    if re.search(r'(?i)(?:^|\s)/[ck]\s*"', template):
        return "/k ya /c ke foran baad quote"
    i = template.index(TASK_PLACEHOLDER)
    before, after = template[:i], template[i + len(TASK_PLACEHOLDER):]
    # Foran pehle khulne wala quote (us se pehle ki ginti taaq) aur foran baad band hone wala: "{task}" akela
    if not (before.endswith('"') and after.startswith('"') and before.count('"') % 2 == 1):
        return '{task} akela double quotes ke andar nahi'
    return None


def _clean_task(task: str) -> str:
    """Shell ke khaas characters hata do (pehle jaisa), taake boli hui baat koi aur command na chala de. Phir:
    aakhir ke "\\" (closing quote ko escape kar dete) aur shuru ke "-" (aider use flag samajh kar ruk jata) bhi."""
    text = "".join(ch for ch in task if ch not in '"&|<>^%!`\r\n')
    text = re.sub(r"[\s\\]+\Z", "", text)
    text = re.sub(r"\A[\s\-]+", "", text)
    return text.strip()


def _bare_aider_missing(template: str) -> bool:
    """Command ka program seedha 'aider' ho (template: start cmd /d /k aider ... ya purana start cmd /k aider ...)
    aur PATH par na mile? Path wala aider, venv/call/&& wala ya koi aur program: check hi nahi (False), taake sahi
    installation ghalti se na ruke. Sirf warning ke liye: window phir bhi khulti hai (nayi CMD ka PATH shayad alag ho)."""
    words = template.split()
    lowered = [w.lower() for w in words]
    for prefix in (["start", "cmd", "/d", "/k"], ["start", "cmd", "/k"]):  # /D bhi (lower() ke baad)
        if lowered[:len(prefix)] == prefix:
            words = words[len(prefix):]
            break
    return bool(words) and words[0].lower() == "aider" and shutil.which("aider") is None


def _task_privacy(*texts):
    """(niji?, jaanch fail hui?). Helper na ho ya ghalti de: (True, True), yani niji samjho aur sawal mein batao."""
    if _is_private is None:
        return True, True
    try:
        return any(_is_private(t) for t in texts if isinstance(t, str) and t.strip()), False
    except Exception:  # noqa: BLE001
        return True, True


def _online_service(template: str) -> str:
    """Haan/nahi ke sawal ke liye: kaam kis AI ko ja sakta hai (config ki command se; model ka poora naam nahi)."""
    return "Google Gemini" if "gemini" in template.lower() else "config wale AI model (shayad online)"


@_cancel.reports("coding_task")  # window khuli = unknown (Aider chala ya nahi pata nahi); "nahi" = cancelled
def coding_task(task: str):
    if CONTACTS_UNAVAILABLE.is_set():  # M1: haan/nahi se PEHLE: coding agent (online model) nahi chalta
        speak(ONLINE_AI_BLOCKED_MESSAGE)
        return None
    template = CONFIG.get("coding_agent_command", "")
    if not template:
        speak("config.json mein coding_agent_command set nahi hai.")
        return
    problem = _template_problem(template)
    if problem:
        print("(Coding agent: coding_agent_command theek nahi (" + problem + '). {task} bilkul ek dafa, akela double '
              'quotes ke andar ("{task}") ho, aur ^, \\", "" ya akela quote na ho. Coding agent nahi chalaya.)')
        speak("config.json mein coding agent ki command theek nahi: us mein task ki jagah bilkul ek dafa, double "
              "quotes ke andar honi chahiye. Is liye coding agent nahi chalaya.")
        return
    # Sirf config wala project folder, sakht jaanch ke saath (Home ya kisi aur folder par kabhi nahi)
    folder, reason = _coding_folder()
    if folder is None:
        _coding_folder_problem(reason)
        return
    ignored, reason = _aider_files_ignored(folder)  # aider ki history files git mein na jayen
    if not ignored:
        _ignore_problem(reason)
        return
    where, names = _aider_settings_risk(folder)  # .env / .aider.* / AIDER_* waghaira aider ko na badlein
    if where:
        _settings_risk_problem(where, names)
        return
    if not isinstance(task, str):  # list/dict/number/None: ajeeb jor tor ke bajaye seedha mana
        print(f"(Coding agent: kaam text nahi tha ({type(task).__name__}), coding agent nahi chalaya)")
        speak("Coding ka kaam samajh nahi aaya.")
        return
    safe_task = _clean_task(task)
    if not safe_task:
        speak("Coding ka kaam samajh nahi aaya.")
        return
    if len(safe_task) > TASK_MAX_CHARS:
        print(f"(Coding agent: kaam {len(safe_task)} harf ka hai, had {TASK_MAX_CHARS}. Coding agent nahi chalaya.)")
        speak(f"Coding ka kaam bohat lamba hai, {TASK_MAX_CHARS} harf se zyada. Chhota kar ke dobara boliye.")
        return
    command = template.replace(TASK_PLACEHOLDER, safe_task)
    # Pakki jaanch: kaam ne quotes ka hisaab nahi badla (safe_task mein " ho hi nahi sakta, phir bhi fail-closed)
    if command.count('"') != template.count('"') or "^" in command:
        print("(Coding agent: kaam bharne ke baad command ke quotes badal gaye, coding agent nahi chalaya)")
        speak("Coding ka kaam samajh nahi aaya.")
        return
    if len(command) > COMMAND_MAX_CHARS:
        print(f"(Coding agent: poori command {len(command)} harf ki hai, had {COMMAND_MAX_CHARS}. Nahi chalaya.)")
        speak("Coding agent ki command Windows ki had se lambi ho rahi hai, is liye nahi chalaya.")
        return
    # Sawal mein sirf folder ka naam (poora path ya Windows username nahi). Niji kaam: sirf offline awaaz.
    # C-1: isi EK sawal mein online jane ki saaf baat, aur kaam niji lage (ya jaanch na ho sake) to izafi warning.
    private, check_failed = _task_privacy(task, safe_task)
    if check_failed:
        print("(Coding agent: privacy ki jaanch nahi ho saki, haan/nahi ke sawal mein warning di ja rahi hai)")
        warning = "Dhyan dein: privacy ki jaanch nahi ho saki, is liye is kaam ko niji samajh kar pooch raha hoon. "
    elif private:
        warning = ("Dhyan dein: is kaam mein niji alfaaz ya maloomat lag rahi hai, jaise kisi ka naam, number ya "
                   "paigham. ")
    else:
        warning = ""
    if not confirm(f"{warning}{folder.name} project mein coding agent (Aider) ko ye kaam dun: {safe_task}? Ye kaam aur "
                   f"Aider ke chune hue project files ke code ka hissa online {_online_service(template)} ko ja sakta "
                   f"hai, is liye project mein password, API key ya niji maloomat ho to wo bhi ja sakti hai.",
                   sensitive=True):
        speak("Theek hai, coding agent nahi chalaya.")
        return
    # Haan/nahi ke dauran folder hat gaya, ghalat ho gaya, ya junction kahin aur ishara karne laga?
    again, reason = _coding_folder()
    if again is None:
        _coding_folder_problem(reason)
        return
    if _norm(again) != _norm(folder):
        print_private(f"(Coding agent: project folder ki asal jagah badal gayi: {folder} -> {again}. Nahi chalaya.)",
                      f"(Coding agent: project folder ki asal jagah badal gayi: {redact(folder)} -> {redact(again)}."
                      f" Nahi chalaya.)")
        speak("Haan ya nahi ke dauran project folder ki asal jagah badal gayi, is liye coding agent nahi chalaya.")
        return
    ignored, reason = _aider_files_ignored(again)  # haan/nahi ke dauran .gitignore badli to nahi
    if not ignored:
        _ignore_problem(reason)
        return
    where, names = _aider_settings_risk(again)  # haan/nahi ke dauran koi settings file/env to nahi aaya
    if where:
        _settings_risk_problem(where, names)
        return
    subprocess.Popen(command, cwd=str(again), shell=True)  # asal (resolve shuda) folder mein
    # "start" hamesha kamyab hota hai, chahe aider chale ya na chale: is liye sirf wohi batao jo pata hai
    if _bare_aider_missing(template):
        speak("Coding agent ki nayi window khol di hai, lekin aider is laptop par PATH mein nahi mila, is liye shayad "
              "shuru na ho. Window mein dekh lein.")
    else:
        speak("Coding agent ki nayi window khol di hai. Aider shuru hua ya nahi, wo us window mein dekh lein.")
    return _cancel.UNKNOWN  # audit: "start" hamesha kamyab, Aider ka asal nateeja code nahi jaanta
