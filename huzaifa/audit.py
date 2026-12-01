"""Hifazati audit log (Batch C, 2026-11-30): sensitive kaamon ka SIRF zaroori metadata.

Har line ek JSON object, bilkul in 5 fields ke saath (koi aur field kabhi nahi):
  {"timestamp": "2026-11-30T14:05:09", "operation_id": "3f9a0c12b4de", "action": "git_push",
   "risk": "unset", "result": "started"}
- timestamp: laptop ka local waqt, second tak.
- operation_id: cancel.operation() ka random 12 hex ID (kisi command / naam se nahi bana).
- action: Registry ka naam (sirf chhote harf aur _); is ke ilawa kuch ho to "unknown".
- risk: Registry ke Tool.risk ki value (sirf metadata, enforce nahi hota). Abhi sab tools par None hai, is liye
  "unset"; andaza laga kar koi darja nahi diya jata. Registry na mile to "unknown".
- result: started / success / failed / cancelled / unknown (Completion Pass: aakhri qadam hua lekin asal nateeja
  pakka nahi, jaise WhatsApp ka Enter, call ka button, paste, ya woh kaam jo apna nateeja batata hi nahi: relay).
  Har "started" ke baad (kaam khatam hone par) bilkul ek terminal line; "success" sirf jab code ne kamyabi pakki ki.

KABHI record nahi hota: aap ki command ya message, Huzaifa ka jawab, contact ke naam / numbers, email, CNIC, pata,
file ka text ya path, password / token / key / secret, clipboard, screenshot, Gemini / Ollama ke prompt ya jawab.
Function sirf (operation_id, action, result) leta hai; text dene ka koi raasta hi nahi.

Kaun se kaam: Registry ke woh tools jin mein haan/nahi hai (confirm NONE nahi: WhatsApp message/call, power, contacts,
type_text, push, deploy, build, ask, screen, relay...), aur saath mein neeche wali purani list (union: Registry mein
koi farq ho to bhi koi kaam audit se chupchap nahi nikalta).

Jagah: %LOCALAPPDATA%\\Huzaifa\\audit\\audit.jsonl (project se bahar: GitHub par kabhi nahi; Windows par sirf aap ke
user ka folder). 2 MB se bari ho to naam badal kar (audit-<waqt>.jsonl) nayi file; purani kabhi delete nahi hoti.

Hifazat: log likhne mein koi bhi ghalti (disk, ijazat, Registry) chupchap nigal li jati hai: asal kaam ka rawaiya
kabhi nahi badalta, aur log na likh sakna kabhi "success" nahi banta. Console par sirf ek dafa chhoti si warning.
Dependency: standard library; Registry sirf function ke andar (lazy, try mein). Import par koi kaam nahi.
"""

import datetime
import json
import os
import re
import threading
from pathlib import Path

AUDIT_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Huzaifa" / "audit"
AUDIT_FILE = AUDIT_DIR / "audit.jsonl"
MAX_BYTES = 2_000_000
RESULTS = ("started", "success", "failed", "cancelled", "unknown")

# Registry (Batch C ke waqt) mein confirm != NONE wale 18 tools. Registry se bhi banti hai; dono ka union.
_LEGACY_AUDITED = frozenset({
    "whatsapp_message", "whatsapp_call", "open_app", "open_website", "ask", "power", "close_app", "git_push",
    "deploy", "relay", "screen_ask", "screen_task", "forget", "build", "coding_task", "type_text", "save_contact",
    "delete_contact",
})
_NAME = re.compile(r"^[a-z_]{1,40}$")
_OP_ID = re.compile(r"^[0-9a-f]{12}$")
_lock = threading.Lock()
_cache = {"audited": None}
_warned = {"done": False}


def _registry():
    try:
        from huzaifa.agent.tool_specs import REGISTRY
        return REGISTRY
    except Exception:  # noqa: BLE001
        return None


def audited_actions() -> frozenset:
    """Registry (confirm NONE nahi) + purani list ka union. Ek dafa ban kar yaad."""
    if _cache["audited"] is None:
        names = set(_LEGACY_AUDITED)
        reg = _registry()
        if reg is not None:
            try:
                from huzaifa.agent.registry import Confirm
                names |= {n for n in reg.names() if reg.get(n).confirm is not Confirm.NONE}
            except Exception:  # noqa: BLE001
                pass
        _cache["audited"] = frozenset(names)
    return _cache["audited"]


def _risk(action: str) -> str:
    reg = _registry()
    if reg is None:
        return "unknown"
    try:
        tool = reg.get(action)
        if tool is None:
            return "unknown"
        return tool.risk.value if tool.risk is not None else "unset"
    except Exception:  # noqa: BLE001
        return "unknown"


def _rotate_if_big():
    try:
        if AUDIT_FILE.stat().st_size < MAX_BYTES:
            return
    except OSError:
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    os.replace(AUDIT_FILE, AUDIT_DIR / f"audit-{stamp}.jsonl")  # naya naam, purana data mehfooz


def record(op_id: str, action: str, result: str) -> bool:
    """Ek line likho (sirf audit wale kaam). True = likh di. Kabhi exception nahi."""
    try:
        if not isinstance(action, str) or action not in audited_actions() or result not in RESULTS:
            return False
        entry = {
            "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
            "operation_id": op_id if isinstance(op_id, str) and _OP_ID.match(op_id) else "unknown",
            "action": action if _NAME.match(action) else "unknown",
            "risk": _risk(action),
            "result": result,
        }
        line = json.dumps(entry, ensure_ascii=True) + "\n"
        with _lock:
            AUDIT_DIR.mkdir(parents=True, exist_ok=True)
            _rotate_if_big()
            with open(AUDIT_FILE, "a", encoding="utf-8") as fh:
                fh.write(line)
        return True
    except Exception as e:  # noqa: BLE001  (log na likha jaye to bhi kaam wese hi)
        if not _warned["done"]:
            _warned["done"] = True
            print(f"(Audit log likha nahi ja saka: {type(e).__name__}. Kaam par koi asar nahi.)")
        return False


def start(token) -> bool:
    """Kaam shuru: "started"."""
    return record(getattr(token, "op_id", ""), getattr(token, "action", ""), "started")


def finish(token, failed: bool = False) -> bool:
    """Kaam khatam: hamesha ek terminal line. Exception = "failed" (ROKO saath ho tab bhi: asal ghalti nahi chhupti).
    Warna kaam ka apna nateeja (cancel.reports / classify). Kaam ne nateeja bataya hi nahi (relay: us ka code is batch
    mein nahi chhua) to "unknown": andaze se na "success", na "cancelled" (relay bhejne ke BAAD bhi haan/nahi poochta
    hai, is liye "nahi" se cancelled samajhna ghalat hota)."""
    if failed:
        result = "failed"
    else:
        result = getattr(token, "outcome", None) or "unknown"
    return record(getattr(token, "op_id", ""), getattr(token, "action", ""), result)
