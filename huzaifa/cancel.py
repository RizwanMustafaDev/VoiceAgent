"""Markazi ROKO (Batch C, 2026-11-30): har chalte kaam ka apna CancelToken.

Lifecycle (ownership):
- run() har manzoor kaam ko `with operation(action) as token:` mein chalata hai. Us thread par pehle se koi kaam na
  chal raha ho to NAYA token banta hai (naya Event, naya operation ID) aur wohi thread us ka maalik hai. Kaam ke andar
  wahi thread doobara operation() kahe (routine ke qadam, deploy ke andar git_push) to naya token nahi: wahi token
  (shareek, maalik nahi). Maalik ka `with` khatam = token active list se hat jata hai.
- ROKO (interface) -> cancel_all(): us waqt jo tokens active hain, sirf unhein "ruko" ka signal. Koi kaam na chal raha
  ho to signal kahin jama NAHI hota: purana ROKO agle kaam ko kabhi nahi rokta.
- Har thread ka apna token (dict thread-id -> token): ek thread ka kaam doosre thread ke token ko nahi chhoota. ROKO ka
  matlab "sab roko", is liye cancel_all() sab active tokens ko signal deta hai.
- Kaam ROKO ko sirf apne checkpoints par dekhta hai (cancelled() / wait_for()). Koi thread ya subprocess zabardasti
  nahi maara jata: jo cheez beech mein rokna mehfooz nahi (git commit/push, server scripts) woh poori hoti hai, aur agla
  qadam shuru nahi hota.

Nateeja (audit ke liye), reports(action) decorator, is TARTEEB se (deterministic; Completion Pass):
  1. kaam True lautaye                       -> "success"  (asal kamyabi code ne pakki ki: return code, file likhi...)
  2. kaam UNKNOWN lautaye                    -> "unknown"  (aakhri qadam hua, lekin nateeja pakka nahi: Enter / click
                                                            / paste / nayi window, jis ki tasdeeq code nahi karta)
  3. kisi checkpoint ne waqai kaam roka      -> "cancelled" (mark_stopped(): ROKO / FAILSAFE par rukne wali jagah)
  4. aakhri haan/nahi ka jawab "haan" nahi   -> "cancelled" (aap ne mana kiya / jawab nahi aaya)
  5. baaqi sab                               -> "failed"
  Exception run() mein hamesha "failed". Sirf ROKO dabne se nateeja "cancelled" NAHI banta: ROKO dabaya ho lekin kaam
  kisi asal ghalti se ruka (koi checkpoint nahi chala) to "failed" hi rehta hai (asal ghalti chhupti nahi).
Nateeja sirf usi token par likha jata hai jis ka action wahi ho (nested git_push deploy ka nateeja nahi badalta,
lekin us ka mark_stopped() token par rehta hai: push ROKO se ruka to deploy bhi "cancelled").

Is module mein koi text, command ya niji baat nahi rakhi jati: sirf action ka naam aur ek random ID.
Dependency: sirf standard library (koi huzaifa import nahi), is liye circular import mumkin nahi. Import par koi kaam
nahi.
"""

import functools
import secrets
import threading
import time
from contextlib import contextmanager

UNKNOWN = "unknown"  # kaam ye lautaye: aakhri qadam hua magar asal nateeja pakka nahi
RESULTS = ("success", "failed", "cancelled", UNKNOWN)


class CancelToken:
    """Ek kaam (operation) ka ROKO signal + nateeja. Banata sirf operation() hai."""

    def __init__(self, action: str, op_id: str):
        self.action = action if isinstance(action, str) else ""
        self.op_id = op_id
        self.owner = threading.get_ident()
        self.outcome = None        # RESULTS mein se ek (reports() likhta hai), warna None
        self.declined = False      # aakhri haan/nahi ka jawab "haan" nahi tha (confirm likhta hai)
        self.stopped = False       # kisi checkpoint ne ROKO / FAILSAFE par waqai kaam roka (mark_stopped)
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    def mark_stopped(self):
        self.stopped = True

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, seconds: float) -> bool:
        """Itni der ruko, ROKO aate hi foran wapas. True = ROKO aa gaya."""
        return self._event.wait(max(0.0, float(seconds)))

    def note_answer(self, yes: bool):
        self.declined = not yes

    def report(self, action: str, result: str):
        if action == self.action and result in RESULTS:
            self.outcome = result


