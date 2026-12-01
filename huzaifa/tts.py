"""Huzaifa ki awaaz (TTS): Edge (online Urdu) aur Windows SAPI (offline) engines, privacy ki pehchan, aur
bolne ka shared lock/event.

Import par koi kaam nahi: sirf constants, ek Lock, ek Event aur functions banti hain. Koi file nahi chhui jati
(TTS ki temp mp3 sirf bolte waqt likhi jati hai). SPEAK_LOCK aur _CONFIRMING sirf yahin ek dafa bante hain;
confirm()/reminders inhi objects ko import karte hain.

Ye module jarvis.py ko import nahi karta (sirf config, contacts, logsetup, textutil).
"""

import asyncio
import contextlib
import ctypes
import hashlib
import os
import re
import tempfile
import threading
import time
from pathlib import Path

import pyttsx3

from huzaifa import ui_server, urdu_voice
from huzaifa.config import CONFIG, NAME, TEXT_MODE, TTS_ENGINE, TTS_RATE, TTS_VOICE
from huzaifa.contacts import CONTACTS, CONTACTS_UNAVAILABLE
from huzaifa.logsetup import print_private, redact
from huzaifa.textutil import URDU_DIGITS

# ----------------------------------------------------------------- awaaz
TTS_FILE = Path(tempfile.gettempdir()) / "jarvis_tts.mp3"


def _mci(command: str):
    """Windows ka apna media player (winmm): mp3 chalane ke liye koi extra library nahi chahiye."""
    err = ctypes.windll.winmm.mciSendStringW(command, None, 0, None)
    if err:
        buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.winmm.mciGetErrorStringW(err, buf, 256)
        raise RuntimeError(buf.value)


def _play_mp3(path):
    """mp3 ko Windows MCI se poora chalao (ROKO wala stop_speaking isi alias ko rokta hai)."""
    _mci(f'open "{path}" type mpegvideo alias jarvis_tts')
    try:
        _mci("play jarvis_tts wait")
    finally:
        _mci("close jarvis_tts")  # file chhor do, taake agli dafa overwrite ho sake


def speak_edge(text: str, voice: str = None):
    """Microsoft Edge ki free neural awaaz (Urdu: ur-PK-AsadNeural / ur-PK-UzmaNeural)."""
    import edge_tts
    asyncio.run(edge_tts.Communicate(text, voice or TTS_VOICE, rate=TTS_RATE).save(str(TTS_FILE)))
    _play_mp3(TTS_FILE)


# --- Awaaz ka cache (tezi): ek dafa bana jumla laptop par mp3, agli dafa bina internet foran. SIRF aam jumle
# (niji kabhi nahi: woh Windows ki offline awaaz se bolte hain). Project folder se bahar, taake GitHub par na jaye.
AUDIO_CACHE_DIR = urdu_voice.CACHE_DIR / "tts_audio"
MAX_AUDIO_FILES = 400


def _audio_path(text: str) -> Path:
    key = hashlib.sha256(f"{TTS_VOICE}|{TTS_RATE}|{text}".encode("utf-8")).hexdigest()[:32]
    return AUDIO_CACHE_DIR / f"{key}.mp3"


def _synthesize_cached(text: str) -> Path:
    """Jumle ki mp3 (cache se, warna Edge se bana kar cache mein). Edge ki ghalti (jaise NoAudioReceived)
    bahar jati hai, taake retry/waqfa ka purana usool chale. Khaali ya adhoori file kabhi cache nahi hoti."""
    path = _audio_path(text)
    try:
        if path.is_file() and path.stat().st_size > 0:
            return path
    except OSError:
        pass
    import edge_tts
    AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        asyncio.run(edge_tts.Communicate(text, TTS_VOICE, rate=TTS_RATE).save(str(tmp)))
        if tmp.stat().st_size == 0:
            raise RuntimeError("Edge ne khaali audio di")
        try:
            os.replace(tmp, path)
        except OSError:  # doosre thread ne isi beech bana di (aur shayad chal rahi hai): wohi istemal karo
            if not path.is_file():
                raise
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return path


def _speak_edge_cached(text: str):
    """Cache wali (ya nayi bani) mp3 chalao. Chalane mein ghalti ho to wo cache file hata do, taake kharab file
    har dafa fail na kare (agli dafa nayi ban jayegi)."""
    path = _synthesize_cached(text)
    try:
        _play_mp3(path)
    except Exception:
        try:
            path.unlink()
        except OSError:
            pass
        raise


