"""Relay (aadha khud-kaar): Claude Code ki report browser mein khuli ChatGPT chat tak, aur ChatGPT ka agla prompt wapas
aap tak. "report chatgpt ko bhejo" kahein.

Tareeqa:
1. Report file: %LOCALAPPDATA%\\Huzaifa\\relay\\report.md (Claude Code har report ke aakhir mein yahan likhta hai).
2. Preview + privacy jaanch (R-M1/R-M2): poori report interface mein (mili hui niji/secret cheezein chhupa kar) aur
   un ki list. Haan/nahi: report ChatGPT (OpenAI) ko bhejun? Kuch mila ho to: asal bhejun? nahi to: chhupa kar bhejun?
   Jaanch fail ho to kuch nahi jata (fail-closed).
3. ChatGPT chat chunna (R-M5): har woh browser window jis ke samne wale tab ka address chatgpt.com ho. Har ek ke liye
   naam aur chat ki pehchan ke saath haan/nahi; pehli "haan" wali chat chuni jati hai, koi nahi to ruk jata hai.
4. Report preview ke baad badli to purani "haan" bekaar: naya preview aur nayi tasdeeq.
5. Har paste, har Enter aur jawab ke har intezar se FAURAN pehle (R-H1): wahi window samne, tab ka address chatgpt.com
   aur WAHI chat (/c/<id>); nayi chat ho to pehle Enter ke baad us ki nayi id pin. Enter se pehle box mein bilkul wohi
   text. Kuch bhi farq: foran ruk jata hai, na paste, na Enter, na Delete (Delete ab kahin nahi). Jawab ke intezar
   wali jaanch mein Esc nahi (page par click, sirf sahi chat ki tasdeeq ke baad).
6. Enter ke baad tasdeeq (Fix 1): box khaali + paigham chat mein nazar aaye tabhi "gaya"; text box mein hi ho to
   NOT SENT; haalat yaqeeni na ho to ruk jao. Dobara Enter kabhi nahi.
7. Jawab = page ke text mein nishani ke BAAD wala hissa; kuch second na badle to poora. Chat bhar jana (Fix 2, teen
   nateeje, _context_state): banner ka POORA asal jumla chat ki history mein (quote) = NOT_CONTEXT_FULL; page ke bilkul
   aakhir mein "New chat" label ke saath lekin element ki tasdeeq nahi = UNVERIFIED (bhejna ruk, pakka daawa nahi, aap
   se poocha jata hai ke banner screen par dikh raha hai?); element ki tasdeeq ke saath = CONTEXT_FULL (abhi DOM ka
   raasta nahi, is liye live mein sirf aap ki "haan" se). Chat bhari ho ya limit: relay khud nayi chat NAHI kholta; aap
   ChatGPT ka apna "New chat" button dabate hain, relay nayi chat (alag id, wahi project) pakki karta hai, aur aap ki
   "haan" ke baad hi report shuru se wahan. Timeout: ruk jao.
8. Aakhri jawab (agla prompt) interface mein. Haan/nahi: prompt clipboard par rakh kar VS Code samne. Ctrl+V aur Enter
   AAP dabate hain: Huzaifa Claude Code ko kabhi khud kuch nahi bhejta.

Hifazat: clipboard pehle bachaya aur baad mein wapas (sirf aakhri prompt aap ki marzi se clipboard par); ROKO / mouse
kone mein (FAILSAFE) se ruk jata hai. Report/prompt ka text kabhi bola nahi jata; log mein sirf lambai. Chrome ke
Ctrl+Shift+C / Ctrl+Shift+O / Shift+Esc istemal NAHI hote (Chrome inhein DevTools / bookmarks / task manager ke liye
pakad leta hai; 2026-11-30 aazmaya).

Dependency sirf neeche ki taraf: common (secret patterns), config, confirm, contacts, logsetup, tts, ui_server,
winapi. Ye module jarvis.py ko import nahi karta. Import par koi kaam nahi.
"""

import ctypes
import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

import pyautogui
import pyperclip

from huzaifa import ui_server
from huzaifa.common import SECRET_PATTERNS as _GIT_SECRETS  # Batch A: shared patterns (pehle git_push._SECRETS)
from huzaifa.config import BASE
from huzaifa.confirm import confirm
from huzaifa.contacts import CONTACTS
from huzaifa.logsetup import print_private
from huzaifa.tts import speak
from huzaifa.winapi import _clipboard_restore, _clipboard_snapshot, _kernel32, _user32, foreground_window, window_rect

RELAY_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Huzaifa" / "relay"
REPORT_FILE = RELAY_DIR / "report.md"
STATE_FILE = RELAY_DIR / "state.json"
PART_CHARS = 4000          # ek hisse ki had (lambi paste ChatGPT file bana deta hai, phir box ki tasdeeq nahi hoti)
MAX_REPORT = 60_000
POLL_SECONDS = 3.0
STABLE_POLLS = 3           # itni dafa lagataar wohi jawab = poora (takreeban 9 second)
ANSWER_TIMEOUT = 300       # ek hisse ke jawab ka zyada se zyada intezar
STALE_MINUTES = 120        # is se purani report par note
MAX_PREVIEW_ROUNDS = 3     # report baar baar badle to itni dafa naya preview, phir ruk jao