class _IdleToken:
    """Koi kaam na chal raha ho (ya kisi aur thread par) to: kabhi ROKA hua nahi, koi nateeja nahi likhta."""
    action, op_id, outcome, declined, stopped, cancelled = "", "", None, False, False, False

    def cancel(self):
        pass

    def mark_stopped(self):
        pass

    def wait(self, seconds: float) -> bool:
        time.sleep(max(0.0, float(seconds)))
        return False

    def note_answer(self, yes: bool):
        pass

    def report(self, action: str, result: str):
        pass


_IDLE = _IdleToken()
_lock = threading.Lock()
_active = {}  # thread-id -> us thread ka maalik token


def _new_id() -> str:
    return secrets.token_hex(6)  # 12 hex harf, random: kisi command / waqt se nahi bana


@contextmanager
def operation(action: str):
    """Kaam ka token. Isi thread par pehle se token ho to wohi (shareek); warna naya (maalik), jo `with` khatam
    hote hi hat jata hai."""
    me = threading.get_ident()
    with _lock:
        token = _active.get(me)
        owner = token is None
        if owner:
            token = CancelToken(action, _new_id())
            _active[me] = token
    try:
        yield token
    finally:
        if owner:
            with _lock:
                if _active.get(me) is token:
                    del _active[me]


def current():
    """Is thread ka chalta token, ya _IDLE (koi kaam nahi: kabhi ROKA hua nahi)."""
    with _lock:
        return _active.get(threading.get_ident()) or _IDLE


def cancelled() -> bool:
    """Is thread ke chalte kaam par ROKO aa chuka hai?"""
    return current().cancelled


def cancel_all() -> int:
    """Interface ka ROKO: abhi chalte sab kaamon ko signal. Kabhi exception nahi. Wapas: kitne kaam."""
    try:
        with _lock:
            tokens = list(_active.values())
        for token in tokens:
            token.cancel()
        return len(tokens)
    except Exception:  # noqa: BLE001  (ROKO ke baaqi qadam har haal mein chalein)
        return 0


def report(action: str, result: str):
    current().report(action, result)


def mark_stopped():
    """Checkpoint ne ROKO / FAILSAFE par kaam roka: isi thread ke chalte token par nishan (audit: "cancelled")."""
    current().mark_stopped()


def wait_for(worker: threading.Thread, timeout: float, poll: float = 0.2) -> bool:
    """Background thread (network request) ka intezar, har `poll` second ROKO dekhte hue. True = thread khatam.
    False = ROKO ya waqt khatam: thread chhor diya jata hai (daemon; us ka nateeja istemal nahi hota)."""
    token = current()
    end = time.monotonic() + max(0.0, float(timeout))
    while True:
        left = end - time.monotonic()
        worker.join(max(0.0, min(poll, left)))
        if not worker.is_alive():
            return True
        if token.cancelled or time.monotonic() >= end:
            return False


def classify(result, token) -> str:
    """Upar wali tarteeb (1-5). Sirf token.cancelled (ROKO dabna) se kabhi "cancelled" nahi."""
    if result is True:
        return "success"
    if result == UNKNOWN:
        return UNKNOWN
    if token.stopped or token.declined:
        return "cancelled"
    return "failed"


def reports(action: str):
    """Decorator: kaam ka nateeja classify() se token par (sirf jab token isi action ka ho). Kaam ka apna return value
    wese hi wapas (callers ke liye kuch nahi badalta). Exception wese hi bahar jati hai (run() "failed" likhta hai)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            result = fn(*args, **kwargs)
            token = current()
            token.report(action, classify(result, token))
            return result
        return wrapper
    return deco
