"""Huzaifa ka interface (huzaifa/ui/index.html) aur us ka chhota local server.

Server SIRF is laptop par (127.0.0.1) sunta hai aur har session ka naya khufiya token hota hai. Page ko Huzaifa ki
haalat aur baatein Server-Sent Events (/events) se jati hain; page se likhi command (/command) aur mic on/off,
roko (/control) aate hain. Hifazat:
- token ke baghair kuch nahi milta (page, events, command, control);
- Host header sirf 127.0.0.1:<port> / localhost:<port> (DNS rebinding se bachao);
- POST par Origin bilkul isi server ka ho aur Content-Type application/json ho (koi website "simple request" se
  command na bhej sake; CORS headers kabhi nahi diye jate);
- koi request log nahi hoti, aur URL (token samet) console/log mein nahi likha jata.

Baatein (jo console par bhi dikhti hain) sirf memory mein, aakhri MAX_HISTORY; kisi file mein nahi.
Import par koi kaam nahi: server sirf start() bulane par chalta hai. Dependency: sirf standard library aur config.
Ye module kisi doosre Huzaifa module ko import nahi karta (tts/speech/jarvis isay import karte hain).
"""

import json
import os
import queue
import secrets
import shutil
import socketserver
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from huzaifa.config import CONFIG

UI_FILE = Path(__file__).resolve().parent / "ui" / "index.html"
MAX_HISTORY = 80          # nayi/dobara khuli page ko itni aakhri baatein
MAX_COMMAND_CHARS = 500   # page se aane wali command ki had
MAX_BODY_BYTES = 4096
MAX_MEMORY_BODY = 65536   # /memory: ek saath bohat si baatein (paste)

_token = secrets.token_urlsafe(24)
_lock = threading.Lock()
_clients = []                                   # har khuli page ki apni queue
_history = []                                   # aakhri baatein
_last_state = {"type": "state", "state": "idle", "caption": ""}
_info = {"type": "info"}
_server = None
_stop_handler = None
_memory_handler = None
_unmute_guard = None  # STT P-1: mic on karne se pehle ijazat (jarvis.main speech.voice_allowed deta hai); None = nahi

commands = queue.Queue()        # page se aayi likhi commands: main loop parhta hai
mic_muted = threading.Event()   # page se mic band: main loop sunna rok deta hai


def enabled() -> bool:
    return _server is not None


def publish(event: dict):
    """Khuli page(s) ko event bhejo. Interface band ho to kuch nahi (sasta)."""
    if _server is None:
        return
    with _lock:
        kind = event.get("type")
        if kind == "state":
            _last_state["state"] = event.get("state", "idle")
            if "caption" in event:
                _last_state["caption"] = event["caption"]
        elif kind == "message":
            _history.append(event)
            del _history[:-MAX_HISTORY]
        elif kind == "info":
            _info.update({k: v for k, v in event.items() if k != "type"})
        for q in list(_clients):
            try:
                q.put_nowait(event)
            except queue.Full:  # page atki hui hai: purani baat chhor do, Huzaifa na ruke
                pass


def state(name: str, caption: str = None):
    """Haalat badlo: idle, listening, thinking, speaking, muted, offline. Wohi haalat dobara ho (aur caption na
    ho) to kuch nahi bhejta, taake har 2 second wala sunna spam na kare."""
    if _server is None:
        return
    if caption is None and _last_state.get("state") == name:
        return
    event = {"type": "state", "state": name}
    if caption is not None:
        event["caption"] = str(caption)
    publish(event)


def _plain(value, depth=0):
    """Card ke liye sirf saada data (text, number, True/False, list, dict): koi aur cheez nahi, had mein."""
    if depth > 3:
        return None
    if isinstance(value, bool) or isinstance(value, (int, float)) or value is None:
        return value
    if isinstance(value, str):
        return value[:200]
    if isinstance(value, (list, tuple)):
        return [_plain(v, depth + 1) for v in value[:12]]
    if isinstance(value, dict):
        return {str(k)[:40]: _plain(v, depth + 1) for k, v in list(value.items())[:40]}
    return None


