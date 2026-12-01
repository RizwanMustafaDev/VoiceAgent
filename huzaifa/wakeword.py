"""Local wake word (openWakeWord): laptop par hi naam sunna, phir naam ke BAAD ka jumla record karke wapas dena.

Import par koi kaam nahi: sirf constants, LocalWakeWord class aur load_wake_word() banti hain.
Model, numpy aur openwakeword sirf LocalWakeWord() banne par (load_wake_word() ke andar) load hote hain;
microphone sirf wait() bulane par khulta hai. Ye module model ya recordings ko kabhi likhta, hatata ya
badalta nahi (sirf np.load se parhta hai, allow_pickle=False).

Wake word hardening (H1 / M1 / M2 / M3, 2026-12-01):
- H1: model ki sakht jaanch (keys, shapes, sirf finite numbers, std > 0, threshold 0.30-0.99, patience 1-10). Kuch bhi
  ghalat = model nakaam = awaaz band (Google wala tareeqa kabhi fallback nahi). Chalte hue score finite na ho: exception
  (jarvis safety lock lagata hai). Ye jaanch model ki asal durusti / ghalat triggers SAABIT nahi karti.
- M1: wait(should_stop) har 80 ms ke tukde ke baad should_stop() dekhta hai (mic band, ijazat gayi, likhi command
  aayi); sach ho to stream band, buffers reset, aur None (cancel: na ghalti, na Google).
- M2: naam pehchanne ke baad chhoti beep (sirf laptop ki awaaz), mic ka jama hua buffer phenk kar, phir command ki
  recording. Naam se pehle ki awaaz kabhi nahi (pre-roll nahi).
- M3: Huzaifa khud kuch download nahi karta. openWakeWord ki zaroori files (melspectrogram / embedding) laptop par na
  hon to model nakaam = awaaz band. Download sirf training tool se, aap ki alag ijazat se.

recognizer: naya nahi banta; huzaifa.speech wala wahi EK shared object import hota hai (_until_silence us ka
energy_threshold parhta hai, jo main() ki calibration se set hota hai).

Dependency sirf neeche ki taraf: config, speech. Koi Huzaifa module is file ko import nahi karta (sirf
jarvis.py), aur ye jarvis.py ko import nahi karta.
"""

import math
from pathlib import Path

import pyaudio
import speech_recognition as sr

from huzaifa.config import BASE, CONFIG, NAME
from huzaifa.speech import recognizer

# ----------------------------------------------------------------- local wake word
WAKE_MODEL_FILE = BASE / "wakeword_data" / "wakeword_model.npz"

# Model ka format (train_wakeword.py: train() + train_and_evaluate()): coef/mean/std 1-D float, lambai 16 x 96
# (openWakeWord ke 16 embedding frames x 96), intercept ek number, threshold ek number (training 0.30-0.90 chunti hai),
# patience ek integer (purane models mein nahi: tab 1, pehle jaisa).
EMBED_DIM = 16 * 96
THRESHOLD_MIN, THRESHOLD_MAX = 0.30, 0.99
PATIENCE_MIN, PATIENCE_MAX = 1, 10
REQUIRED_KEYS = ("coef", "intercept", "mean", "std", "threshold")


class WakeModelError(Exception):
    """Model ya us ki zaroori files theek nahi: awaaz band (paigham mein koi data nahi)."""


def _finite(np, value, name: str, size: int = None):
    """Sirf asli numbers (bool / string / object nahi), sab finite (NaN / +-inf nahi). size: kitne hone chahiyein."""
    arr = np.asarray(value)
    if arr.dtype == np.bool_ or not np.issubdtype(arr.dtype, np.number):
        raise WakeModelError(f"model ka '{name}' numbers nahi")
    if size is not None and arr.size != size:
        raise WakeModelError(f"model ka '{name}' ghalat size ka hai")
    if not np.isfinite(arr).all():
        raise WakeModelError(f"model ke '{name}' mein NaN / infinity hai")
    return arr


def _threshold(np, model_value) -> float:
    """config "wakeword_threshold" (ho to; pehle jaisa woh model wale par bhaari) ya model ka. Sirf finite number,
    THRESHOLD_MIN..THRESHOLD_MAX. Ghalat (bool, string, NaN, had se bahar) = WakeModelError (fail-closed)."""
    if "wakeword_threshold" in CONFIG and CONFIG.get("wakeword_threshold") is not None:
        raw = CONFIG.get("wakeword_threshold")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise WakeModelError("config ka wakeword_threshold number nahi")
        value = float(raw)
    else:
        value = float(_finite(np, model_value, "threshold", size=1).reshape(-1)[0])
    if not math.isfinite(value) or not THRESHOLD_MIN <= value <= THRESHOLD_MAX:
        raise WakeModelError(f"wake threshold {THRESHOLD_MIN}-{THRESHOLD_MAX} ki had se bahar")
    return value


