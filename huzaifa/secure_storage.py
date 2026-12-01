"""Windows DPAPI secure storage (Batch D, 2026-11-30): yaaddasht, contacts aur reminders ka local-at-rest encryption.

DPAPI: crypt32 ke CryptProtectData / CryptUnprotectData, Windows ke CURRENT USER account ke saath. Flag sirf
CRYPTPROTECT_UI_FORBIDDEN; CRYPTPROTECT_LOCAL_MACHINE (0x4) is file mein kahin istemal nahi hota, is liye koi doosra user
(ya doosra laptop) file nahi khol sakta. Har category ki apni "entropy" (sirf naam: secret nahi), taake ek category ki
file doosri ki jagah rakhne se na khule.
Ye sirf disk par (at rest) hifazat hai: chalte Huzaifa ke andar decrypted data memory mein hota hai (Python ke bytes/str
mitaye nahi ja sakte; sirf DPAPI ke apne buffers zero kar ke LocalFree hote hain).

Encrypted file: %LOCALAPPDATA%\\Huzaifa\\secure\\<category>.dpapi (project se bahar: GitHub par kabhi nahi; Windows par
ye folder sirf aap ke user ka). Format (versioned):
    b"HZSS" | version (1 byte, abhi 1) | category ki lambai (1 byte) | category (ascii) | DPAPI blob
Andar ka data wohi UTF-8 JSON hai jo pehle plaintext file mein tha (schema bilkul wahi).

Mode (har category ka, mode() se; kabhi kisi ghalti ki wajah se nahi badalta):
- "encrypted": (state file theek ho, aur) .dpapi file maujood ho, YA state file mein category migrated likhi ho. Sirf encrypted parha/likha jata
  hai. Purani plaintext file (backup) na parhi jati hai na likhi. DPAPI fail = exception: plaintext par wapas KABHI nahi.
- "plain": dono na hon (abhi migration ki ijazat nahi mili). Purana tareeqa wese hi (pehle jaisi plaintext file).
- "blocked": state file maujood magar kharab / parhi na ja sake (Final Policy: .dpapi file ho ya na ho): haalat wazeh
  nahi, is liye na parhna na likhna (StateError). Kuch overwrite nahi hota. Final Hardening: state ka "version" maujood ho magar int 1 na ho, ya
  is category ke record ka "status" None / "migrated" / "migrating" ke ilawa ho: bhi blocked, .dpapi maujood ho tab
  bhi; aisi state kabhi overwrite / repair nahi hoti.
- "recovery" (Follow-up): state ke mutabiq category encrypted ho chuki hai aur .dpapi file ban chuki thi, lekin ab gum
  hai; YA (Critical fix) state mein adhoori migration ka "migrating" record hai aur .dpapi nahi. Isay khaali data NAHI samjha jata: na parhna na likhna (RecoveryRequired, StateError ki qisam), purani plaintext
  backup khud nahi parhi jati, state file aur backup waise hi. Recovery sirf aap ke kehne par (.dpapi wapas rakhna, ya
  aage koi alag command aap ki ijazat se). Bina data ke migrate hui category (state: has_file=False) ki pehli file abhi
  bani hi nahi: woh "encrypted" (khaali) hai, recovery nahi; pehla kamyab save has_file=True likh deta hai.

Migration (migrate()): SIRF `py jarvis.py --secure-migrate` se, har category ke liye alag likhi "haan" ke baad. Startup par
kabhi khud nahi. Asal plaintext file kabhi delete/overwrite/rename nahi hoti (wohi backup hai). Kisi bhi qadam par masla:
asal file waisi hi, .dpapi file nahi banti.

Logs: is module ke paigham mein sirf category ka naam, file ka naam aur ghalti ki qisam; data / plaintext kabhi nahi.
Koi plaintext temp file nahi banti (encrypted mode ki temp file encrypted hoti hai).
Dependency: sirf standard library (koi huzaifa import nahi), is liye circular import mumkin nahi. Import par koi kaam
nahi (DLL pehli zaroorat par load hoti hai).
"""