def message(who: str, text, links=None, card=None):
    """who: "me" (aap), "hz" (Huzaifa), "sys" (maloomat). links: [{"title", "url"}] (sirf http/https; page bhi
    dobara jaanchti hai). card: {"kind": "weather", ...} jaisa saada data; page usay khaas dabbe mein dikhata hai
    (sab textContent se, koi HTML nahi). text hamesha saath jata hai (card na samajhne wala page bhi kuch dikhaye)."""
    event = {"type": "message", "who": who, "text": str(text)}
    clean = [{"title": str(x.get("title") or x.get("url"))[:120], "url": x["url"]} for x in (links or [])[:8]
             if isinstance(x, dict) and isinstance(x.get("url"), str) and x["url"].startswith(("https://", "http://"))]
    if clean:
        event["links"] = clean
    if isinstance(card, dict) and isinstance(card.get("kind"), str):
        event["card"] = _plain(card)
    publish(event)


def info(**values):
    publish({"type": "info", **values})


def next_command():
    """Page se aayi agli likhi command, ya None (intezar nahi)."""
    try:
        return commands.get_nowait()
    except queue.Empty:
        return None


def set_stop_handler(handler):
    """ROKO button par chalne wala function (jaise tts.stop_speaking). Is module ko tts import nahi karna parta."""
    global _stop_handler
    _stop_handler = handler


def set_unmute_guard(guard):
    """STT P-1: mic button "on" karne par ye function (True = ijazat) poocha jata hai. Is module ko speech import nahi
    karna parta (dependency neeche ki taraf hi). Set na ho, ghalti de ya False de: mic band hi rehta hai."""
    global _unmute_guard
    _unmute_guard = guard