_BROWSERS = {"chrome.exe", "msedge.exe"}
_UI_TITLE = re.compile(r"^Huzaifa(?:$|\s+[-—]\s)")   # Huzaifa ka apna interface (Edge app): kabhi nahi
_CHATGPT_URL = re.compile(r"^https://chatgpt\.com(?:[/?#]|$)")
_CHAT_ID = re.compile(r"/c/([0-9A-Za-z-]{8,})")
_PROJECT_URL = re.compile(r"^https://chatgpt\.com/g/(g-p-[^/?#]+)")
_TITLE_TAIL = re.compile(r"\s+[-—]\s+(?:.*\s[-—]\s+)?(?:Google Chrome|Microsoft​? Edge)\s*$")
_LIMIT = re.compile(r"(?:reached|hit)\b.{0,40}\blimit|usage limit|limit (?:resets|reached)|upgrade to (?:plus|pro)|"
                    r"you'?ve reached", re.I)
_STATUS_ONLY = re.compile(r"^(?:thinking|thought for[^\n]*|reasoning|searching[^\n]*|analy[sz]ing[^\n]*)\W*$", re.I)
_ENUM_PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

_stop = threading.Event()
_lock = threading.Lock()


class _Stopped(Exception):
    """ROKO ya koi hifazati shart: aage kuch nahi (args[0] = awaaz ka paigham, ya None)."""


class _NotSent(Exception):
    """Enter dabaya lekin paigham ka jana pakka nahi. args[0]: "not_sent" (text ab bhi box mein), "context_full"
    (box mein text + chat bhar jane ka pakka nishan), "uncertain" (haalat yaqeeni nahi). Dobara Enter kabhi nahi."""


# Fix 2 (false-positive fix, 2026-11-30): chat bhar jane ki pehchan ke teen nateeje.
CONTEXT_FULL, NOT_CONTEXT_FULL, CTX_UNVERIFIED = "CONTEXT_FULL", "NOT_CONTEXT_FULL", "UNVERIFIED"
# Banner ka POORA asal jumla (akela "Context window full" kaafi nahi; aam ghalti bilkul nahi)
_BANNER_FULL = re.compile(r"Context window full\W{0,8}Start a new chat with an automatic summary of this conversation"
                          r"\W{0,4}or upgrade to continue here", re.I)
_OLD_LIMIT = re.compile(r"You(?:'|’)?ve reached the maximum length for this conversation\W{0,4}but you can keep "
                        r"talking by starting a new chat", re.I)
_TAIL_MAX = 300            # banner ke baad page ke aakhir tak itne harf tak sirf UI labels (box ka apna text alag)
SEND_CHECKS = 3            # Enter ke baad box khaali hone ki itni dafa jaanch (1-1 second)
VISIBLE_CHECKS = 5         # box khaali hone ke baad paigham chat mein dhoondhne ki zyada se zyada padhaiyan (1-1 s)


def stop():
    """Interface ka ROKO."""
    _stop.set()


# ----------------------------------------------------------------- R-M4: relay ki pehchan (AI aur WhatsApp se pehle)
_ASSISTANT = r"(?:chat\s*gpt|chatgpt|چیٹ\s*جی\s*پی\s*ٹی)"
_REPORT_WORDS = r"(?:report|reports|prompt|رپورٹ|پرامپٹ)"
_RELAY_VERBS = r"(?:bhej\w*|send\w*|forward\w*|de\s*do|dedo|lao|le\s*aao|le\s*ao|bring|بھیج\w*|لاؤ|دے\s*دو)"
_RELAY_INTENT = re.compile(
    rf"(?:{_REPORT_WORDS}.*{_ASSISTANT}|{_ASSISTANT}.*{_REPORT_WORDS}).*(?<!\w){_RELAY_VERBS}(?!\w)"
    rf"|(?<!\w){_RELAY_VERBS}(?!\w).*(?:{_REPORT_WORDS}.*{_ASSISTANT}|{_ASSISTANT}.*{_REPORT_WORDS})", re.I)


def relay_plan(command: str):
    """Bina AI: command mein ChatGPT + report/prompt + bhejna/lana teeno hon to {"action": "relay"}, warna None.
    Sirf "report bhejo" (ChatGPT ke baghair) kabhi relay nahi (woh kisi aur ko bhejna bhi ho sakta hai)."""
    if not isinstance(command, str) or not command.strip():
        return None
    return {"action": "relay"} if _RELAY_INTENT.search(" ".join(command.lower().split())) else None


# ----------------------------------------------------------------- R-M2: privacy jaanch (sirf pehchan, text nahi badalta)
_EXTRA_PATTERNS = (
    ("Private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")),
    ("Bearer token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}")),
    ("Password / token", re.compile(r"(?i)\b(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key|"
                                    r"client[_-]?secret|auth)\b\s*[:=]\s*[^\s'\"`,;)]{6,}")),
    (".env value", re.compile(r"(?m)^\s*(?:export\s+)?[A-Z][A-Z0-9_]{2,}=[^\s#]{4,}")),
    ("CNIC", re.compile(r"(?<!\d)\d{5}-?\d{7}-?\d(?!\d)")),
    ("Phone number", re.compile(r"(?<![\w.])\+?\d(?:[\s.\-]{0,2}\d){9,13}(?![\w])")),
    ("Email", re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")),
    ("IP address", re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])")),
    ("Windows user folder", re.compile(r"(?i)\b[A-Z]:\\Users\\[^\\\n]+")),
    ("Lamba token", re.compile(r"(?<![A-Za-z0-9_\-/])(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])"
                               r"[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9_\-/])")),
)
_SAFE_IPS = {"127.0.0.1", "0.0.0.0"}
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _scan(text: str) -> list:
    """Mumkin secret/niji cheezein: [(qisam, start, end)], overlap ke baghair, tarteeb se. Sirf pehchan: text badalta
    nahi aur kahin print nahi hota. Koi ghalti bahar jati hai (bulane wala fail-closed karta hai)."""
    found = []
    for label, pattern in tuple(_GIT_SECRETS) + _EXTRA_PATTERNS:
        for m in pattern.finditer(text):
            value = m.group(0)
            if label == "IP address" and value in _SAFE_IPS:
                continue
            if label == "Phone number" and _ISO_DATE.match(value.strip()):
                continue
            found.append((label, m.start(), m.end()))
    low = text.lower()
    for name in list(CONTACTS):  # saved contacts ke naam, poore lafz ki tarah (naam kahin print nahi hota)
        if isinstance(name, str) and len(name) >= 3:
            for m in re.finditer(rf"(?<!\w){re.escape(name.lower())}(?!\w)", low):
                found.append(("Contact ka naam", m.start(), m.end()))
    found.sort(key=lambda f: (f[1], -(f[2] - f[1])))
    merged = []
    for label, start, end in found:
        if merged and start < merged[-1][2]:  # pehle wale ke andar/upar: lamba wala rakho
            continue
        merged.append((label, start, end))
    return merged