import ctypes
import datetime
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

SECURE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Huzaifa" / "secure"
STATE_FILE = SECURE_DIR / "state.json"
CATEGORIES = ("memory", "contacts", "reminders")
MAGIC = b"HZSS"
VERSION = 1
MAX_FILE_BYTES = 20 * 1024 * 1024
_ENTROPY_PREFIX = b"Huzaifa secure storage v1:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01  # koi Windows dialog nahi. LOCAL_MACHINE (0x04) jaan boojh kar kabhi nahi.


# ----------------------------------------------------------------- ghaltiyan (paigham mein kabhi data nahi)
class StorageError(Exception):
    """Secure storage ka masla. str() mein sirf chhoti wajah: kabhi plaintext ya data nahi."""


class Unsupported(StorageError):
    """Windows DPAPI is platform par maujood nahi (plaintext par wapas nahi jate)."""


class DecryptError(StorageError):
    """File khul na saki: kharab hai, ya kisi aur Windows user / laptop ki hai."""


class FormatError(StorageError):
    """File ka format / version / category ghalat."""


class StateError(StorageError):
    """Mode wazeh nahi (state file kharab): hifazat ke liye na parhna na likhna."""


class RecoveryRequired(StateError):
    """Encrypted ho chuki category ki .dpapi file gum: recovery chahiye (khaali data samajh kar save nahi)."""


# ----------------------------------------------------------------- DPAPI (ctypes)
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


_api = {"tried": False, "crypt32": None, "kernel32": None}
_api_lock = threading.Lock()


def _load_api():
    """(crypt32, kernel32). Windows na ho ya DLL na mile: Unsupported (har dafa)."""
    with _api_lock:
        if not _api["tried"]:
            _api["tried"] = True
            if sys.platform == "win32":
                try:
                    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
                    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                    blob_p = ctypes.POINTER(_Blob)
                    for fn in (crypt32.CryptProtectData, crypt32.CryptUnprotectData):
                        fn.argtypes = [blob_p, ctypes.c_void_p, blob_p, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_uint32, blob_p]
                        fn.restype = ctypes.c_int
                    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
                    kernel32.LocalFree.restype = ctypes.c_void_p
                    _api["crypt32"], _api["kernel32"] = crypt32, kernel32
                except (OSError, AttributeError):
                    pass
        if _api["crypt32"] is None:
            raise Unsupported("Windows DPAPI is system par maujood nahi")
        return _api["crypt32"], _api["kernel32"]


def available() -> bool:
    """Is system par DPAPI chal sakta hai?"""
    try:
        _load_api()
        return True
    except Unsupported:
        return False


def _check_category(category: str):
    if category not in CATEGORIES:
        raise ValueError("anjaan category")


def _dpapi(data: bytes, category: str, decrypt: bool) -> bytes:
    """CryptProtectData / CryptUnprotectData. Input ki unmanaged copy aur DPAPI ka output buffer dono zero kar ke
    chhore jate hain (output LocalFree se)."""
    _check_category(category)
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise StorageError("khaali data")
    crypt32, kernel32 = _load_api()
    src_buf = ctypes.create_string_buffer(bytes(data), len(data))
    ent_bytes = _ENTROPY_PREFIX + category.encode("ascii")
    ent_buf = ctypes.create_string_buffer(ent_bytes, len(ent_bytes))
    src = _Blob(len(data), ctypes.cast(src_buf, ctypes.POINTER(ctypes.c_ubyte)))
    ent = _Blob(len(ent_bytes), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_ubyte)))
    out = _Blob()
    fn = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    try:
        ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out))
        if not ok:
            err = ctypes.get_last_error()
            if decrypt:
                raise DecryptError(f"DPAPI decrypt nahi hua: file kharab hai, ya kisi aur Windows user / laptop ki "
                                   f"(Windows error {err})")
            raise StorageError(f"encrypt nahi ho saka (Windows error {err})")
        out_ptr = ctypes.cast(out.pbData, ctypes.c_void_p)
        try:
            return ctypes.string_at(out_ptr, out.cbData)
        finally:
            if out.cbData:
                ctypes.memset(out_ptr, 0, out.cbData)
            kernel32.LocalFree(out_ptr)
    finally:
        ctypes.memset(src_buf, 0, ctypes.sizeof(src_buf))