def validate_model(np, m) -> dict:
    """H1: np.load(..., allow_pickle=False) ka nateeja jaancho. Theek ho to saaf values ka dict, warna WakeModelError."""
    missing = [k for k in REQUIRED_KEYS if k not in m.files]
    if missing:
        raise WakeModelError(f"model mein ye nahi: {', '.join(missing)}")
    coef = _finite(np, m["coef"], "coef", size=EMBED_DIM)
    mean = _finite(np, m["mean"], "mean", size=EMBED_DIM)
    std = _finite(np, m["std"], "std", size=EMBED_DIM)
    if not (coef.ndim == mean.ndim == std.ndim == 1):
        raise WakeModelError("model ki shakal theek nahi")
    if not (std > 0).all():
        raise WakeModelError("model ka 'std' musbat nahi")
    intercept = float(_finite(np, m["intercept"], "intercept", size=1).reshape(-1)[0])
    patience = 1  # purane models (patience ke baghair): pehle jaisa 1
    if "patience" in m.files:
        p = _finite(np, m["patience"], "patience", size=1).reshape(-1)[0]
        if not np.issubdtype(np.asarray(p).dtype, np.integer) or not PATIENCE_MIN <= int(p) <= PATIENCE_MAX:
            raise WakeModelError(f"model ka 'patience' {PATIENCE_MIN}-{PATIENCE_MAX} ka integer nahi")
        patience = int(p)
    return {"coef": coef.astype(np.float32), "mean": mean.astype(np.float32), "std": std.astype(np.float32),
            "intercept": intercept, "threshold": _threshold(np, m["threshold"]), "patience": patience}


def _feature_model_files():
    """M3: openWakeWord ki zaroori files (AudioFeatures ke default paths). Na hon to WakeModelError: KABHI download nahi."""
    import openwakeword
    folder = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
    files = [folder / "melspectrogram.onnx", folder / "embedding_model.onnx"]
    missing = [f.name for f in files if not f.is_file() or f.stat().st_size == 0]
    if missing:
        raise WakeModelError(f"openWakeWord ki zaroori files is laptop par nahi: {', '.join(missing)} (Huzaifa khud "
                             f"download nahi karta)")


def _signal():
    """M2: naam pehchan liya, ab command bolein: chhoti beep (sirf laptop ki awaaz, kuch bheja nahi jata)."""
    try:
        import winsound
        winsound.Beep(880, 150)
    except Exception:  # noqa: BLE001 (beep na chale to bhi chalta rahe)
        pass