def _mask(text: str, findings: list) -> str:
    """Mili hui jagahen "[chhupaya: qisam]" se badal kar (sirf preview ya aap ki ijazat se chhupa hua version)."""
    out, pos = [], 0
    for label, start, end in findings:
        out.append(text[pos:start])
        out.append(f"[chhupaya: {label}]")
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _findings_summary(text: str, findings: list) -> str:
    """Interface ke liye list: qisam aur line number (value kabhi nahi)."""
    rows = [f"- {label} (line {text.count(chr(10), 0, start) + 1})" for label, start, _ in findings[:40]]
    more = f"\n- … aur {len(findings) - 40}" if len(findings) > 40 else ""
    return "\n".join(rows) + more


# ----------------------------------------------------------------- windows
def _title(hwnd) -> str:
    h = ctypes.c_void_p(hwnd)
    n = _user32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(h, buf, n + 1)
    return buf.value


def _exe(hwnd) -> str:
    pid = ctypes.c_ulong()
    _user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    handle = _kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size, path = ctypes.c_ulong(1024), ctypes.create_unicode_buffer(1024)
        if _kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, path, ctypes.byref(size)):
            return os.path.basename(path.value).lower()
        return ""
    finally:
        _kernel32.CloseHandle(ctypes.c_void_p(handle))


def _windows() -> list:
    """Dikhti top-level windows: [(handle, title, exe)]."""
    found = []

    def visit(hwnd, _lparam):
        try:
            if hwnd and _user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
                title = _title(hwnd)
                if title:
                    found.append((hwnd, title, _exe(hwnd)))
        except Exception:  # noqa: BLE001
            pass
        return True

    _user32.EnumWindows(_ENUM_PROC(visit), 0)
    return found


def _focus(hwnd) -> bool:
    if _user32.IsIconic(ctypes.c_void_p(hwnd)):
        _user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE
    pyautogui.press("alt")  # Windows ki foreground pabandi ka aam hal
    _user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    time.sleep(0.5)
    return foreground_window()[0] == hwnd


def _copy(keys_before=()) -> str:
    """Clipboard ke zariye text lena (pehle khaali, taake purana clipboard ghalti se nateeja na lage)."""
    pyperclip.copy("")
    for keys in keys_before:
        pyautogui.hotkey(*keys)
        time.sleep(0.15)
    pyautogui.hotkey("ctrl", "c")
    time.sleep(0.35)
    try:
        return pyperclip.paste() or ""
    except pyperclip.PyperclipException:
        return ""


def _tab_url() -> str:
    """Samne wale tab ka address (Ctrl+L, Ctrl+C, Esc, Esc: focus wapas page ke pichle hisse par)."""
    url = _copy(keys_before=[("ctrl", "l")])
    pyautogui.press("esc")
    time.sleep(0.1)
    pyautogui.press("esc")
    time.sleep(0.1)
    return url.strip()


def _vscode():
    """Huzaifa wali VS Code window (title mein project folder ka naam), warna koi bhi VS Code."""
    codes = [(h, t) for h, t, e in _windows() if e == "code.exe"]
    for h, t in codes:
        if BASE.name.lower() in t.lower():
            return h
    return codes[0][0] if codes else None


# ----------------------------------------------------------------- R-H1 / R-M5: target chat
class _Target:
    """Chuni hui ChatGPT chat: window + address + chat ki pehchan (/c/<id>). Nayi chat (id nahi) mein pehle Enter ke
    baad ChatGPT jo nayi id deta hai, wohi aik dafa pin hoti hai (allow_new_id)."""

    def __init__(self, hwnd, title, url):
        self.hwnd, self.title, self.url = hwnd, title, url
        self.chat_id = _chat_id(url)
        self.allow_new_id = False

    def label(self) -> str:
        name = _TITLE_TAIL.sub("", self.title).strip() or "ChatGPT"
        chat = f"chat ka aakhri hissa {self.chat_id[-6:]}" if self.chat_id else "nayi chat"
        return f"{name} ({chat})"


def _chat_id(url: str):
    m = _CHAT_ID.search(url or "")
    return m.group(1) if m else None


def _base(url: str) -> str:
    return re.split(r"[?#]", url or "", maxsplit=1)[0].rstrip("/")