def protect(data: bytes, category: str) -> bytes:
    """Current Windows user ke saath encrypt (DPAPI blob)."""
    return _dpapi(data, category, decrypt=False)


def unprotect(blob: bytes, category: str) -> bytes:
    """DPAPI blob decrypt. Kharab / doosre user ki file: DecryptError."""
    return _dpapi(blob, category, decrypt=True)


def encode(category: str, plain: bytes) -> bytes:
    """Poori encrypted file ke bytes (header + blob)."""
    _check_category(category)
    cat = category.encode("ascii")
    return MAGIC + bytes([VERSION, len(cat)]) + cat + protect(plain, category)


def decode(category: str, raw: bytes) -> bytes:
    """Encrypted file ke bytes -> asal UTF-8 JSON bytes. Format / version / category ki jaanch pehle."""
    _check_category(category)
    cat = category.encode("ascii")
    head = len(MAGIC) + 2
    if not isinstance(raw, (bytes, bytearray)) or len(raw) <= head or raw[:len(MAGIC)] != MAGIC:
        raise FormatError("encrypted file ka format nahi pehchana")
    if raw[len(MAGIC)] != VERSION:
        raise FormatError(f"encrypted file ka version {raw[len(MAGIC)]} anjaan hai")
    n = raw[len(MAGIC) + 1]
    if raw[head:head + n] != cat:
        raise FormatError("encrypted file kisi aur category ki hai")
    blob = bytes(raw[head + n:])
    if not blob:
        raise FormatError("encrypted file khaali hai")
    return unprotect(blob, category)


# ----------------------------------------------------------------- state (sirf metadata: koi data nahi)
def encrypted_path(category: str) -> Path:
    _check_category(category)
    return SECURE_DIR / f"{category}.dpapi"


_KNOWN_STATUSES = (None, "migrated", "migrating")  # None = purana (legacy) record bina status ke


def _load_state():
    """("ok", dict) / ("corrupt", {}) / ("unsupported", {}). File na ho: ("ok", {}).
    corrupt: parhi/samjhi na ja saki (JSON ghalat, dict nahi, "encrypted" dict nahi): pehle jaisa.
    unsupported (Final Hardening): "version" maujood magar bilkul int 1 nahi (2+, 0, "1", 1.0, true...): aage ka ya
    ajeeb format, fail-closed. "version" na ho = purani (legacy) state, theek. State file kabhi badli nahi jati."""
    try:
        if not STATE_FILE.exists():
            return "ok", {}
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "corrupt", {}
    if not isinstance(data, dict) or not isinstance(data.get("encrypted", {}), dict):
        return "corrupt", {}
    if "version" in data:
        v = data["version"]
        if isinstance(v, bool) or not isinstance(v, int) or v != 1:
            return "unsupported", {}
    return "ok", data


def _read_state():
    """(theek?, dict). File na ho: (True, {}). Samajh na aaye ya version support na ho: (False, {}) (is liye koi
    likhne wala function aisi state ko kabhi overwrite nahi karta)."""
    kind, data = _load_state()
    return kind == "ok", data


def _unknown_status(meta) -> bool:
    """Record ka status anjaan (None / migrated / migrating ke ilawa)? Sirf dict records (purana rawaiya wahi)."""
    return isinstance(meta, dict) and meta.get("status") not in _KNOWN_STATUSES


