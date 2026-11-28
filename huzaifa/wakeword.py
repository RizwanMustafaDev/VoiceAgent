"""Local wake word (openWakeWord): laptop par hi naam sunna, phir poora jumla record karke wapas dena.

Import par koi kaam nahi: sirf WAKE_MODEL_FILE (ek path), LocalWakeWord class aur load_wake_word() banti hain.
Model, numpy aur openwakeword sirf LocalWakeWord() banne par (load_wake_word() ke andar) load hote hain;
microphone sirf wait() bulane par khulta hai. Ye module model ya recordings ko kabhi likhta, hatata ya
badalta nahi (sirf np.load se parhta hai).

recognizer: naya nahi banta; huzaifa.speech wala wahi EK shared object import hota hai (_until_silence us ka
energy_threshold parhta hai, jo main() ki calibration se set hota hai).

Dependency sirf neeche ki taraf: config, speech. Koi Huzaifa module is file ko import nahi karta (sirf
jarvis.py), aur ye jarvis.py ko import nahi karta.
"""

from collections import deque

import pyaudio
import speech_recognition as sr

from huzaifa.config import BASE, CONFIG, NAME
from huzaifa.speech import recognizer

# ----------------------------------------------------------------- local wake word
WAKE_MODEL_FILE = BASE / "wakeword_data" / "wakeword_model.npz"


class LocalWakeWord:
    """Laptop par hi naam sunta hai (openWakeWord). Sirf naam sunne ke baad audio Google ko jata hai.
    Model TRAIN_WAKEWORD.bat se banta hai."""
    SR, CHUNK = 16000, 1280  # 80 ms

    def __init__(self):
        import numpy as np
        from openwakeword.utils import AudioFeatures, download_models
        download_models(model_names=["__sirf_buniyadi_models__"])  # pehle se hon to kuch nahi karta
        self.np = np
        m = np.load(WAKE_MODEL_FILE)
        self.coef, self.intercept, self.mean, self.std = m["coef"], m["intercept"], m["mean"], m["std"]
        self.threshold = float(CONFIG.get("wakeword_threshold") or m["threshold"])
        # score lagataar itne 80 ms tukron tak upar rahe tab naam mano (akeli spike ghalat trigger hoti hai)
        self.patience = int(m["patience"]) if "patience" in m.files else 1
        self.features = AudioFeatures(inference_framework="onnx")

    def score(self) -> float:
        x = self.features.get_features(16).reshape(-1)
        z = float(((x - self.mean) / self.std) @ self.coef + self.intercept)
        return 1 / (1 + self.np.exp(-z))

    def wait(self) -> sr.AudioData:
        """Naam sunne tak intezar karo, phir poora jumla (naam samet) record karke wapas do."""
        np, pa = self.np, pyaudio.PyAudio()
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=self.SR, input=True,
                         frames_per_buffer=self.CHUNK)
        self.features.reset()
        pre_roll = deque(maxlen=int(2.5 * self.SR / self.CHUNK))  # naam se pehle ke 2.5 second
        try:
            n, run = 0, 0
            while True:
                chunk = stream.read(self.CHUNK, exception_on_overflow=False)
                pre_roll.append(chunk)
                self.features(np.frombuffer(chunk, dtype=np.int16))
                n += 1
                s = self.score() if n > 25 else 0.0
                run = run + 1 if s >= self.threshold else 0
                if run >= self.patience:
                    print(f"\n(Naam suna, score {s:.2f} / threshold {self.threshold:.2f}, sun raha hoon...)")
                    frames = list(pre_roll) + self._until_silence(stream)
                    return sr.AudioData(b"".join(frames), self.SR, 2)
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()

    def _until_silence(self, stream, max_seconds=10, silence_seconds=1.0, min_seconds=2.0) -> list:
        """Naam ke baad ka jumla record karo. Pehle 2 second hamesha (log naam ke baad ruk kar
        bolte hain), phir 1 second khamoshi par band."""
        np = self.np
        frames, quiet = [], 0
        level = max(recognizer.energy_threshold, 300)
        for _ in range(int(max_seconds * self.SR / self.CHUNK)):
            chunk = stream.read(self.CHUNK, exception_on_overflow=False)
            frames.append(chunk)
            rms = np.sqrt(np.mean(np.frombuffer(chunk, dtype=np.int16).astype(np.float32) ** 2))
            quiet = quiet + 1 if rms < level else 0
            long_enough = len(frames) * self.CHUNK / self.SR >= min_seconds
            if long_enough and quiet * self.CHUNK / self.SR >= silence_seconds:
                break
        return frames


def load_wake_word():
    if CONFIG.get("wake_engine", "local") != "local":
        return None
    if not WAKE_MODEL_FILE.exists():
        print(f"(Note: '{NAME}' ka local model abhi nahi bana. TRAIN_WAKEWORD.bat chalayen, "
              f"taake har baat Google ko na jaye. Abhi purana tareeqa chal raha hai.)")
        return None
    try:
        wake = LocalWakeWord()
        print(f"(Local wake word chal raha hai: sirf '{NAME}' sunne ke baad awaaz Google ko jayegi.)")
        return wake
    except Exception as e:
        print(f"(Local wake word load nahi hua, purana tareeqa chal raha hai: {e})")
        return None