def _same_chat(target: _Target, url: str) -> bool:
    """Address wahi chat hai? chatgpt.com lazmi; id ho to bilkul wahi id. Nayi chat: wahi address, ya (pehle Enter ke
    baad) usi project/jagah mein ChatGPT ki di hui pehli id, jo phir pin ho jati hai."""
    if not _CHATGPT_URL.match(url or ""):
        return False
    cid = _chat_id(url)
    if target.chat_id:
        return cid == target.chat_id
    if _base(url) == _base(target.url):
        return True
    if target.allow_new_id and cid:
        start = _PROJECT_URL.match(target.url)
        if start and not url.startswith(f"https://chatgpt.com/g/{start.group(1)}/"):
            return False
        target.chat_id = cid  # pin: is ke baad sirf yahi chat
        return True
    return False


def _verify(target: _Target, click_at=None):
    """Har paste / Enter / jawab parhne se FAURAN pehle: wahi window samne, wahi chat. Farq: _Stopped (Esc ke ilawa
    kuch nahi dabaya jata). Window samne na ho to us ko samne la kar phir address ki jaanch.
    Address bar se nikalna: click_at na ho to Esc, Esc (focus wapas ChatGPT ke box par: paste/Enter se pehle). click_at
    ho to (jawab ke intezar mein, taake Esc ChatGPT ke kaam mein dakhal na de) page ke khaali kinare par click, aur woh
    bhi SIRF tab jab address sahi chat ka nikle (ghalat tab par koi click nahi)."""
    if _stop.is_set():
        raise _Stopped("Relay rok diya.")
    if foreground_window()[0] != target.hwnd and not _focus(target.hwnd):
        raise _Stopped("ChatGPT ki window samne nahi aa saki, is liye ruk gaya. Aage kuch nahi bheja.")
    url = _copy(keys_before=[("ctrl", "l")]).strip()
    if not _same_chat(target, url):
        pyautogui.press("esc")
        raise _Stopped("ChatGPT ka tab ya chat badal gayi, is liye ruk gaya. Aage kuch nahi bheja.")
    if click_at:
        pyautogui.click(*click_at)
    else:
        pyautogui.press("esc")
        time.sleep(0.1)
        pyautogui.press("esc")
    time.sleep(0.1)
    if foreground_window()[0] != target.hwnd:
        raise _Stopped("Beech mein doosri window samne aa gayi, is liye ruk gaya. Aage kuch nahi bheja.")


def _candidates() -> list:
    """Har browser window jis ke samne wale tab ka address chatgpt.com ho (Huzaifa ka interface aur DevTools nahi)."""
    found = []
    for hwnd, title, exe in _windows():
        if exe not in _BROWSERS or _UI_TITLE.match(title.strip()) or title.startswith("DevTools"):
            continue
        if not _focus(hwnd):
            continue
        url = _tab_url()
        if _CHATGPT_URL.match(url):
            found.append(_Target(hwnd, title, url))
    return found


def _choose_target() -> _Target:
    """R-M5: kabhi khud se pehli window nahi. Har ChatGPT chat ke liye naam + pehchan ke saath haan/nahi (sensitive:
    chat ka naam niji ho sakta hai); pehli "haan" chuni jati hai. Koi nahi mili / koi nahi chuni: ruk jao."""
    found = _candidates()
    if not found:
        raise _Stopped("Chrome mein khuli ChatGPT chat nahi mili. ChatGPT wala tab samne khol kar dobara kahein.")
    if len(found) > 1:
        ui_server.message("hz", "ChatGPT ki ye chats khuli hain:\n" +
                          "\n".join(f"{i}. {t.label()}" for i, t in enumerate(found, 1)))
    for t in found:
        if _focus(t.hwnd) and confirm(f"Report is ChatGPT chat mein bhejun: {t.label()}?", sensitive=True):
            return t
    raise _Stopped("Koi ChatGPT chat nahi chuni, is liye kuch nahi bheja.")


# ----------------------------------------------------------------- ChatGPT
def _norm(text: str) -> str:
    return " ".join((text or "").split())


def _box_state(text: str) -> str:
    """Box (focus wahin ho) ki haalat, Ctrl+A/Ctrl+C se: "same" (bilkul yahi text), "empty" (khaali), "other" (kuch
    aur, maslan focus box mein nahi tha aur poora page select hua: yaqeeni nahi)."""
    got = _norm(_copy(keys_before=[("ctrl", "a")]))
    if got == _norm(text):
        return "same"
    return "empty" if not got else "other"


def _box_has(text: str) -> bool:
    """Box mein (focus wahin ho) bilkul yahi text hai? Khaali lines/spaces ka farq maaf."""
    return _box_state(text) == "same"


def _banner_element():
    """ChatGPT ke page ke DHANCHE (DOM / accessibility) se "Context window full" banner ka element: {"found": bool,
    "near_composer": bool, "text": str}, ya None = ye maloomat milne ka koi raasta nahi.
    Is laptop par relay page sirf clipboard ke TEXT ke taur par parhta hai (Ctrl+A/Ctrl+C); DOM ya accessibility tree
    ka koi aazmaya hua raasta nahi, is liye abhi hamesha None (andaza nahi). Element ki tasdeeq na ho to relay khud
    kabhi CONTEXT_FULL nahi kehta: aap se poochta hai ke banner screen par dikh raha hai ya nahi."""
    return None