def _atomic_write(path: Path, data: bytes):
    """path.tmp mein poora likho + fsync, phir os.replace. Masla: apni temp hata kar exception (purani file waisi)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()  # sirf apni temp file
        except OSError:
            pass
        raise


def _write_state(state: dict):
    _atomic_write(STATE_FILE, json.dumps(state, ensure_ascii=True, indent=1).encode("ascii"))


_state_lock = threading.Lock()  # state.json ka read-modify-write (do threads ki pehli save ek doosre ko na mitaye)


def _expects_file(meta) -> bool:
    """Is migrated category ki .dpapi file ban chuki honi chahiye? (Purani state: plain_missing = abhi nahi.)
    Critical fix: "migrating" (adhoori migration ka record) hamesha True: file na ho to recovery, plain kabhi nahi.
    Samajh na aane wala record (dict nahi) bhi True (mehfooz taraf)."""
    if not isinstance(meta, dict):
        return True
    if meta.get("status") == "migrating":
        return True
    return bool(meta.get("has_file", not meta.get("plain_missing", False)))


def mode(category: str) -> str:
    """"encrypted" / "plain" / "blocked" / "recovery" (upar docstring). Sirf file ki maujoodgi aur state se: kisi
    ghalti se nahi.
    Final Hardening: state ka version support na ho, ya is category ke record ka status anjaan ho: "blocked", .dpapi
    maujood ho tab bhi (anjaan maani ko khaali / normal encrypted kabhi nahi samjha jata).
    Final Policy: state file kharab / parhi na ja sake (JSON ghalat, root ya "encrypted" dict nahi, OSError) to bhi
    "blocked", .dpapi maujood ho tab bhi. .dpapi, state file aur plaintext backup ko chhua nahi jata."""
    kind, state = _load_state()
    if kind != "ok":  # corrupt / unreadable / unsupported: hamesha blocked (.dpapi ho ya na ho)
        return "blocked"
    if _unknown_status(state.get("encrypted", {}).get(category)):
        return "blocked"
    if encrypted_path(category).exists():
        return "encrypted"
    migrated = state.get("encrypted", {})
    if category not in migrated:
        return "plain"
    return "recovery" if _expects_file(migrated[category]) else "encrypted"


def _blocked():
    kind, _ = _load_state()
    why = ("secure storage ki state file kharab hai ya parhi nahi ja saki" if kind == "corrupt" else
           "secure storage ki state file ka version, ya is category ke record ka status, anjaan hai")
    return StateError(f"{why}. Encrypted data mehfooz rakhne ke liye access rok diya gaya: na parha na likha, aur "
                      f".dpapi file, state file aur plaintext backup ko chhua nahi gaya. Manual recovery sirf aap ki "
                      f"alag ijazat se")


def _recovery(category: str):
    ok, state = _read_state()
    entry = state.get("encrypted", {}).get(category) if ok else None
    if isinstance(entry, dict) and entry.get("status") == "migrating":
        # Final Hardening: adhoori migration ke dono imkaan; temp ka naam badalne ki hidayat kabhi nahi.
        return RecoveryRequired(
            f"{category} ki migration adhoori hai (state mein 'migrating' record) aur {category}.dpapi abhi maujood "
            f"nahi. Do soorten ho sakti hain: (1) migration activation se PEHLE ruk gayi: tab {category}.dpapi kabhi "
            f"bani hi nahi, aur asal data purani plaintext backup file mein hai; (2) activation ho chuki thi magar final "
            f"state update nahi hui, aur baad mein {category}.dpapi hat ya gum gayi: tab taaza data usi .dpapi mein "
            f"tha. {category}.dpapi.migrate.tmp (agar ho) adhoori ho sakti hai: us ka naam khud badal kar .dpapi na "
            f"banayein. Plaintext backup ko mehfooz rakhein aur in files mein haath se koi tabdeeli na karein. Hifazat "
            f"ke liye na parha na likha (khaali data save nahi hoga), plaintext backup khud nahi parhi jati; recovery "
            f"sirf aap ki alag ijazat se")
    return RecoveryRequired(
        f"{category} encrypted ho chuka tha lekin us ki encrypted file ({category}.dpapi) maujood nahi. Hifazat ke "
        f"liye na parha na likha (khaali data save nahi hoga), aur purani plaintext backup khud nahi parhi jati. "
        f"Recovery: {category}.dpapi ko %LOCALAPPDATA%\\Huzaifa\\secure mein wapas rakhein; koi aur raasta sirf aap "
        f"ki alag ijazat se")


def _refuse(m: str, category: str):
    """blocked / recovery: StateError (na parhna na likhna)."""
    if m == "blocked":
        raise _blocked()
    if m == "recovery":
        raise _recovery(category)


def _note_file_written(category: str):
    """Bina data ke migrate hui category ki pehli encrypted file ban gayi: state mein has_file=True (taake ab ye file
    gum ho to recovery mode aaye, khaali data nahi). State mein sirf metadata."""
    with _state_lock:
        ok, state = _read_state()
        meta = state.get("encrypted", {}).get(category) if ok else None
        if not isinstance(meta, dict) or _unknown_status(meta) or _expects_file(meta):
            return  # anjaan status ka record kabhi nahi badalta (Final Hardening)
        meta["has_file"] = True
        try:
            _write_state(state)
        except OSError as e:
            _warn_once((category, "has_file"), f"({category}: state file mein 'file ban gayi' nahi likh saka "
                                               f"({type(e).__name__}); encrypted file hi active hai)")


_warned = set()


def _warn_once(key, text: str):
    if key not in _warned:
        _warned.add(key)
        print(text)


def _plain_leftover_note(category: str, plain_path: Path):
    """Encrypted mode mein purani plaintext file (backup) ho to ek dafa batao; migration ke baad badli ho to bhi."""
    try:
        if not plain_path.exists():
            return
        st = plain_path.stat()
        ok, state = _read_state()
        meta = state.get("encrypted", {}).get(category, {}) if ok else {}
        changed = isinstance(meta, dict) and "plain_size" in meta and (
            meta.get("plain_size") != st.st_size or meta.get("plain_mtime_ns") != st.st_mtime_ns)
        _warn_once((category, "leftover"),
                   f"({category}: purani plaintext file {plain_path.name} abhi bhi maujood hai (backup). Huzaifa ab "
                   f"use na parhta hai na likhta hai; mitana ho to alag ijazat se."
                   + (" Ye file migration ke BAAD badli hai: us ki tabdeeliyan istemal nahi ho rahin." if changed
                      else "") + ")")
    except OSError:
        pass


def _read_limited(path: Path) -> bytes:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise FormatError("encrypted file had se bari hai")
    return path.read_bytes()


# ----------------------------------------------------------------- modules ke liye (wahi API dono modes mein)
def read(category: str, plain_path: Path):
    """Asal UTF-8 JSON bytes, ya None (file nahi). plain mode: plaintext file (pehle jaisa; OSError upar).
    encrypted mode: .dpapi decrypt (OSError / StorageError upar; plaintext par wapas kabhi nahi). None sirf tab jab
    category bina data ke migrate hui aur pehli file abhi bani hi nahi. blocked / recovery: StateError."""
    m = mode(category)
    _refuse(m, category)
    if m == "plain":
        return plain_path.read_bytes() if plain_path.exists() else None
    _plain_leftover_note(category, plain_path)
    enc = encrypted_path(category)
    if not enc.exists():  # mode() ne "encrypted" diya: has_file=False (pehli file abhi bani nahi), gum file nahi
        return None
    return decode(category, _read_limited(enc))


def write_json(category: str, plain_path: Path, obj, indent: int):
    """JSON (wahi ensure_ascii=False + indent jo pehle tha) atomic likho. plain mode: plaintext file (pehle jaisa).
    encrypted mode: sirf encrypted; encrypt na ho sake to exception aur KOI file nahi badalti. blocked / recovery:
    StateError (recovery mein khaali data se gum file ki jagah nayi file kabhi nahi banti)."""
    m = mode(category)
    _refuse(m, category)
    text = json.dumps(obj, ensure_ascii=False, indent=indent).encode("utf-8")
    if m == "plain":
        # Migration ki ijazat se pehle wala purana format. Pehle text mode (Windows par CRLF) mein likha jata tha: wahi
        # shakal (json.dumps ke "\n" sirf dhaanche ke hain; string ke andar wale "\\n" escape hote hain).
        _atomic_write(plain_path, text.replace(b"\n", os.linesep.encode("ascii")))
        return
    blob = encode(category, text)  # yahan fail: exception; plaintext ka koi raasta neeche nahi
    _atomic_write(encrypted_path(category), blob)
    _note_file_written(category)


def fingerprint(category: str, plain_path: Path):
    """Active file ke bytes ka sha256 (data nahi; "isi kharab file ki copy pehle ban chuki?" ke liye), ya None."""
    try:
        m = mode(category)
        path = encrypted_path(category) if m == "encrypted" else plain_path if m == "plain" else None
        if path is None or not path.exists():
            return None
        return hashlib.sha256(_read_limited(path)).hexdigest()
    except (OSError, StorageError):
        return None


def save_corrupt_copy(category: str, plain_path: Path, plain_raw) -> Path:
    """Parhi/samjhi na ja sakne wali file ki NAYI copy (kisi purani copy ke upar nahi). plain mode: plaintext bytes
    pehle jaisi jagah (<naam>.kharab_<waqt>.json). encrypted mode: ENCRYPTED file ke bytes secure folder mein
    (<category>.kharab_<waqt>.dpapi; kabhi plaintext nahi). Masla: OSError / StorageError (blocked / recovery:
    StateError)."""
    m = mode(category)
    _refuse(m, category)
    if m == "plain":
        if not isinstance(plain_raw, (bytes, bytearray)):
            raise StorageError("copy ke liye data nahi")
        data, folder, stem, ext = bytes(plain_raw), plain_path.parent, plain_path.stem, ".json"
    else:
        data, folder, stem, ext = _read_limited(encrypted_path(category)), SECURE_DIR, category, ".dpapi"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    n = 0
    while True:
        target = folder / f"{stem}.kharab_{stamp}{'' if n == 0 else f'_{n}'}{ext}"
        try:
            with open(target, "xb") as fh:
                fh.write(data)
            return target
        except FileExistsError:
            n += 1


# ----------------------------------------------------------------- migration (sirf --secure-migrate se)
def _valid_memory(obj):
    if not isinstance(obj, dict) or not isinstance(obj.get("facts", []), list):
        raise ValueError("yaaddasht ka dhaancha {facts: [...]} nahi")


def _valid_contacts(obj):
    if not isinstance(obj, dict):
        raise ValueError("contacts ka dhaancha {naam: number} nahi")
    for name, number in obj.items():
        if isinstance(number, bool) or not isinstance(number, (str, int)) or not str(name).strip():
            raise ValueError("contacts ki ek entry ghalat qisam ki")


def _valid_reminders(obj):
    if not isinstance(obj, list):
        raise ValueError("reminders ka dhaancha [...] nahi")


_VALIDATORS = {"memory": _valid_memory, "contacts": _valid_contacts, "reminders": _valid_reminders}


def status(category: str, plain_path: Path) -> dict:
    """CLI ke liye: sirf haalat (koi data nahi)."""
    return {"mode": mode(category), "encrypted_file": encrypted_path(category).exists(),
            "plain_file": plain_path.exists()}


def _set_state_entry(category: str, entry: dict):
    """State mein ek category ka record (taaza state parh kar, lock ke andar; atomic: temp + fsync + os.replace, is
    liye adhoori JSON kabhi nahi). Masla: OSError (state kharab ho to bhi)."""
    with _state_lock:
        ok, state = _read_state()
        if not ok:
            raise OSError("state file samajh nahi aayi")
        state.setdefault("encrypted", {})[category] = entry
        state["version"] = 1
        _write_state(state)


def _clear_intent(category: str, intent_at: str) -> bool:
    """Activation se PEHLE nakaam migration ka "migrating" record hatao (sirf apna: wahi status + wahi waqt). True =
    hat gaya (ya tha hi nahi). False = nahi hata: category recovery mode mein rehti hai (plain mein nahi; mehfooz)."""
    try:
        with _state_lock:
            ok, state = _read_state()
            if not ok:
                return False
            entry = state.get("encrypted", {}).get(category)
            if isinstance(entry, dict) and entry.get("status") == "migrating" and entry.get("at") == intent_at:
                del state["encrypted"][category]
                _write_state(state)
            return True
    except OSError:
        return False


def migrate(category: str, plain_path: Path, approve) -> str:
    """Ek category: approve(sawal) True de tabhi. Wapas: chhota nateeja (paigham ke liye). Kabhi exception nahi.
    Asal plaintext file kabhi nahi chhui jati; kisi bhi masle par .dpapi file nahi banti (temp encrypted hi hoti hai).

    Critical fix (state ki tarteeb), plaintext wali category ke liye:
      1. jaanch + encrypt (memory mein)
      2. state: {"status": "migrating"} (INTENT, atomic). Ye na likha jaye: ruk jao, kuch activate nahi.
      3. encrypted temp likho -> decrypt kar ke milao -> asal file dobara milao (race)
      4. os.rename(temp -> .dpapi)  = ACTIVATE (maujood .dpapi ke upar kabhi nahi)
      5. state: {"status": "migrated", ...} (FINAL)
    Qadam 2 ke baad aur 4 se pehle koi nakaami: intent hataya jata hai (plain wapas, kyunke kuch activate hua hi nahi);
    na hat sake to category "recovery" mein rehti hai. Qadam 4 ke baad (crash / final state fail): intent rehta hai,
    .dpapi maujood = encrypted; .dpapi baad mein gum = recovery. Kabhi plain mein wapas nahi."""
    intent = {"at": None, "activated": False}
    message = _migrate_steps(category, plain_path, approve, intent)
    if intent["at"] is not None and not intent["activated"] and not _clear_intent(category, intent["at"]):
        message += (". Dhyan: adhoori migration ka record state se hataya nahi ja saka, is liye ye category recovery "
                    "mode mein hai (asal plaintext file waisi hai; recovery sirf aap ki ijazat se)")
    return message


def _migrate_steps(category: str, plain_path: Path, approve, intent: dict) -> str:
    """migrate() ke asal qadam. intent["at"]: INTENT likha gaya (waqt); intent["activated"]: .dpapi active ho gayi."""
    tmp = None
    try:
        _check_category(category)
        if not available():
            return "Windows DPAPI is system par nahi: kuch nahi badla"
        ok, state = _read_state()
        if not ok:
            return "secure storage ki state file samajh nahi aayi: kuch nahi badla"
        enc = encrypted_path(category)
        entry = state.get("encrypted", {}).get(category)
        if _unknown_status(entry):  # Final Hardening: anjaan status = blocked; state ko chhua nahi jata
            return "state mein is category ka record anjaan status ka hai (blocked): kuch nahi badla"
        if isinstance(entry, dict) and entry.get("status") == "migrating" and not enc.exists():
            return "pichli migration adhoori reh gayi thi: ye category recovery mode mein hai (kuch nahi badla)"
        if enc.exists() or category in state.get("encrypted", {}):
            return "pehle se encrypted (kuch nahi badla)"
        has_plain = plain_path.exists()
        question = (f"{category}: {plain_path.name} ka encrypted version banaun? Asal file nahi mitegi (backup rahegi)."
                    if has_plain else f"{category}: abhi koi file nahi. Aage se ye data sirf encrypted rakhun?")
        if not approve(question):
            return "aap ne mana kiya: kuch nahi badla"
        meta = {"at": datetime.datetime.now().isoformat(timespec="seconds")}
        if has_plain:
            st = plain_path.stat()  # asal snapshot: size + mtime (Follow-up: activate se pehle dobara milate hain)
            if st.st_size > MAX_FILE_BYTES:
                return "file had se bari: kuch nahi badla"
            raw = plain_path.read_bytes()  # asal snapshot: bytes
            if not raw.strip():
                return "asal file khaali hai: kuch nahi badla (pehle data ho, phir migrate karein)"
            try:
                _VALIDATORS[category](json.loads(raw.decode("utf-8")))
            except ValueError as e:  # JSON / UTF-8 / dhaancha (paigham mein data nahi)
                return f"asal file ki jaanch fail ({type(e).__name__}): kuch nahi badla"
            blob = encode(category, raw)  # bilkul asal bytes (schema aur shakal wahi)
            # Critical fix: INTENT pehle (activation se pehle durable record). Na likha jaye: kuch activate nahi.
            try:
                _set_state_entry(category, {"status": "migrating", "at": meta["at"], "has_file": True})
            except OSError as e:
                return f"migration ka record (state) likha nahi ja saka ({type(e).__name__}): kuch nahi badla"
            intent["at"] = meta["at"]
            SECURE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = enc.with_name(enc.name + ".migrate.tmp")
            with open(tmp, "wb") as fh:  # encrypted temp (plaintext nahi)
                fh.write(blob)
                fh.flush()
                os.fsync(fh.fileno())
            if decode(category, _read_limited(tmp)) != raw:  # wapas parh kar decrypt + byte ba byte mawazna
                return "encrypted file ki tasdeeq fail: kuch nahi badla"
            # Follow-up (race): activate karne se FORAN pehle asal file dobara: maujood ho, size + mtime + bytes wahi
            # hon jo snapshot mein the. Farq = kisi aur program ne beech mein badla: ruk jao (asal file ko kuch nahi;
            # encrypted temp finally mein saaf). Bacha hua chhota waqfa (is jaanch aur rename ke beech) report mein.
            if not plain_path.exists():
                return "asal file migration ke dauran hat gayi: kuch nahi badla"
            now = plain_path.stat()
            if (now.st_size, now.st_mtime_ns) != (st.st_size, st.st_mtime_ns) or plain_path.read_bytes() != raw:
                return "asal file migration ke dauran badal gayi: kuch nahi badla (dobara chala kar migrate karein)"
            os.rename(tmp, enc)  # ACTIVATE. Windows: enc pehle se ho to FileExistsError (kabhi overwrite nahi)
            intent["activated"] = True
            tmp = None
            meta.update(status="migrated", plain_size=st.st_size, plain_mtime_ns=st.st_mtime_ns, has_file=True)
        else:
            # Koi plaintext nahi: activate karne ko kuch nahi, is liye seedha FINAL record (ek atomic likhai).
            meta.update(status="migrated", plain_missing=True, has_file=False)  # pehli file pehle save par
        try:
            _set_state_entry(category, meta)  # FINAL (taaza state, lock, atomic)
        except OSError:
            if has_plain:  # .dpapi active + "migrating" record: encrypted; .dpapi gum ho to recovery (plain kabhi nahi)
                return ("encrypted ho gaya, lekin state final nahi ho saki (migration ka record maujood hai: encrypted "
                        "file hi active hai, aur woh gum ho to recovery mode)")
            return "state file nahi likhi ja saki: kuch nahi badla"
        return "encrypted ho gaya (asal plaintext file backup ke taur par waisi hi hai)"
    except StorageError as e:
        return f"masla: {e}. Kuch nahi badla"
    except FileExistsError:
        return "encrypted file beech mein ban gayi: kuch overwrite nahi kiya"
    except OSError as e:
        return f"file ka masla ({type(e).__name__}): asal file waisi hi"
    except Exception as e:  # noqa: BLE001
        return f"anjaana masla ({type(e).__name__}): asal file waisi hi"
    finally:
        if tmp is not None:
            try:
                if tmp.exists():
                    tmp.unlink()  # sirf apni encrypted temp
            except OSError:
                pass