def _prune_audio_cache():
    """Cache had mein rakho: sab se purani mp3 aur purani adhoori .tmp files hatao. Ghalti chupchap."""
    try:
        files = sorted(AUDIO_CACHE_DIR.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
        for old in files[:-MAX_AUDIO_FILES] if len(files) > MAX_AUDIO_FILES else []:
            old.unlink()
        for tmp in AUDIO_CACHE_DIR.glob("*.tmp"):
            if time.time() - tmp.stat().st_mtime > 3600:
                tmp.unlink()
    except OSError:
        pass


def prewarm_voice(texts):
    """Background mein (Huzaifa shuru hote hi): aam tay shuda jumlon ki Urdu likhai aur mp3 pehle se tayyar, taake
    pehli dafa bhi foran bolein. Niji lagne wala jumla chhor do. Har ghalti chupchap (sirf tezi ka kaam)."""
    if TTS_ENGINE != "edge" or CONTACTS_UNAVAILABLE.is_set():  # M1: contacts dastyab nahi: koi online awaaz nahi
        return
    _prune_audio_cache()
    for text in texts:
        if not text or not _online_ok(text):  # P-3: niji, ghair-yaqeeni ya jaanch fail: online nahi bheja
            continue
        urdu = urdu_voice.to_urdu(text)
        if not urdu:
            continue
        try:
            _synthesize_cached(urdu)
        except Exception:
            pass
        time.sleep(0.3)


def speak_windows(text: str):
    """Laptop ki OFFLINE Windows awaaz (SAPI5): text kisi online service ko nahi jata.
    Har thread mein COM shuru karna zaroori hai (reminder alag thread se bolta hai), aur engine har dafa
    naya (pyttsx3.init() ka cache doosre thread ka engine de sakta hai)."""
    import pythoncom
    pythoncom.CoInitialize()
    try:
        engine = pyttsx3.Engine("sapi5")
        engine.setProperty("rate", CONFIG.get("voice_speed", 175))
        try:  # Urdu SAPI awaaz laptop par ho to wohi; na ho to Windows ki default awaaz
            for voice in engine.getProperty("voices") or []:
                tag = f"{voice.id} {voice.name} {voice.languages}".lower()
                if "urdu" in tag or "ur-pk" in tag or "ur_pk" in tag:
                    engine.setProperty("voice", voice.id)
                    break
        except Exception:
            pass
        engine.say(text)
        engine.runAndWait()
        engine.stop()
    finally:
        pythoncom.CoUninitialize()


SPEAK_LOCK = threading.Lock()  # reminder aur aam jawab ek sath na bolen
_CONFIRMING = threading.Event()  # haan/nahi chal raha hai: reminder is dauran nahi bolte (L-G)
PRIVACY_NOTICE = ("Privacy ki wajah se ye baat awaaz mein nahi suna sakta, kyunke laptop ki offline awaaz "
                  "nahi chali. Console par dekh lein.")


# Edge (online Urdu) awaaz: Microsoft ki free service Roman Urdu par kabhi kabhi "No audio was received" deti hai
# (Qadam 20 ka tashkhees). Is par sirf EK dafa dobara koshish; lagataar naakami par kuch der Edge ko request hi
# nahi, seedha Windows awaaz. Ye state sirf _speak_normal() badalta hai, aur woh hamesha SPEAK_LOCK ke andar
# chalta hai (speak() / reminders), is liye alag lock ki zaroorat nahi.
EDGE_RETRIES_ON_NO_AUDIO = 1          # sirf NoAudioReceived par itni dafa dobara (doosri ghaltiyon par nahi)
EDGE_FAILURES_BEFORE_COOLDOWN = 3     # itne jumle lagataar Edge se na bolein to waqfa
EDGE_COOLDOWN_SECONDS = 30 * 60       # waqfa: 30 minute tak Edge ko koi request nahi
_edge_state = {"failures": 0, "cooldown_until": 0.0}


def _is_no_audio(error) -> bool:
    """Ghalti edge_tts ki NoAudioReceived hai? (edge_tts na mile to False: dobara koshish nahi)"""
    try:
        from edge_tts.exceptions import NoAudioReceived
    except Exception:
        return False
    return isinstance(error, NoAudioReceived)


def _speak_edge_with_retry(text: str) -> bool:
    """Edge awaaz se bolo. True = bol diya. False = Windows awaaz chalao (naakami ya waqfa).
    NoAudioReceived par chupchap ek dafa dobara; kamyabi par counter saaf. Console par sirf pehli naakami,
    waqfa shuru hone aur waqfa khatam hone par ek ek line (har jumle par nahi)."""
    # P-3 (dohri hifazat): online raaste ka asal darwaza. Niji / ghair-yaqeeni jumla: na Gemini (Urdu likhai), na
    # Microsoft; False = bulane wala offline Windows awaaz chalaye. Ye Edge ki naakami nahi, is liye ginti nahi barhti.
    if not _online_ok(text):
        return False
    if _edge_state["cooldown_until"]:
        if time.monotonic() < _edge_state["cooldown_until"]:
            return False  # waqfe mein Edge ko request hi nahi
        _edge_state["cooldown_until"] = 0.0
        _edge_state["failures"] = 0
        print("(Urdu online awaaz ka waqfa khatam, dobara aazma raha hoon)")
    # Urdu awaaz ko Urdu likhai (cache se foran, warna Gemini se ek dafa); na mile to Roman hi. Windows fallback
    # ko hamesha asal Roman jumla milta hai (_speak_normal), kyunke Windows ki awaaz Urdu likhai nahi parhti.
    spoken = urdu_voice.to_urdu(text) or text
    attempts = 1 + EDGE_RETRIES_ON_NO_AUDIO
    error = None
    for attempt in range(attempts):
        try:
            _speak_edge_cached(spoken)  # pehle se bani mp3 ho to bina internet foran
        except Exception as e:  # internet na ho, service ka khaali jawab, ya koi aur masla
            error = e
            if _is_no_audio(e) and attempt + 1 < attempts:
                continue  # "No audio was received": sirf ek dafa dobara
            break
        else:
            _edge_state["failures"] = 0
            return True
    _edge_state["failures"] += 1
    if _edge_state["failures"] >= EDGE_FAILURES_BEFORE_COOLDOWN:
        _edge_state["cooldown_until"] = time.monotonic() + EDGE_COOLDOWN_SECONDS
        print(f"(Urdu online awaaz {_edge_state['failures']} jumlon se lagataar nahi chali ({error}). "
              f"Agle {EDGE_COOLDOWN_SECONDS // 60} minute Windows awaaz istemal karunga.)")
    elif _edge_state["failures"] == 1:
        print(f"(Urdu awaaz nahi chali, Windows awaaz use kar raha hoon: {error})")
    return False


def _speak_normal(text: str) -> bool:
    """Aam (bina niji data) baat: pehle jaisa, Urdu Edge awaaz (NoAudioReceived par ek dafa dobara, lagataar
    naakami par 30 minute ka waqfa), na chale to Windows awaaz."""
    if TTS_ENGINE == "edge" and _speak_edge_with_retry(text):
        return True
    try:
        speak_windows(text)
        return True
    except Exception as e:
        print(f"(bolne mein masla: {e})")
        return False


# 7+ digits ek sath (03001234567) ya alag alag/guchhon mein bole gaye (0 3 0 0, 1 2 3, 4 5 6 7 / 0300-1234567).
# Sirf space, comma, dash ya dot beech mein ho sakte hain (zyada se zyada 3), is liye waqt "7:30", tareekh
# "24 November 2026" ya "26 aur 14 degree" jaise aam numbers is mein nahi aate.
_PHONE_LIKE = re.compile(r"\d(?:[\s,.\-]{0,3}\d){6,}")


def looks_private(text: str) -> bool:
    """Hifazati jaal: kisi call mein sensitive=True reh gaya ho to bhi contact ka naam ya phone number
    jaisi cheez online awaaz ko na jaye. True = sirf offline awaaz.
    M1: contacts ki list maloom na ho to har baat niji (naam pehchana nahi ja sakta): sirf offline awaaz, aur Urdu
    likhai ke liye Gemini ko bhi kuch nahi (_online_ok bhi isi se False)."""
    if CONTACTS_UNAVAILABLE.is_set():
        return True
    low = str(text).lower()
    for name in CONTACTS:  # contact ka naam poore lafz ki tarah ("ali" haan, "khaali" nahi)
        if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", low):
            return True
    return bool(_PHONE_LIKE.search(low.translate(URDU_DIGITS)))


def _online_ok(text: str) -> bool:
    """P-3: jumla online raaste (Gemini se Urdu likhai + Microsoft Edge awaaz) ke liye mehfooz hai? Sirf tab True jab
    looks_private aur markazi brain._is_private dono "niji nahi" kahein. Helper na mile ya koi ghalti: False
    (fail-closed: sirf offline awaaz). brain ka import yahin pehli zaroorat par (lazy): tts import hote waqt brain load
    na ho, taake modules ki tarteeb wohi rahe (brain khud tts ko import nahi karta, is liye cycle nahi)."""
    try:
        if looks_private(text):
            return False
        from huzaifa.brain import is_private  # Batch A: public naam (lazy: tts load hote waqt brain nahi)
        return not is_private(str(text))
    except Exception:  # noqa: BLE001
        return False


def speak(text: str, sensitive: bool = False, show: bool = True) -> bool:
    """Bolo. sensitive=True (message, number, contact, reminder, type kiya text): SIRF offline Windows
    awaaz, Microsoft Edge TTS ko kabhi nahi. show=False: interface ki chat mein nahi (bulane wale ne poori baat
    pehle hi dikha di). Wapas: True agar baat awaaz mein sunai gayi (ya text mode)."""
    if getattr(_quiet, "on", False) and not _CONFIRMING.is_set():
        # Routine ka qadam: chhoti baat sirf console/interface mein (haan/nahi ka sawal phir bhi bolta hai)
        print_private(f"\n{NAME}: {text}", f"{NAME}: {redact(text)}")
        if text and show:
            ui_server.message("hz", text)
        return False
    with SPEAK_LOCK:
        return _speak(text, sensitive, show)


_quiet = threading.local()  # sirf usi thread par (reminder thread par asar nahi)
_contacts_note = {"done": False}  # M1: "contacts dastyab nahi, sab offline" wala note sirf ek dafa


@contextlib.contextmanager
def quiet():
    """Is ke andar speak() awaaz nahi nikalta, sirf likhta hai (routine ke qadam tez chalein)."""
    old = getattr(_quiet, "on", False)
    _quiet.on = True
    try:
        yield
    finally:
        _quiet.on = old


def _speak(text: str, sensitive: bool = False, show: bool = True) -> bool:
    # Huzaifa ki baat mein message, number, contact ya type kiya text ho sakta hai: log mein chhupao
    print_private(f"\n{NAME}: {text}", f"{NAME}: {redact(text)}")
    if text and show:
        ui_server.message("hz", text)  # interface (sirf is laptop par): console jaisi hi baat, kisi file mein nahi
    if TEXT_MODE or not text:
        return True
    ui_server.state("speaking", text)
    if not sensitive and looks_private(text):
        if CONTACTS_UNAVAILABLE.is_set():  # M1: har jumle par nahi, sirf ek dafa (log ka shor nahi)
            if not _contacts_note["done"]:
                _contacts_note["done"] = True
                print("(Contacts abhi dastyab nahi, is liye hifazat ke liye har baat sirf offline awaaz mein)")
        else:
            print("(Is baat mein contact ka naam ya number laga, is liye sirf offline awaaz)")
        sensitive = True
    if not sensitive and not _online_ok(text):  # P-3: markazi privacy jaanch (ya jaanch na ho saki): offline hi
        print("(Is baat mein niji baat lag sakti hai, is liye sirf offline awaaz)")
        sensitive = True
    if not sensitive:
        return _speak_normal(text)
    # Niji baat: sirf laptop ki offline awaaz. Edge (Microsoft) par fallback KABHI nahi.
    try:
        speak_windows(text)
        return True
    except Exception as e:
        print(f"(Offline awaaz nahi chali, niji baat Microsoft ko nahi bheji: {e})")
    print_private(f"\n{NAME}: {PRIVACY_NOTICE}", f"{NAME}: {PRIVACY_NOTICE}")
    _speak_normal(PRIVACY_NOTICE)  # is paigham mein koi niji baat nahi
    return False


def stop_speaking():
    """Interface ka ROKO: chalti Edge (MCI) awaaz rokne ki koshish. Windows (SAPI) awaaz is se nahi rukti.
    Kuch na chal raha ho to MCI ki ghalti chupchap chhor di jati hai."""
    try:
        ctypes.windll.winmm.mciSendStringW("stop jarvis_tts", None, 0, None)
    except Exception:
        pass


def voice_test():
    """Teeno awaazein suna kar dikhao, taake aap pasand kar saken."""
    sample = f"Assalam o Alaikum! Main {NAME} hoon. Theek hai, WhatsApp khol raha hoon."
    for voice in ["ur-PK-AsadNeural", "ur-PK-UzmaNeural", "hi-IN-MadhurNeural"]:
        print(f"\n(Awaaz: {voice})")
        try:
            speak_edge(sample, voice)
        except Exception as e:
            print(f"(nahi chali: {e})")
        time.sleep(0.5)
    print('\nJo awaaz pasand aaye, us ka naam config.json mein "tts_voice" mein likh dein.')