def _context_state(page: str, sent_texts=()) -> str:
    """Chat bhar jane ki pehchan, teen nateeje:
    - CONTEXT_FULL: banner ka element mila, box ke qareeb, aur us mein poora asal jumla (sirf _banner_element se).
    - NOT_CONTEXT_FULL: poora jumla page par nahi, ya hai lekin chat ki HISTORY mein (us ke baad aur text hai, ya
      "New chat" button ka label nahi) = kisi paigham mein quote. Hamare apne bheje gaye text pehle hata diye jate hain.
    - UNVERIFIED: poora jumla page ke bilkul aakhir mein (box ke qareeb wali jagah) "New chat" label ke saath, lekin
      element ki tasdeeq nahi; ya page parha hi na ja saka. Bhejna rukta hai, lekin pakka daawa nahi."""
    if not isinstance(page, str) or not page.strip():
        return CTX_UNVERIFIED
    element = _banner_element()
    if element is not None:
        if element.get("found") and element.get("near_composer") and _BANNER_FULL.search(_norm(element.get("text", ""))):
            return CONTEXT_FULL
        if element.get("found"):
            return CTX_UNVERIFIED  # element hai lekin jagah ya poora jumla pakka nahi
    flat = _norm(page)
    for t in sent_texts:
        if t:
            flat = flat.replace(_norm(t), " ")
    hits = list(_BANNER_FULL.finditer(flat)) + list(_OLD_LIMIT.finditer(flat))
    if not hits:
        return NOT_CONTEXT_FULL
    last = max(hits, key=lambda m: m.end())
    tail = flat[last.end():]
    at_end = len(tail) <= _TAIL_MAX and (last.re is _OLD_LIMIT or "new chat" in tail.lower())
    return CTX_UNVERIFIED if at_end else NOT_CONTEXT_FULL


def _confirm_sent(target: _Target, text: str, marker: str):
    """Fix 1: Enter ke baad tasdeeq ke paigham waqai gaya. Sirf Enter dabana kaafi nahi.
    - Har jaanch se pehle wahi chat (_verify). Enter dab chuka hai, is liye box ki jaanch ke dauran chat / address /
      window badle, tasdeeq fail ho ya koi anjaani ghalti aaye to "uncertain" (L-2; NOT SENT kabhi nahi kaha jata).
    - Box mein ab bhi wahi text (3 dafa, 1-1 s): NOT SENT (chat bhar jane ka pakka nishan ho to "context_full").
    - Box mein kuch aur: "uncertain".
    - Box khaali (khaali box akela saboot NAHI): page VISIBLE_CHECKS (5) dafa tak, 1-1 second ke waqfe se parho (page
      update hone mein dair ho sakti hai; teesre live test mein yahi dekha). Har parhai se pehle _page_text ke andar
      wahi R-H1 tasdeeq (window, address, chat id). Paigham (nishani) mil jaye to foran SENT. Har parhai par
      chat-bhari ki jaanch bhi (context_full / context_unverified par foran ruk). Page khaali parha jaye, ya kisi parhai
      se pehle chat/window/address badle, page parhne mein koi anjaani ghalti aaye (L-1), ya 5 parhaiyon mein na mile:
      "uncertain" (UNVERIFIED). ROKO aur FAILSAFE wese hi foran rokte hain.
    Kahin bhi Enter dobara, paste dobara, Delete ya koi aur tabahi wala kaam nahi."""
    state = "same"
    for _ in range(SEND_CHECKS):
        time.sleep(1.0)
        try:  # L-2: Enter dab chuka hai; ab chat/address/window badle ya tasdeeq fail ho to "uncertain" (NOT SENT nahi)
            _verify(target)
            state = _box_state(text)
        except _Stopped as e:
            if _stop.is_set():
                raise  # ROKO: wese hi foran ruk
            print(f"(Relay: Enter ke baad box ki jaanch ke dauran {str(e.args[0])[:60]})")
            raise _NotSent("uncertain") from None
        except pyautogui.FailSafeException:
            raise  # FAILSAFE: wese hi foran ruk
        except Exception as e:  # noqa: BLE001 (anjaani ghalti: sirf qisam log, koi text nahi)
            print(f"(Relay: Enter ke baad box ki jaanch mein ghalti: {type(e).__name__})")
            raise _NotSent("uncertain") from None
        if state != "same":
            break
    if state == "same":
        ctx = _context_state(_page_text(target), [text])
        raise _NotSent({CONTEXT_FULL: "context_full", CTX_UNVERIFIED: "context_unverified"}.get(ctx, "not_sent"))
    if state == "other":
        raise _NotSent("uncertain")
    for i in range(VISIBLE_CHECKS):  # box khaali: ab nishani sirf chat ke paigham mein ho sakti hai
        if i:
            time.sleep(1.0)
        try:
            page = _page_text(target)
        except _Stopped as e:
            if _stop.is_set():
                raise  # ROKO: wese hi foran ruk
            print(f"(Relay: paigham ki tasdeeq ke dauran {str(e.args[0])[:60]})")
            raise _NotSent("uncertain") from None
        except pyautogui.FailSafeException:
            raise  # FAILSAFE: wese hi foran ruk
        except Exception as e:  # noqa: BLE001 (L-1: anjaani parhai/copy/UI ghalti; page ka text kabhi log nahi)
            print(f"(Relay: paigham ki tasdeeq ke dauran page parhne mein ghalti: {type(e).__name__})")
            raise _NotSent("uncertain") from None
        if not isinstance(page, str) or not page.strip():
            raise _NotSent("uncertain")  # page parha hi na ja saka
        if marker in page:
            return  # SENT: box khaali + paigham chat mein nazar aaya
        ctx = _context_state(page, [text])
        if ctx != NOT_CONTEXT_FULL:
            raise _NotSent("context_full" if ctx == CONTEXT_FULL else "context_unverified")
    raise _NotSent("uncertain")