def set_memory_handler(handler):
    """Yaaddasht mein ek saath kai baatein (list of str) jorne wala function, jo jori gayi ginti lautaye.
    Is module ko memory import nahi karna parta (dependency neeche ki taraf hi rahe)."""
    global _memory_handler
    _memory_handler = handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # Windows par SO_REUSEADDR doosre program ko isi port par baithne deta hai

    def server_bind(self):
        # HTTPServer.server_bind socket.getfqdn() se naam dhoondta hai, jo kuch PCs par kai second leta hai.
        # Hamein naam ki zaroorat nahi: seedha bind (tez shuruaat).
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class _Handler(BaseHTTPRequestHandler):
    server_version = "Huzaifa"
    sys_version = ""

    def log_message(self, *args):  # koi request log nahi (token aur baatein console/log mein na jayen)
        pass

    def _port(self) -> int:
        return self.server.server_address[1]

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in (f"127.0.0.1:{self._port()}", f"localhost:{self._port()}")

    def _send(self, code: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        token = (parse_qs(url.query).get("t") or [""])[0]
        if not self._host_ok() or not secrets.compare_digest(token, _token):
            return self._send(403, b"Forbidden")
        if url.path == "/":
            try:
                body = UI_FILE.read_bytes()
            except OSError:
                return self._send(500, b"Interface ki file nahi mili")
            return self._send(200, body, "text/html; charset=utf-8", {
                "Content-Security-Policy": ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                            "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
                                            "form-action 'none'; frame-ancestors 'none'"),
                "X-Frame-Options": "DENY",
            })
        if url.path == "/events":
            return self._events()
        return self._send(404, b"Not found")

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        q = queue.Queue(maxsize=200)
        with _lock:
            snapshot = [{"type": "reset"}, dict(_info), dict(_last_state), *_history]
            _clients.append(q)
        try:
            for event in snapshot:
                self._sse(event)
            while _server is not None:
                try:
                    event = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")  # connection zinda rakho
                    self.wfile.flush()
                    continue
                self._sse(event)
        except OSError:  # page band ho gayi (BrokenPipe/ConnectionReset/Aborted sab OSError hain)
            pass
        finally:
            with _lock:
                if q in _clients:
                    _clients.remove(q)

    def _sse(self, event: dict):
        self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8"))
        self.wfile.flush()

    def do_POST(self):
        port = self._port()
        if not self._host_ok():
            return self._send(403, b"Forbidden")
        if self.headers.get("Origin") not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            return self._send(403, b"Forbidden")
        if not secrets.compare_digest(self.headers.get("X-Huzaifa-Token", ""), _token):
            return self._send(403, b"Forbidden")
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            return self._send(415, b"JSON chahiye")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400, b"Bad request")
        path = urlparse(self.path).path
        if length < 0 or length > (MAX_MEMORY_BODY if path == "/memory" else MAX_BODY_BYTES):
            return self._send(413, b"Bohat bara")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:  # json.JSONDecodeError bhi ValueError hai
            return self._send(400, b"Bad request")
        if path == "/memory":
            facts = body.get("facts")
            handler = _memory_handler
            if not isinstance(facts, list) or handler is None:
                return self._send(400, b"Bad request")
            try:
                added = int(handler([f for f in facts[:500] if isinstance(f, str)]))
            except Exception:
                return self._send(500, b"Yaaddasht mein likh nahi saka")
            return self._send(200, json.dumps({"added": added}).encode(), "application/json")
        if path == "/command":
            text = body.get("text")
            text = text.strip()[:MAX_COMMAND_CHARS] if isinstance(text, str) else ""
            if text:
                commands.put(text)
            return self._send(204)
        if path == "/control":
            action = body.get("action")
            if action == "mute":
                mic_muted.set()
                info(mic=False)
                state("muted", "")
            elif action == "unmute":
                guard = _unmute_guard
                try:
                    allowed = bool(guard()) if guard else False  # fail-closed: guard nahi / ghalti = band
                except Exception:
                    allowed = False
                if allowed:
                    mic_muted.clear()
                    info(mic=True)
                    state("idle", "")
                else:  # STT P-1: awaaz ki ijazat nahi (rajamandi / local wake word / contacts / lock)
                    mic_muted.set()
                    info(mic=False)
                    state("muted", "")
                    message("sys", "Mic band hai. Chalane ke liye neeche likhein: mic on karo.")
            elif action == "stop":
                handler = _stop_handler
                if handler:
                    try:
                        handler()
                    except Exception:
                        pass
            else:
                return self._send(400, b"Anjaan control")
            return self._send(204)
        return self._send(404, b"Not found")


def _edge_path():
    """Microsoft Edge (app-window ke liye). Na mile to None (phir aam browser)."""
    found = shutil.which("msedge")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if p.is_file():
                return str(p)
    return None


def _open_window(url: str):
    edge = _edge_path()
    try:
        if edge:  # Edge ki saaf app-window (address bar ke baghair); shell ke baghair, list ki shakal mein
            subprocess.Popen([edge, f"--app={url}", "--window-size=1280,800"])
            return
    except OSError:
        pass
    webbrowser.open(url)


def start(open_window: bool = True):
    """Server chalao aur (chahen to) interface ki window kholo. Pehle se chal raha ho, config mein band ho
    (ui_enabled: false) ya shuru na ho sake to None. Kamyabi par URL (token samet; ise kahin print na karein)."""
    global _server
    if _server is not None or not CONFIG.get("ui_enabled", True):
        return None
    if not UI_FILE.is_file():
        print("(Interface ki file nahi mili, sirf console chalega)")
        return None
    port = CONFIG.get("ui_port", 0)
    port = port if isinstance(port, int) and not isinstance(port, bool) and 0 <= port <= 65535 else 0
    try:
        server = _Server(("127.0.0.1", port), _Handler)
    except OSError as e:
        print(f"(Interface ka server shuru nahi hua, sirf console chalega: {e})")
        return None
    _server = server
    threading.Thread(target=server.serve_forever, daemon=True, name="huzaifa-ui").start()
    url = f"http://127.0.0.1:{server.server_address[1]}/?t={_token}"
    if open_window:
        _open_window(url)
    print("(Interface khul gaya. Window band ho jaye to Huzaifa console se chalta rahega.)")
    return url
