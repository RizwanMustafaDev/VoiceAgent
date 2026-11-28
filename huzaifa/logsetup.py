"""Huzaifa ki log file: rotation (2 MB, 3 backups), console + log file (_Tee), aur setup_logging().

Import par koi kaam nahi: log file sirf setup_logging() bulane par khulti hai (jarvis.py mein single-instance
check ke BAAD). redact()/print_private(): log ki privacy ke helpers (kai hisse istemal karte hain); ye module
kisi aur Huzaifa module (tts, jarvis) ko import nahi karta, sirf config.
"""

import sys
import threading
import time
from pathlib import Path

from huzaifa.config import BASE, CONFIG, NAME

# ----------------------------------------------------------------- log file
LOG_FILE = BASE / "logs" / "huzaifa.log"
LOG_MAX_BYTES = 2_000_000  # ek log file zyada se zyada itni (2 MB)
LOG_BACKUPS = 3            # purani logs: huzaifa.1.log (nayi) ... huzaifa.3.log (sab se purani)
LOG_REOPEN_RETRY_SECONDS = 30  # log file na khule to itni der baad hi dobara koshish (har likhai par nahi)


class _LogFile:
    """Log file jo 2 MB hone par khud ghoomti hai (chalte chalte bhi, sirf shuru mein nahi):
    huzaifa.log -> huzaifa.1.log -> huzaifa.2.log -> huzaifa.3.log, sab se purani hat jati hai.
    Is tarah logs zyada se zyada ~8 MB jagah lete hain."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()   # stdout aur stderr dono isi file mein likhte hain
        self.retry_at = LOG_MAX_BYTES
        self.file = None
        self.next_reopen = 0.0         # band file ko dobara kholne ki agli koshish kab
        self.warned = False            # "log band hai" console par bata chuke? (har likhai par nahi)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            self._rotate_files()
        self._open()

    def _open(self):
        self.file = open(self.path, "a", encoding="utf-8")
        self.size = self.path.stat().st_size

    def _ensure_open(self) -> bool:
        """File khuli hai? Band ho to (LOG_REOPEN_RETRY_SECONDS ke baad) dobara kholne ki koshish.
        Kamyab ho to log mein ek aam (bina niji data) line. Lock pakar kar bulayen."""
        if self.file is not None and not self.file.closed:
            return True
        now = time.monotonic()
        if now < self.next_reopen:
            return False
        try:
            self._open()
        except OSError:
            self.file = None
            self.next_reopen = now + LOG_REOPEN_RETRY_SECONDS
            return False
        if self.warned:
            self.warned = False
            self.file.write(time.strftime("[%Y-%m-%d %H:%M:%S] ")
                            + "(Log file dobara chalu hui; beech ki kuch lines shayad chhoot gayi)\n")
        return True

    def _backup(self, i: int) -> Path:
        return self.path.with_name(f"{self.path.stem}.{i}{self.path.suffix}")

    def _rotate_files(self):
        oldest = self._backup(LOG_BACKUPS)
        if oldest.exists():
            oldest.unlink()
        for i in range(LOG_BACKUPS - 1, 0, -1):
            if self._backup(i).exists():
                self._backup(i).replace(self._backup(i + 1))
        self.path.replace(self._backup(1))

    def write(self, text: str):
        """Lock pakar kar bulayen. File band ho aur abhi khul na sake to OSError (_Tee chupchap sambhalta hai)."""
        if not self._ensure_open():
            raise OSError("log file abhi band hai")
        if self.size + len(text) > self.retry_at:
            self.file.close()
            self.file = None  # agar dobara na khule to "band" halat, agli likhai par phir koshish
            try:
                self._rotate_files()
                self.retry_at = LOG_MAX_BYTES
            except OSError:  # file kahin aur khuli ho: thori der baad phir koshish
                self.retry_at = self.size + 200_000
            if not self._ensure_open():
                raise OSError("rotation ke baad log file dobara nahi khuli")
        self.file.write(text)
        self.size += len(text.encode("utf-8"))

    def flush(self):
        if self.file is not None and not self.file.closed:
            self.file.flush()


class _Tee:
    """Console par jo bhi likha jaye, wohi waqt ke sath log file mein bhi."""

    def __init__(self, stream, log: _LogFile):
        self.stream, self.log, self.lock = stream, log, log.lock
        self.at_line_start = True

    def write(self, s):
        self.stream.write(s)
        with self.lock:
            try:
                for part in s.splitlines(keepends=True):
                    if part.strip():
                        if self.at_line_start:
                            self.log.write(time.strftime("[%Y-%m-%d %H:%M:%S] "))
                        self.log.write(part)
                        self.at_line_start = part.endswith("\n")
                    elif not self.at_line_start:  # khaali lines chhor do, line khatam karo
                        self.log.write("\n")
                        self.at_line_start = True
                self.log.flush()
            except Exception:  # disk bhari / file band / koi aur masla: log chhor do, Huzaifa chalta rahe
                self._log_failed()
        return len(s)

    def _log_failed(self):
        """Log mein likhna fail: console par SIRF ek dafa batao (print nahi: lock pehle se pakra hai)."""
        if not self.log.warned:
            self.log.warned = True
            try:
                self.stream.write("\n(Log file mein likhna abhi band hai. Huzaifa chalta rahega; "
                                  "log thori der baad khud dobara koshish karega.)\n")
            except Exception:
                pass

    def flush(self):
        self.stream.flush()

    def console_only(self, s: str):
        """Sirf console par (log file mein nahi): niji baatein jo aap ko samne dikhni chahiyein."""
        self.stream.write(s)

    def log_only(self, line: str):
        with self.lock:
            try:
                if not self.at_line_start:
                    self.log.write("\n")
                self.log.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + line + "\n")
                self.at_line_start = True
                self.log.flush()
            except Exception:
                self._log_failed()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def setup_logging():
    if not CONFIG.get("log_enabled", True):
        return
    try:
        LOG_FILE.parent.mkdir(exist_ok=True)
        log = _LogFile(LOG_FILE)
        with log.lock:
            log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {NAME} shuru ({' '.join(sys.argv[1:]) or 'voice'}) =====\n")
            log.flush()
        sys.stdout = _Tee(sys.stdout, log)
        sys.stderr = _Tee(sys.stderr, log)  # crash ki poori tafseel bhi
    except OSError as e:
        print(f"(Log file nahi ban saki: {e})")


# --- Log mein niji data na jaye (messages, numbers, contacts, type kiya text, boli hui baatein) ---
def redact(value) -> str:
    """Log ke liye: asal cheez ki jagah sirf us ki lambai. Shak ho to yahi istemal karein."""
    text = "" if value is None else str(value)
    return f"[chhupaya: {len(text)} harf]" if text else "[khaali]"


def print_private(console_text: str, log_text: str):
    """Console par poori baat (aap samne dekh saken), log file mein sirf log_text (chhupaya hua).
    Log band ho to sirf console. Log likhne ki ghalti Huzaifa ko nahi rokti (_Tee khud sambhalta hai)."""
    out = sys.stdout
    if isinstance(out, _Tee):
        out.console_only(console_text + "\n")
        out.log_only(log_text)
    else:
        print(console_text)