def _send_part(target: _Target, text: str, marker: str):
    """Ek hissa: tasdeeq -> paste -> box mein wohi text? -> tasdeeq -> box mein ab bhi wohi? -> Enter -> jana pakka
    (_confirm_sent). Kahin bhi farq: ruk jao (Delete kabhi nahi; box mein kuch reh gaya ho to aap khud dekh lein)."""
    _verify(target)                      # paste se faauran pehle
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.6)
    if not _box_has(text):
        raise _Stopped("ChatGPT ke box mein text theek se nahi gaya, is liye nahi bheja. Box mein kuch reh gaya ho to "
                       "khud mita dein.")
    _verify(target)                      # Enter se faauran pehle
    if not _box_has(text):               # address ki jaanch ke baad bhi focus usi box mein, aur text wahi
        raise _Stopped("Enter se pehle ChatGPT ka box pakka nahi ho saka, is liye nahi bheja. Box khud dekh lein.")
    pyautogui.press("end")
    pyautogui.press("enter")
    if not target.chat_id:
        target.allow_new_id = True       # nayi chat: ChatGPT ab id dega, pehli dafa pin hogi
    _confirm_sent(target, text, marker)  # Fix 1: sirf Enter ko kamyabi nahi maana jata


def _page_text(target: _Target) -> str:
    """Poore page ka text: tasdeeq (address bar se nikalna daayen khaali kinare par click se), Ctrl+A, Ctrl+C."""
    rect = window_rect(target.hwnd)
    if not rect:
        raise _Stopped("ChatGPT ki window ki jagah maloom nahi ho saki.")
    left, top, right, bottom = rect
    x, y = right - 70, (top + bottom) // 2
    _verify(target, click_at=(x, y))
    time.sleep(0.2)
    text = _copy(keys_before=[("ctrl", "a")])
    pyautogui.click(x, y)  # selection hatao
    return text


def _answer_after(page: str, marker: str):
    """Nishani ke baad ka text (ChatGPT ka jawab), aakhir ki bina harf wali lines ("⋮⋮" waghaira) ke baghair."""
    i = page.rfind(marker)
    if i < 0:
        return None
    lines = page[i + len(marker):].strip().splitlines()
    while lines and not re.search(r"\w", lines[-1]):
        lines.pop()
    return "\n".join(lines).strip()


def _wait_answer(target: _Target, marker: str, sent_texts=()):
    """Jawab ka intezar: (text, "ok" | "limit" | "context_full" | "context_unverified" | "timeout"). Har parhai se
    pehle chat ki tasdeeq (_page_text). Chat bhar jane ka nishan (pakka ya ghair-yaqeeni) dikhe to foran ruk."""
    started, last, same = time.monotonic(), None, 0
    while time.monotonic() - started < ANSWER_TIMEOUT:
        if _stop.is_set():
            raise _Stopped("Relay rok diya.")
        time.sleep(POLL_SECONDS)
        page = _page_text(target)
        ctx = _context_state(page, sent_texts)
        if ctx == CONTEXT_FULL:
            return None, "context_full"
        if ctx == CTX_UNVERIFIED:
            return None, "context_unverified"
        answer = _answer_after(page, marker)
        if answer and _LIMIT.search(answer[:600]):
            return answer, "limit"
        if not answer or _STATUS_ONLY.match(answer):
            last, same = None, 0
            continue
        same = same + 1 if answer == last else 0
        last = answer
        if same >= STABLE_POLLS - 1:
            return answer, "ok"
    return last, "timeout"


def _parts(report: str) -> list:
    """Report ke hisse (PART_CHARS tak), paragraph par torte hue; bohat lamba paragraph lines/harf par."""
    pieces = []
    for para in report.split("\n\n"):
        while len(para) > PART_CHARS:
            cut = para.rfind("\n", 0, PART_CHARS)
            cut = cut if cut > PART_CHARS // 2 else PART_CHARS
            pieces.append(para[:cut])
            para = para[cut:].lstrip("\n")
        pieces.append(para)
    parts, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + 2 + len(piece) > PART_CHARS:
            parts.append(cur)
            cur = piece
        else:
            cur = f"{cur}\n\n{piece}" if cur else piece
    if cur.strip():
        parts.append(cur)
    return parts


def _messages(parts: list, rid: str, fresh_chat: bool) -> list:
    """Har hisse ka poora paigham aur us ki nishani: [(text, marker)]."""
    n, out = len(parts), []
    note = "(Pichli chat ki limit poori ho gayi thi; ye usi Huzaifa project ka silsila hai.)\n\n" if fresh_chat else ""
    for i, part in enumerate(parts, 1):
        marker = f"[Huzaifa relay {rid} · hissa {i}/{n}]"
        if i < n:
            body = (f"{note if i == 1 else ''}(Hissa {i}/{n}: Claude Code ki report ka hissa. Abhi sirf OK likhein, "
                    f"agla hissa aa raha hai.)\n\n{part}")
        else:
            head = f"{note if n == 1 else ''}" + (f"(Hissa {n}/{n}, aakhri.)\n\n" if n > 1 else "")
            body = (f"{head}{part}\n\n(Report mukammal. Ab is report ke mutabiq Claude Code ke liye agla prompt "
                    f"likhein. Ye nishani line apne jawab mein na dohrayein.)")
        out.append((f"{body}\n{marker}", marker))
    return out