class LocalWakeWord:
    """Laptop par hi naam sunta hai (openWakeWord). Sirf naam ke baad ki command Google ko jati hai (jarvis ijazat dekh
    kar). Model TRAIN_WAKEWORD.bat se banta hai."""
    SR, CHUNK = 16000, 1280  # 80 ms

    def __init__(self):
        import numpy as np
        from openwakeword.utils import AudioFeatures
        _feature_model_files()  # M3: download_models() nahi; zaroori files na hon to nakaam
        self.np = np
        with np.load(WAKE_MODEL_FILE, allow_pickle=False) as m:  # H1: pickle kabhi nahi
            model = validate_model(np, m)
        self.coef, self.intercept, self.mean, self.std = model["coef"], model["intercept"], model["mean"], model["std"]
        self.threshold = model["threshold"]
        # score lagataar itne 80 ms tukron tak upar rahe tab naam mano (akeli spike ghalat trigger hoti hai)
        self.patience = model["patience"]
        self.features = AudioFeatures(inference_framework="onnx")

    def score(self) -> float:
        x = self.features.get_features(16).reshape(-1)
        z = float(((x - self.mean) / self.std) @ self.coef + self.intercept)
        s = 1 / (1 + self.np.exp(-z))
        if not math.isfinite(float(s)):  # H1: engine ki haalat ghalat: ghalti (jarvis lock lagata hai), trigger nahi
            raise WakeModelError("wake score finite nahi")
        return float(s)

    def wait(self, should_stop=None):
        """Naam sunne tak intezar karo (sirf laptop par), phir beep, phir naam ke BAAD ka jumla record karke wapas do.
        should_stop(): har 80 ms ke baad poocha jata hai (mic band / ijazat gayi / likhi command); True ho to stream band,
        buffers reset, aur None (cancel). Wapas: sr.AudioData, ya None (cancel). Ghalti par exception."""
        np, pa = self.np, pyaudio.PyAudio()
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=self.SR, input=True,
                         frames_per_buffer=self.CHUNK)
        self.features.reset()
        try:
            n, run = 0, 0
            while True:
                if should_stop is not None and should_stop():  # M1: cancel (koi awaaz kahin nahi gayi)
                    self.features.reset()
                    return None
                chunk = stream.read(self.CHUNK, exception_on_overflow=False)
                self.features(np.frombuffer(chunk, dtype=np.int16))  # sirf local pehchan (kahin bheja nahi jata)
                n += 1
                s = self.score() if n > 25 else 0.0
                run = run + 1 if s >= self.threshold else 0
                if run >= self.patience:
                    print(f"\n(Naam suna, score {s:.2f} / threshold {self.threshold:.2f}, beep ke baad boliye...)")
                    _signal()
                    self._drop_buffered(stream)  # beep ke dauran jama hua (naam ka baqi hissa / beep) phenk do
                    frames = self._until_silence(stream, should_stop)
                    self.features.reset()
                    if frames is None:  # recording ke dauran cancel
                        return None
                    return sr.AudioData(b"".join(frames), self.SR, 2)
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()

    def record_command(self, should_stop=None, start_timeout: float = 8.0):
        """"Ji, boliye?" ke baad (naam ke foran baad wali usi baat-cheet mein): bolna shuru hone ka intezar (start_timeout
        second tak), phir khamoshi tak record. Wahi pyaudio raasta jo wait() ka hai (naya mic listener nahi). Har 80 ms
        should_stop() (mic band / ijazat gayi / likhi command): True ho to stream band aur None. Wapas: sr.AudioData, ya
        None (cancel, waqt khatam, ya kuch nahi bola): None kabhi recognize() ko nahi jata."""
        np, pa = self.np, pyaudio.PyAudio()
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=self.SR, input=True,
                         frames_per_buffer=self.CHUNK)
        try:
            level = max(recognizer.energy_threshold, 300)
            first = None
            for _ in range(int(max(0.0, float(start_timeout)) * self.SR / self.CHUNK)):
                if should_stop is not None and should_stop():
                    return None
                chunk = stream.read(self.CHUNK, exception_on_overflow=False)
                rms = np.sqrt(np.mean(np.frombuffer(chunk, dtype=np.int16).astype(np.float32) ** 2))
                if rms >= level:  # bolna shuru
                    first = chunk
                    break
            if first is None:  # waqt par kuch nahi bola
                return None
            frames = self._until_silence(stream, should_stop)
            if frames is None:
                return None
            return sr.AudioData(first + b"".join(frames), self.SR, 2)
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()

    def _drop_buffered(self, stream):
        """Mic ke buffer mein beep tak jama awaaz phenk do (recording beep ke BAAD se shuru ho)."""
        try:
            available = stream.get_read_available()
            if available > 0:
                stream.read(available, exception_on_overflow=False)
        except Exception:  # noqa: BLE001
            pass

    def _until_silence(self, stream, should_stop=None, max_seconds=10, silence_seconds=1.0, min_seconds=2.0):
        """Beep ke baad ka jumla record karo. Pehle 2 second hamesha (log ruk kar bolte hain), phir 1 second khamoshi par
        band. should_stop() sach ho jaye to None (cancel: ye recording kahin nahi jati)."""
        np = self.np
        frames, quiet = [], 0
        level = max(recognizer.energy_threshold, 300)
        for _ in range(int(max_seconds * self.SR / self.CHUNK)):
            if should_stop is not None and should_stop():
                return None
            chunk = stream.read(self.CHUNK, exception_on_overflow=False)
            frames.append(chunk)
            rms = np.sqrt(np.mean(np.frombuffer(chunk, dtype=np.int16).astype(np.float32) ** 2))
            quiet = quiet + 1 if rms < level else 0
            long_enough = len(frames) * self.CHUNK / self.SR >= min_seconds
            if long_enough and quiet * self.CHUNK / self.SR >= silence_seconds:
                break
        return frames


def load_wake_word():
    """LocalWakeWord, ya None. STT P-1: None ka matlab awaaz band (text-only); Google par har baat bhejne wala purana
    tareeqa kabhi fallback nahi. H1/M3: model ya zaroori files theek na hon to bhi None (koi download nahi)."""
    if CONFIG.get("wake_engine", "local") != "local":
        return None
    if not WAKE_MODEL_FILE.exists():
        print(f"(Note: '{NAME}' ka local model abhi nahi bana. TRAIN_WAKEWORD.bat chalayen. Tab tak awaaz band hai, "
              f"interface mein likh kar command dein.)")
        return None
    try:
        wake = LocalWakeWord()
        print(f"(Local wake word chal raha hai: sirf '{NAME}' aur beep ke baad ki command Google ko jayegi.)")
        return wake
    except WakeModelError as e:
        print(f"(Local wake word istemal nahi ho sakta: {e}. Is liye awaaz band hai: interface mein likhein.)")
        return None
    except Exception as e:
        print(f"(Local wake word load nahi hua ({type(e).__name__}), is liye awaaz band hai: interface mein likhein.)")
        return None
