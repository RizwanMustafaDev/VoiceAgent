"""Huzaifa ka sunna: shared recognizer, Google Speech (HTTPS) se pehchan, internet ke masle ka paigham,
microphone/text mode se sunna, aur mic ke masle par barhta hua intezar.

Import par koi kaam nahi: sirf constants, EK shared sr.Recognizer (settings ke sath) aur functions banti hain.
Microphone, network ya Google import par nahi chhuye jate (sirf listen()/recognize() bulane par).

Shared state:
- recognizer: sirf yahin ek dafa banta hai. jarvis.py (confirm ka operation_timeout, calibration, wake word ka
  energy_threshold) isi object ko import karta hai, is liye settings ki har tabdeeli sab ko dikhti hai.
- _internet_down: sirf isi module mein parha/likha jata hai (_internet_problem/_internet_ok). Kisi aur module
  ko is ki zaroorat ho to "from huzaifa.speech import _internet_down" NAHI (purani copy milegi), balki module
  ke zariye: `from huzaifa import speech` aur phir `speech._internet_down`.

Dependency sirf neeche ki taraf: config, logsetup, tts. tts (ya koi aur Huzaifa module) is file ko import
nahi karta, aur ye jarvis.py ko import nahi karta.
"""

import http.client
import time
import traceback

import speech_recognition as sr

from huzaifa import ui_server
from huzaifa.config import LANG, TEXT_MODE
from huzaifa.logsetup import print_private, redact
from huzaifa.tts import speak

# ----------------------------------------------------------------- sunna (Google)
GOOGLE_TIMEOUT = 12  # Google ka jawab itne second mein na aaye to chhor do (pehle be-had intezar tha)
# Library ka default "http://..." hai (audio bina encryption). Wohi path HTTPS par: library ka
# recognize_google() 'endpoint' parameter leta hai aur urllib HTTPS (certificate check ke sath) chalata hai.
GOOGLE_SPEECH_ENDPOINT = "https://www.google.com/speech-api/v2/recognize"

recognizer = sr.Recognizer()
recognizer.pause_threshold = 0.8
recognizer.dynamic_energy_threshold = True
recognizer.operation_timeout = GOOGLE_TIMEOUT  # confirm() thodi der ke liye 3 s karta hai, phir yahi wapas

_internet_down = False  # internet ka masla bata chuke hain? (har request par dobara na bolen)


def _internet_problem(error):
    """Internet ka masla: console/log mein har dafa, lekin awaaz mein sirf pehli dafa."""
    global _internet_down
    print(f"(Awaaz pehchanne ke liye internet chahiye, connection check karein: {error})")
    if not _internet_down:
        _internet_down = True
        speak("Internet se rabta nahi ho raha. Internet wapas aate hi main phir se kaam karunga.")
    time.sleep(3)


def _internet_ok():
    """Google ne jawab diya: agar pehle internet gaya hua tha to ek dafa bata do ke wapas aa gaya."""
    global _internet_down
    if _internet_down:
        _internet_down = False
        print("(Internet wapas aa gaya)")
        speak("Internet wapas aa gaya.")


def recognize(audio: sr.AudioData) -> str:
    try:
        text = recognizer.recognize_google(audio, language=LANG, endpoint=GOOGLE_SPEECH_ENDPOINT)
    except sr.UnknownValueError:
        _internet_ok()  # Google ne jawab diya (bas awaaz samajh nahi aayi)
        return ""
    except (sr.RequestError, TimeoutError, OSError, http.client.HTTPException) as e:
        # RequestError: internet nahi / Google ne mana kiya. TimeoutError: jawab GOOGLE_TIMEOUT mein
        # nahi aaya (library ise RequestError nahi banati). OSError/HTTPException: connection beech mein toota.
        _internet_problem(e)
        return ""
    except Exception as e:  # koi aur ajeeb jawab: crash ke bajaye ye jumla chhor kar sunna jari rakho
        print(f"(Awaaz pehchanne mein masla: {e})")
        traceback.print_exc()
        return ""
    _internet_ok()
    print_private(f"\n(Suna: {text})", f"(Suna: {redact(text)})")
    ui_server.publish({"type": "heard", "text": text.strip()})  # interface par sirf caption (chat mein nahi)
    return text.strip()


def listen(phrase_limit: int = 10, timeout=None, ui_state: str = "listening") -> str:
    """timeout: itne second tak koi awaaz shuru na ho to "" (None = be-had intezar, pehle jaisa).
    ui_state: interface par kaunsi haalat dikhe (main loop naam ke intezar mein "idle" deta hai)."""
    if TEXT_MODE:
        try:
            return input("\nAap: ").strip()
        except EOFError:
            raise SystemExit(0)  # typing khatam: seedha band (AI se poochne ki zaroorat nahi)
    ui_server.state(ui_state)
    with sr.Microphone() as source:
        try:
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        except sr.WaitTimeoutError:
            return ""
    return recognize(audio)


# ----------------------------------------------------------------- microphone ka masla
MIC_RETRY_DELAYS = [5, 10, 20, 30, 60, 60, 60, 60]  # mic ke liye intezar (s): kul ~5 minute, phir band


def _mic_problem(error, attempt: int) -> bool:
    """Mic ka masla: log mein har dafa, awaaz mein sirf pehli dafa, phir barhta hua intezar (tight loop
    nahi). Saari koshishen ho chuki hon to False (sunna band karo)."""
    print(f"(Microphone mein masla, koshish {attempt + 1}: {error})")
    if attempt >= len(MIC_RETRY_DELAYS):
        return False
    if attempt == 0:
        speak("Microphone mein masla hai. Main thori thori der baad dobara koshish karunga.")
    time.sleep(MIC_RETRY_DELAYS[attempt])
    return True