def _send_all(target: _Target, parts: list, fresh_chat: bool):
    """Saare hisse bari bari; har hisse ke jana pakka hone aur jawab ke baad agla. Wapas: (aakhri jawab, wajah):
    "ok" | "limit" | "context_full" | "timeout" | "not_sent" | "uncertain". Paigham na jaye to jawab ka intezar nahi,
    aur agla hissa bhi nahi."""
    rid = secrets.token_hex(3)
    messages = _messages(parts, rid, fresh_chat)
    answer, why, sent = None, "ok", []
    for i, (text, marker) in enumerate(messages, 1):
        ui_server.state("thinking", f"ChatGPT: hissa {i}/{len(messages)} bhej raha hoon…")
        try:
            _send_part(target, text, marker)
        except _NotSent as e:
            return None, e.args[0]
        sent.append(text)
        ui_server.state("thinking", f"ChatGPT: hissa {i}/{len(messages)} ka jawab ka intezar…")
        answer, why = _wait_answer(target, marker, sent)
        if why != "ok":
            return answer, why
    return answer, why


def _new_chat_by_user(old: _Target) -> _Target:
    """Fix 2: chat bhar gayi. Relay khud address bar / navigation se nayi chat NAHI kholta. Aap ChatGPT ka apna
    "New chat" button dabate hain; phir relay nayi chat dhoondh kar pakka karta hai: chatgpt.com, purani chat se ALAG
    id (ya abhi id ke baghair nayi chat), aur purani chat project mein thi to WAHI project. Phir bhi agla hissa sirf aap
    ki saaf "haan" ke baad (purani chat ka khulasa saath gaya ho, iski zamanat nahi). Kuch pakka na ho: ruk jao."""
    speak("ChatGPT ki is chat ki context limit poori ho gayi hai. ChatGPT ka apna New chat button khud dabayein. Box "
          "mein pada text bhi khud mita dein.")
    if not confirm("Kya aap ne ChatGPT ka New chat button daba kar nayi chat khol li hai?"):
        raise _Stopped("Theek hai, ruk gaya. Nayi chat khol kar dobara kahein.")
    project = _PROJECT_URL.match(old.url)
    fresh = []
    for t in _candidates():
        if t.chat_id and t.chat_id == old.chat_id:
            continue  # wahi purani chat
        if project and not t.url.startswith(f"https://chatgpt.com/g/{project.group(1)}/"):
            continue  # doosra project / project se bahar: destination pakka nahi
        fresh.append(t)
    if not fresh:
        raise _Stopped("Nayi chat pakki nahi ho saki (alag chat ya wahi project nahi mila), is liye kuch nahi bheja.")
    for t in fresh:
        if _focus(t.hwnd) and confirm(f"Nayi chat mili: {t.label()}. Purani chat ka khulasa saath gaya ho, iski zamanat "
                                      f"nahi. Report shuru se isi nayi chat mein bhejun?", sensitive=True):
            print(f"(Relay: nayi chat {t.chat_id[-6:] if t.chat_id else '(id abhi nahi)'}, purani "
                  f"{old.chat_id[-6:] if old.chat_id else '-'})")
            return t
    raise _Stopped("Nayi chat mein bhejne ki ijazat nahi mili, is liye kuch nahi bheja.")


# ----------------------------------------------------------------- report aur state
def _load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(**values):
    try:
        RELAY_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
        tmp.write_text(json.dumps(_load_state() | values), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except OSError:
        pass


def _read_report():
    """(text, minute pehle likhi) ya (None, wajah)."""
    try:
        text = REPORT_FILE.read_text(encoding="utf-8").strip()
        age = (time.time() - REPORT_FILE.stat().st_mtime) / 60
    except FileNotFoundError:
        return None, "nahi"
    except (OSError, UnicodeDecodeError):
        return None, "parh nahi saka"
    if not text:
        return None, "khaali"
    if len(text) > MAX_REPORT:
        return None, "bohat lambi"
    return text, age


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _review():
    """R-M1/R-M2: preview + jaanch + aap ka faisla. Wapas: (bhejne wala text, asal report ka hash) ya None (mana /
    masla; paigham bola ja chuka). Jaanch fail: None (fail-closed)."""
    report, age = _read_report()
    if report is None:
        speak({"nahi": "Abhi koi report tayyar nahi. Claude Code report likhega to bhej sakunga.",
               "khaali": "Report ki file khaali hai.",
               "bohat lambi": "Report bohat lambi hai, is liye nahi bheji.",
               }.get(age, "Report ki file parh nahi saka."))
        return None
    try:
        findings = _scan(report)
        masked = _mask(report, findings)
        summary = _findings_summary(report, findings)
    except Exception as e:  # noqa: BLE001 (jaanch hi na ho saki: kuch nahi bhejna)
        print(f"(Relay: privacy jaanch nahi ho saki: {type(e).__name__})")
        speak("Report ki privacy jaanch nahi ho saki, is liye nahi bheji.")
        return None
    parts = _parts(report)
    head = f"ChatGPT (OpenAI) ko jane wali report: {len(report)} harf, {len(parts)} hisse."
    if findings:
        head += (f"\n\nDhyan dein: {len(findings)} mumkin niji ya secret cheezein mili (neeche preview mein chhupa di "
                 f"hain):\n{summary}")
    preview = f"{head}\n\n----- PREVIEW -----\n\n{masked}"
    ui_server.message("hz", preview)
    print_private(f"\n(Relay preview)\n{preview}", f"(Relay preview: {len(report)} harf, {len(findings)} mumkin "
                                                    f"niji cheezein)")
    notes = []
    if _load_state().get("last_sent") == _digest(report):
        notes.append("Ye report pehle bhi bheji ja chuki hai.")
    if age > STALE_MINUTES:
        notes.append(f"Ye report {int(age // 60)} ghante purani hai.")
    lead = " ".join(notes + [f"Report ki poori preview interface mein hai, {len(parts)} hisse, ChatGPT ko jayegi."])
    if not findings:
        if not confirm(f"{lead} Bhejun?"):
            speak("Theek hai, report nahi bheji.")
            return None
        return report, _digest(report)
    if confirm(f"{lead} Is mein {len(findings)} mumkin niji ya secret cheezein mili hain, list interface mein hai. "
               f"Asal report, bina chhupaye, bhejun?", sensitive=True):
        return report, _digest(report)
    if confirm("Mili hui cheezein chhupa kar, yani preview wala version, bhejun?", sensitive=True):
        return masked, _digest(report)
    speak("Theek hai, report nahi bheji. Report theek kar ke dobara kahein.")
    return None


# ----------------------------------------------------------------- asal kaam
def relay_send():
    """Report ChatGPT ko, aur ChatGPT ka agla prompt wapas (preview, chat chunna aur har qadam par tasdeeq ke saath)."""
    if not _lock.acquire(blocking=False):
        speak("Relay pehle hi chal raha hai.")
        return
    _stop.clear()
    saved = _clipboard_snapshot()
    keep_prompt = False
    try:
        target = None
        for _round in range(MAX_PREVIEW_ROUNDS):
            reviewed = _review()
            if reviewed is None:
                return
            to_send, digest = reviewed
            if target is None:
                ui_server.state("thinking", "ChatGPT ki chat dhoond raha hoon…")
                target = _choose_target()
            current, _age = _read_report()  # preview ke baad report badli? purani "haan" bekaar
            if current is not None and _digest(current) == digest:
                break
            ui_server.message("sys", "Report preview ke baad badal gayi, nayi preview dikha raha hoon.")
            speak("Report preview ke baad badal gayi. Nayi preview dekh kar dobara bataiye.")
        else:
            raise _Stopped("Report baar baar badal rahi hai, is liye ruk gaya. Thori der baad dobara kahein.")
        parts = _parts(to_send)
        answer, why = _send_all(target, parts, fresh_chat=False)
        if why == "context_unverified":
            # Banner jaisa jumla box ke qareeb, lekin element ki tasdeeq nahi: pakka daawa nahi, aap ki aankh faisla kare
            print("(Relay: chat bhar jane ka nishan pakka nahi)")
            speak("ChatGPT par chat bhar jane jaisa paigham lag raha hai, lekin main pakka nahi kar saka. Bhejna rok diya "
                  "hai.")
            if confirm("Kya ChatGPT ki screen par Context window full wala banner, New chat button ke saath, waqai dikh "
                       "raha hai?"):
                why = "context_full"
            else:
                raise _Stopped("Theek hai, ruk gaya. ChatGPT ki chat khud dekh lein.")
        if why in ("context_full", "limit"):
            print(f"(Relay: chat ki had ({why}))")
            target = _new_chat_by_user(target)
            answer, why = _send_all(target, parts, fresh_chat=True)
        if why != "ok":
            print(f"(Relay: ruka ({why}))")
            raise _Stopped({
                "not_sent": "Paigham send nahi hua. Mumkin hai chat ki context limit poori ho. Maine dobara nahi bheja; "
                            "box mein text pada ho to khud dekh lein.",
                "uncertain": "Paigham bheja gaya ya nahi, is ki tasdeeq nahi ho saki. Relay ne mazeed kuch nahi bheja.",
                "context_full": "Nayi chat bhi bhar gayi lagti hai, is liye ruk gaya. ChatGPT khud dekh lein.",
                "context_unverified": "Nayi chat mein bhi chat bhar jane jaisa paigham lag raha hai, pakka nahi. Is liye "
                                      "ruk gaya. ChatGPT khud dekh lein.",
                "limit": "ChatGPT ki limit lagti hai, is liye ruk gaya. ChatGPT khud dekh lein.",
                "timeout": "ChatGPT se kaafi der jawab nahi aaya, is liye ruk gaya. ChatGPT ki chat khud dekh lein.",
            }.get(why, "Relay ruk gaya. ChatGPT ki chat khud dekh lein."))
        _save_state(last_sent=digest)
        print(f"(Relay: report bheji, ChatGPT ka jawab {len(answer)} harf)")
        ui_server.message("hz", "ChatGPT ka agla prompt:\n\n" + answer)
        code = _vscode()
        if code:
            _focus(code)
        if not confirm("ChatGPT ka agla prompt aa gaya hai, interface mein dekh lein. Claude Code ke liye clipboard par "
                       "rakh dun?"):
            speak("Theek hai, prompt sirf interface mein hai.")
            return
        pyperclip.copy(answer)
        keep_prompt = True
        if code:
            _focus(code)
        speak("Prompt clipboard par hai. Claude ke box mein Control V dabayein, parh kar Enter khud dabayein.")
    except _Stopped as e:
        if e.args and e.args[0]:
            speak(e.args[0])
    except pyautogui.FailSafeException:
        speak("Mouse kone mein gaya, is liye relay foran rok diya.")
    except Exception as e:  # noqa: BLE001
        print(f"(Relay mein masla: {type(e).__name__})")
        speak("Relay mein masla aa gaya, is liye ruk gaya.")
    finally:
        if not keep_prompt and saved is not None:
            _clipboard_restore(saved)
        _stop.clear()
        _lock.release()
