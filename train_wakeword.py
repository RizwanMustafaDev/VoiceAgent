"""
"Huzaifa" wake word ko laptop par hi pehchanne ke liye model train karta hai.
-------------------------------------------------------------------------------
Ek dafa chalayen (TRAIN_WAKEWORD.bat). Takreeban 5 minute lagte hain:
  1. Aap 25 dafa "Huzaifa" bolenge
  2. Kuch jumle parhenge aur thori der khamosh rahenge (taake model seekhe kya naam NAHI hai)
  3. Microsoft ki awaazon se mazeed misaalein ban kar model train hoga
  4. Aakhir mein live test

Recordings  wakeword_data  folder mein save hoti hain. Dobara chalayen to purani
recordings rakhne ka option milta hai.
"""

import asyncio
import json
import os
import sys
import time
import wave
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent
DATA = BASE / "wakeword_data"
MODEL_FILE = DATA / "wakeword_model.npz"
SR = 16000
CLIP = 2 * SR            # model 2 second ki khirki dekhta hai (16 embedding frames)
CHUNK = 1280             # 80 ms

CONFIG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
NAME = CONFIG.get("assistant_name", "Huzaifa")
NAME_URDU = CONFIG.get("assistant_name_urdu", "حذیفہ")

N_POSITIVE = 40
THRESHOLDS = [round(t, 2) for t in np.arange(0.3, 0.91, 0.05)]
PATIENCE = 2  # score lagataar itne 80 ms tukron tak threshold se upar ho, tab naam mana jaye

READ_ALOUD = """Aaj mausam bohat acha hai, thori thandak bhi hai.
Hafiz sahab ne kaha ke huzoor, khana tayyar hai.
Khalifa sahab kal aayenge, un ke liye chai bana lena.
Ammi ne kaha safai kar lo, phir bazaar chalte hain.
Kal subah meeting hai, alarm laga dena aur WhatsApp check kar lena.
Ye gaana bohat pyara hai, awaaz thori barha do.
Hazir ho jao, hosla rakho, sab theek ho jayega.
Ali ko message karo ke main paanch baje aunga."""

# Model ko ye bhi sikhana hai ke kya naam NAHI hai: Huzaifa ke apne jawab aur milte julte alfaaz
TTS_NEGATIVE_TEXTS = [
    "Theek hai, WhatsApp khol raha hoon.", "Assalam o Alaikum! Main tayyar hoon.", "Ji, boliye?",
    "Message bhej diya.", "Yaad dahani: chai bani hai.", "Laptop tees second mein band ho jayega.",
    "Awaaz barha di.", "Screenshot le liya.", "Maaf kijiye, main samajh nahi saka.", "Allah Hafiz!",
    "Hafiza", "Huzoor", "Khalifa", "Zaifa", "Hazir", "Hosla", "Husain", "Sofia", "Hafsa", "Wafa",
    "Lahore mein abhi bees degree hai.", "Kal subah aath baje yaad dila dunga.",
    "حافظہ", "حضور", "خلیفہ", "حاضر", "حوصلہ", "حسین", "صفائی", "وفا",
    "آج موسم بہت اچھا ہے۔", "میں بازار جا رہا ہوں۔", "علی کو میسج کرو۔", "واٹس ایپ کھولو۔",
]
TTS_VOICES_URDU = ["ur-PK-AsadNeural", "ur-PK-UzmaNeural"]
TTS_VOICES_OTHER = ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural", "en-IN-PrabhatNeural", "en-IN-NeerjaNeural"]


# ----------------------------------------------------------------- audio helpers
def save_wav(path: Path, audio: np.ndarray):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(audio.astype(np.int16).tobytes())


def _save_wav_new(path: Path, audio: np.ndarray) -> bool:
    """save_wav jaisa hi, lekin SIRF nayi file: naam pehle se maujood ho to kuch na likho, False.
    ("xb" mode: check aur likhne ke beech bhi kisi file ke upar likhne ka mauqa nahi.)"""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        f = open(path, "xb")
    except FileExistsError:
        return False
    with f:
        with wave.open(f, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(audio.astype(np.int16).tobytes())
    return True


def _save_numbered(directory: Path, audio: np.ndarray) -> Path:
    """Agle khaali number par save (positive/: 00.wav ... 054.wav ...). Number maujood files ki GINTI se
    nahi, sab se bare maujood number se agla; wo naam bhi maujood ho to aage. Kisi file ke upar nahi likhta."""
    numbers = [int(f.stem) for f in directory.glob("*.wav") if f.stem.isdigit()]
    n = max(numbers, default=-1) + 1
    while True:
        path = directory / f"{n:03d}.wav"
        if _save_wav_new(path, audio):
            return path
        n += 1


def _save_named(directory: Path, stem: str, audio: np.ndarray) -> Path:
    """negative/ ki tay shuda recordings (reading/talking/silence). Naam maujood ho to stem_1, stem_2 ..."""
    path, n = directory / f"{stem}.wav", 0
    while not _save_wav_new(path, audio):
        n += 1
        path = directory / f"{stem}_{n}.wav"
    if n:
        print(f"   ({stem}.wav pehle se maujood thi, us ke upar likhne ke bajaye {path.name} mein save ki)")
    return path


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def record(seconds: float) -> np.ndarray:
    import pyaudio
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=SR, input=True, frames_per_buffer=CHUNK)
    frames = [stream.read(CHUNK, exception_on_overflow=False) for _ in range(int(seconds * SR / CHUNK))]
    stream.stop_stream()
    stream.close()
    pa.terminate()
    return np.frombuffer(b"".join(frames), dtype=np.int16)


def beep():
    try:
        import winsound
        winsound.Beep(880, 150)
    except Exception:
        pass


def speech_bounds(audio: np.ndarray):
    """Awaaz kahan se kahan tak hai (20 ms frames ki energy se). Awaaz na ho to None."""
    fr = 320
    n = len(audio) // fr
    if n < 5:
        return None
    rms = np.sqrt((audio[:n * fr].astype(np.float32).reshape(n, fr) ** 2).mean(axis=1))
    floor, peak = np.percentile(rms, 20), rms.max()
    if peak < max(floor * 4, 300):
        return None
    idx = np.where(rms > floor + 0.15 * (peak - floor))[0]
    return idx[0] * fr, (idx[-1] + 1) * fr


def background(n: int, bg: np.ndarray, rng) -> np.ndarray:
    """n samples ka kamre ka shor (khamoshi wali recording se), ya halka sa random shor."""
    if bg is not None and len(bg) > n:
        start = rng.integers(0, len(bg) - n)
        return bg[start:start + n].astype(np.float32)
    return rng.normal(0, 30, n).astype(np.float32)


def window_ending_at(audio: np.ndarray, end: int, bg, rng) -> np.ndarray:
    """2 second ki khirki jo `end` par khatam ho; kami ho to shor se bhar do."""
    audio = audio.astype(np.float32)
    start = end - CLIP
    left = background(max(0, -start), bg, rng)
    right = background(max(0, end - len(audio)), bg, rng)
    middle = audio[max(0, start):min(end, len(audio))]
    return np.concatenate([left, middle, right])[:CLIP]


def sliding_windows(audio: np.ndarray, hop: float = 0.25):
    step = int(hop * SR)
    return [audio[i:i + CLIP].astype(np.float32) for i in range(0, len(audio) - CLIP + 1, step)]


# ----------------------------------------------------------------- TTS (Microsoft awaazein)
async def _tts_bytes(text, voice, rate, pitch):
    import edge_tts
    data = b""
    async for chunk in edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).stream():
        if chunk["type"] == "audio":
            data += chunk["data"]
    return data


def tts(text: str, voice: str, rate="+0%", pitch="+0Hz"):
    """TTS ko 16 kHz audio mein badlo. Cache: wakeword_data/tts/. Na bane to None."""
    import hashlib
    import miniaudio
    key = hashlib.md5(f"{text}|{voice}|{rate}|{pitch}".encode("utf-8")).hexdigest()[:16]
    path = DATA / "tts" / f"{key}.wav"
    if path.exists():
        return load_wav(path)
    try:
        mp3 = asyncio.run(_tts_bytes(text, voice, rate, pitch))
        audio = np.frombuffer(miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16,
                                               nchannels=1, sample_rate=SR).samples, dtype=np.int16)
    except Exception:
        return None
    save_wav(path, audio)
    return audio


def tts_positives():
    out = []
    for voice in TTS_VOICES_URDU + TTS_VOICES_OTHER:
        text = NAME_URDU if voice.startswith("ur-") else NAME  # Urdu awaaz Roman naam nahi bolti
        combos = [(r, p) for r in ("-20%", "+0%", "+20%") for p in ("-8Hz", "+0Hz", "+8Hz")] + \
                 [(r, p) for r in ("-30%", "-10%", "+10%", "+30%") for p in ("-12Hz", "-4Hz", "+4Hz", "+12Hz")]
        for rate, pitch in combos:
            a = tts(text, voice, rate, pitch)
            if a is not None:
                out.append(a)
    return out


# ----------------------------------------------------------------- aam awaazon ka bara data
GENERIC_URL = "https://huggingface.co/datasets/davidscripka/openwakeword_features/resolve/main/validation_set_features.npy"
GENERIC_FILE = DATA / "generic_negatives.npy"


def generic_negatives():
    """openWakeWord ka public data: ~11 ghante ki aam awaazein (baatein, music, shor), features ki shakal
    mein (180 MB, ek dafa download). Pehla aadha training ke liye ('naam nahi'), doosra aadha sirf
    ye napne ke liye ke ghante mein kitne ghalat trigger hote hain. Na mile to (None, None)."""
    if not GENERIC_FILE.exists():
        print("(Aam awaazon ka data download ho raha hai, 180 MB, sirf ek dafa...)")
        try:
            import requests
            tmp = GENERIC_FILE.with_suffix(".part")
            with requests.get(GENERIC_URL, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            tmp.replace(GENERIC_FILE)
        except Exception as e:
            print(f"(Download nahi hua: {e}. Is ke baghair train kar raha hoon, ghalat trigger zyada honge.)")
            return None, None
    frames = np.load(GENERIC_FILE, mmap_mode="r")
    half = frames.shape[0] // 2
    train_frames = np.asarray(frames[:half])
    windows = np.stack([train_frames[i:i + 16].reshape(-1)
                        for i in range(0, len(train_frames) - 16, 6)]).astype(np.float32)
    return windows, np.asarray(frames[half:])


def false_per_hour(model: dict, frames: np.ndarray, patience: int = PATIENCE) -> dict:
    """Aam awaazon ke (training se alag) hisse par: har threshold par ghante mein kitne ghalat trigger."""
    s_all = []
    for start in range(0, len(frames) - 16, 20000):
        W = np.lib.stride_tricks.sliding_window_view(frames[start:start + 20015], (16, 96)).reshape(-1, 16 * 96)
        s_all.append(score(model, W.astype(np.float32)))
    s_all = np.concatenate(s_all)
    hours = len(frames) * 0.08 / 3600
    out = {}
    for t in THRESHOLDS:
        hits, run, last = 0, 0, -10 ** 9
        above = s_all >= t
        for i in np.flatnonzero(above):
            run = run + 1 if i - 1 >= 0 and above[i - 1] else 1
            if run >= patience and i - last > 19:
                hits, last = hits + 1, i
        out[t] = hits / hours
    return out


def tts_negatives():
    out = []
    for text in TTS_NEGATIVE_TEXTS:
        latin = text[0].isascii()
        voices = TTS_VOICES_URDU + (TTS_VOICES_OTHER[:2] if latin else [])
        for voice in voices:
            a = tts(text, voice)
            if a is not None:
                out.append(a)
    return out


# ----------------------------------------------------------------- data -> features
def build_examples(positives, negatives_long, negatives_short, bg, rng, augment=True, noise=None):
    """Recordings se 2 second ki misaalein banao. positive: naam khatam hone ke foran baad wali khirki.
    noise: peeche milane ke liye awaazein (na diya to negatives_long)."""
    X, y = [], []
    noise_pool = [a for a in (noise if noise is not None else negatives_long) if len(a) > CLIP]
    for a in positives:
        b = speech_bounds(a)
        if not b:
            continue
        for gain in ((1.0, 0.5) if augment else (1.0,)):
            for delay in (0.05, 0.15, 0.25, 0.35):
                w = window_ending_at(a * gain, b[1] + int(delay * SR), bg, rng)
                X.append(w)
                y.append(1)
        if augment and noise_pool:  # aahista/zor se, aur peeche TV/baatein chal rahi hon to bhi pehchane
            for gain in (0.3, 0.7, 1.5):
                for delay in (0.1, 0.25):
                    noise = noise_pool[rng.integers(len(noise_pool))]
                    start = rng.integers(0, len(noise) - CLIP)
                    w = window_ending_at(a * gain, b[1] + int(delay * SR), bg, rng)
                    X.append(w + rng.uniform(0.1, 0.4) * noise[start:start + CLIP])
                    y.append(1)
    for a in negatives_long:
        for w in sliding_windows(a):
            X.append(w)
            y.append(0)
    for a in negatives_short:
        b = speech_bounds(a) or (0, len(a))
        for delay in (0.1, 0.4, 1.0):
            X.append(window_ending_at(a, b[1] + int(delay * SR), bg, rng))
            y.append(0)
    X = np.clip(np.stack(X), -32768, 32767).astype(np.int16)
    return X, np.array(y)


_FEATURES = None


def embed(X: np.ndarray) -> np.ndarray:
    global _FEATURES
    from openwakeword.utils import AudioFeatures
    if _FEATURES is None:
        _FEATURES = AudioFeatures(inference_framework="onnx")
    E = _FEATURES.embed_clips(X, batch_size=64)        # (N, 16, 96)
    return E.reshape(len(E), -1).astype(np.float32)


def train(F: np.ndarray, y: np.ndarray):
    from sklearn.linear_model import LogisticRegression
    mean, std = F.mean(axis=0), F.std(axis=0) + 1e-6
    clf = LogisticRegression(C=0.5, class_weight="balanced", max_iter=3000)
    clf.fit((F - mean) / std, y)
    return {"coef": clf.coef_[0].astype(np.float32), "intercept": np.float32(clf.intercept_[0]),
            "mean": mean.astype(np.float32), "std": std.astype(np.float32)}


def score(model: dict, F: np.ndarray) -> np.ndarray:
    z = ((F - model["mean"]) / model["std"]) @ model["coef"] + model["intercept"]
    return 1 / (1 + np.exp(-z))




def stream_test(model: dict, names: list, talk: np.ndarray, patience: int = PATIENCE):
    """Asal istemal jaisa test: baaton ke beech naam, aur naam ke FORAN baad phir baatein
    (jaise "Huzaifa, WhatsApp kholo"). Lagataar chalao (80 ms ke tukde).
    Har threshold ke liye: kitne naam pakre, aur baaton mein kitne ghalat trigger."""
    from openwakeword.utils import AudioFeatures
    talk = talk.astype(np.float32)
    pieces, labels = [], []
    for j, a in enumerate(names):
        s = (j * 5 * SR) % max(1, len(talk) - 5 * SR)
        b = speech_bounds(a)
        name = a[:b[1] + int(0.15 * SR)] if b else a
        pieces += [talk[s:s + 5 * SR], name.astype(np.float32)]
        labels += ["talk", "name"]
    pieces.append(talk[:2 * SR])
    labels.append("talk")
    audio = np.clip(np.concatenate(pieces), -32768, 32767).astype(np.int16)
    bounds, p = [], 0
    for pc, lb in zip(pieces, labels):
        bounds.append((p, p + len(pc), lb))
        p += len(pc)
    feats = AudioFeatures(inference_framework="onnx")
    scores = []
    for c in range(0, len(audio) - CHUNK, CHUNK):
        feats(audio[c:c + CHUNK])
        if c >= 25 * CHUNK:
            scores.append((c + CHUNK, float(score(model, feats.get_features(16).reshape(1, -1))[0])))
    result = {}
    for t in THRESHOLDS:
        last, got, false, run = -10 ** 9, set(), 0, 0
        for pos, s in scores:
            run = run + 1 if s >= t else 0
            if run >= patience and pos - last > 1.5 * SR:
                last = pos
                # naam ke 1 second baad tak ka trigger usi naam ka (asal Huzaifa naam sunte hi sunna band kar deta hai)
                hit = [n for n, (a, b, lb) in enumerate(bounds) if lb == "name" and a <= pos < b + SR]
                if hit:
                    got.add(hit[0])
                else:
                    false += 1
        result[t] = (len(got), false)
    talk_seconds = sum(b - a for a, b, lb in bounds if lb == "talk") / SR
    return result, talk_seconds


def train_and_evaluate(user_pos, tts_pos, neg_long, neg_short, bg, val_talk=None, seed=0, extra_pos=()):
    """Aap ki recordings ko 5 hisson mein baari baari chhupa kar test karo (asal istemal jaisa),
    us se threshold chuno, phir saare data par final model banao.
    extra_pos: live test se mili tayyar 2 s khirkiyan jin ke aakhir mein naam hai."""
    rng = np.random.default_rng(seed)
    print("(Features bana raha hoon...)")
    live_pos_F = []
    if len(extra_pos):
        live_pos_F = [embed(np.clip(np.stack(extra_pos), -32768, 32767).astype(np.int16))]
    user_F = []                                       # har recording ki misaalein alag
    for a in user_pos:
        X, _ = build_examples([a], [], [], bg, rng, noise=neg_long)
        user_F.append(embed(X) if len(X) else np.zeros((0, 16 * 96), np.float32))
    Xo, yo = build_examples(tts_pos, neg_long, neg_short, bg, rng)
    Fo = embed(Xo)
    generic_W, generic_test = generic_negatives()
    generic_neg = [generic_W] if generic_W is not None else []

    def fit(skip=(), extra_neg=None):
        P = [f for i, f in enumerate(user_F) if i not in skip] + live_pos_F
        N = generic_neg + ([extra_neg] if extra_neg is not None else [])
        F = np.vstack(P + [Fo] + N)
        y = np.concatenate([np.ones(sum(len(f) for f in P)), yo, np.zeros(sum(len(n) for n in N))])
        return train(F, y)

    totals = {t: [0, 0] for t in THRESHOLDS}
    n_names, talk_sec = 0, 0.0
    if val_talk is not None and len(user_pos) >= 5:
        for k, idx in enumerate(np.array_split(np.arange(len(user_pos)), 5)):
            print(f"(Test {k + 1}/5...)")
            res, secs = stream_test(fit(skip=set(idx)), [user_pos[i] for i in idx], val_talk)
            for t, (hit, false) in res.items():
                totals[t][0] += hit
                totals[t][1] += false
            n_names += len(idx)
            talk_sec += secs

    # Final model: test wali baatein bhi "naam nahi" ki misaal ke taur par shamil
    talk_F = None
    if val_talk is not None and len(val_talk) > CLIP:
        talk_F = embed(np.stack(sliding_windows(val_talk)).astype(np.int16))
    final = fit(extra_neg=talk_F)
    fph = false_per_hour(final, generic_test) if generic_test is not None else {t: float("nan") for t in THRESHOLDS}

    if n_names:
        # Naam chhootna zyada bura hai; ghalat trigger ko Google pakar leta hai (bas thori audio Google
        # ko jati hai, purana tareeqa to HAR baat bhejta tha). Jin thresholds par aam awaazon mein ghante
        # mein 100 se kam ghalat trigger hon, un mein se jo sab se zyada naam pakre (barabar hon to kam
        # ghalat trigger wala).
        ok = [t for t in THRESHOLDS if not fph[t] > 100] or [min(THRESHOLDS, key=lambda t: fph[t])]
        best = max(ok, key=lambda t: (totals[t][0], -totals[t][1], -fph[t] if fph[t] == fph[t] else 0))
        recall, false = totals[best][0] / n_names, totals[best][1]
    else:
        best, recall, false = 0.6, float("nan"), float("nan")
    final["threshold"] = np.float32(best)
    final["patience"] = np.int32(PATIENCE)
    return final, {"threshold": best, "recall": recall, "false": false, "names": n_names,
                   "talk_minutes": talk_sec / 60, "table": totals, "false_per_hour": fph}


# ----------------------------------------------------------------- live test
def live_test(model: dict, seconds: int = 25):
    import pyaudio
    from openwakeword.utils import AudioFeatures
    feats = AudioFeatures(inference_framework="onnx")
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=SR, input=True, frames_per_buffer=CHUNK)
    last, hits, n, run = 0.0, 0, 0, 0
    patience = int(model.get("patience", PATIENCE))
    end = time.time() + seconds
    while time.time() < end:
        feats(np.frombuffer(stream.read(CHUNK, exception_on_overflow=False), dtype=np.int16))
        n += 1
        if n < 25:
            continue
        s = float(score(model, feats.get_features(16).reshape(1, -1))[0])
        run = run + 1 if s >= model["threshold"] else 0
        if run >= patience and time.time() - last > 1.5:
            hits += 1
            last = time.time()
            print(f"   ✓ Naam suna! ({hits})  score {s:.2f}")
    stream.stop_stream()
    stream.close()
    pa.terminate()
    return hits


# ----------------------------------------------------------------- main
NAME_STYLES = ["normal", "aahista", "zor se", "thora door se (1-2 qadam peeche ho kar)", "jaldi mein",
               "aaram se, khench kar", "jaise kisi ko doosre kamre se pukaar rahe hon", "thake hue andaaz mein",
               "muskurate hue", "mic ki taraf mun kiye baghair (side mein dekh kar)"]


def report(stats: dict):
    t = stats["threshold"]
    if stats["names"]:
        print(f"   Test: aap ki {stats['names']} recordings (har ek model se chhupa kar) mein se "
              f"{round(stats['recall'] * stats['names'])} dafa naam pehchana.")
        print(f"         {stats['talk_minutes']:.1f} minute ki aap ki baaton mein {stats['false']} ghalat trigger.")
    fph = stats.get("false_per_hour", {}).get(t, float("nan"))
    if fph == fph:
        print(f"         Aam awaazon (baatein, TV, music) par: ghante mein ~{fph:.0f} ghalat trigger. Threshold: {t}")
    if stats["names"] and stats["recall"] < 0.8:
        print("   ⚠ Naam kabhi kabhi chhoot sakta hai. Mazeed naam record karne se ye behtar hota hai "
              "(TRAIN_WAKEWORD.bat, purani recordings rakhein, '30 aur' par haan).")


def record_names(n: int):
    """n naam record karo, har dafa alag andaaz mein. Purani recordings ke baad agle khaali number par save
    (kisi maujood recording ke upar kabhi nahi)."""
    pos_dir = DATA / "positive"
    pos_dir.mkdir(parents=True, exist_ok=True)
    print(f"   Har beep ke baad ek dafa '{NAME}' kahen, jis andaaz mein likha ho.")
    ask("   Tayyar hon to Enter dabayen...")
    i = 0
    while i < n:
        style = NAME_STYLES[i % len(NAME_STYLES)]
        print(f"   ({i + 1}/{n}) '{NAME}'  —  {style}")
        beep()
        a = record(2.5)
        if not speech_bounds(a):
            print("   Awaaz nahi aayi, dobara...")
            continue
        _save_numbered(pos_dir, a)
        i += 1
        time.sleep(0.3)


def ask(q: str) -> str:
    try:
        return input(q).strip().lower()
    except EOFError:
        return ""


def archive_old_recordings(pos_dir: Path, neg_dir: Path) -> bool:
    """positive/ aur negative/ ki .wav recordings ko wakeword_data/purani_<waqt>/ mein MOVE karo (delete nahi).
    Koi bhi file move na ho sake to jo move ho chuki thin unhein wapas laao aur False (training ruk jaye)."""
    files = [(f, "positive") for f in sorted(pos_dir.glob("*.wav"))] + \
            [(f, "negative") for f in sorted(neg_dir.glob("*.wav"))]
    if not files:
        return True
    stamp = time.strftime("%Y%m%d_%H%M%S")
    archive = DATA / f"purani_{stamp}"
    n = 1
    while archive.exists():  # pehle se ho to us ke upar nahi, naya naam
        archive = DATA / f"purani_{stamp}_{n}"
        n += 1
    moved = []
    try:
        for sub in ("positive", "negative"):
            (archive / sub).mkdir(parents=True, exist_ok=False)
        for f, sub in files:
            dest = archive / sub / f.name
            if dest.exists():
                raise FileExistsError(f"{dest} pehle se maujood hai")
            f.rename(dest)  # wohi drive: seedha move; Windows maujood file ke upar nahi likhta
            moved.append((f, dest))
    except Exception as e:
        print(f"\n   Purani recordings alag folder mein nahi rakh saka: {e}")
        for original, dest in reversed(moved):  # jo move ho chuki thin, wapas apni jagah
            try:
                dest.rename(original)
            except Exception as e2:
                print(f"   Ye file wapas nahi la saka (mehfooz hai, yahan hai): {dest}  ({e2})")
        return False
    print(f"   {len(files)} purani recordings yahan mehfooz kar di: {archive}")
    return True


def main():
    print("=" * 60)
    print(f"  '{NAME}' wake word training")
    print("=" * 60)
    from openwakeword.utils import download_models
    download_models(model_names=["__sirf_buniyadi_models__"])  # melspectrogram + embedding (agar pehle se na hon)
    pos_dir, neg_dir = DATA / "positive", DATA / "negative"
    old = sorted(pos_dir.glob("*.wav"))
    if old:
        # Default: purani recordings RAKHO. Sirf saaf "nahi" / "naya" par alag folder mein (delete kabhi nahi).
        answer = ask(f"\nPichli {len(old)} recordings mili hain. Unhein rakhun?\n"
                     f"   (Enter ya 'haan' = rakho,  'naya' ya 'nahi' = purani alag folder mein rakh kar naye sire se): ")
        if answer in ("nahi", "naya"):
            if not archive_old_recordings(pos_dir, neg_dir):
                print("\nHifazat ke liye training rok di. Purani recordings apni jagah (ya upar likhe folder mein) mehfooz hain.")
                return
            old = []
        elif answer not in ("", "haan", "han", "h", "y", "yes", "ji"):
            print(f"   '{answer}' samajh nahi aaya, is liye purani recordings rakh raha hoon.")
    elif any(neg_dir.glob("*.wav")):
        # Naam wali recordings nahi, lekin baaton wali hain: nayi recording un ke upar likhi jati, pehle alag rakho
        print("\nPurani baaton wali recordings mili hain. Nayi recording se pehle unhein alag folder mein rakh raha hoon.")
        if not archive_old_recordings(pos_dir, neg_dir):
            print("\nHifazat ke liye training rok di. Purani recordings apni jagah (ya upar likhe folder mein) mehfooz hain.")
            return

    if old and len(old) < 60 and ask(
            f"\nAbhi {len(old)} naam recorded hain. 30 aur record karun? Model ke liye ye sab se zyada faidemand hai, "
            f"takreeban 2 minute (haan/nahi): ") in ("haan", "han", "h", "y", "yes", "ji"):
        record_names(30)

    if not old:
        print(f"\n1) Ab {N_POSITIVE} dafa '{NAME}' kahna hai. Har beep ke baad foran ek dafa naam bolein.")
        record_names(N_POSITIVE)

        print("\n2) Ab ye jumle aaram se parhein (naam NAHI lena). 40 second recording hogi:\n")
        print(READ_ALOUD)
        ask("\n   Tayyar hon to Enter dabayen...")
        beep()
        _save_named(neg_dir, "reading", record(40))
        print("   Shukriya! Ab 45 second apni marzi se koi bhi baat karein (naam NAHI lena)...")
        beep()
        _save_named(neg_dir, "talking", record(45))
        print("   Ab 10 second bilkul khamosh rahein...")
        beep()
        _save_named(neg_dir, "silence", record(10))
        beep()

    print("\n3) Microsoft ki awaazon se misaalein aur aam awaazon ka data tayyar kar raha hoon (internet chahiye),")
    print("   phir model banega. 5-10 minute lag sakte hain...")
    model, stats = retrain()
    print(f"\n   Model save ho gaya: {MODEL_FILE}")
    report(stats)

    print(f"\n4) Live test ({9 * STEP_SECONDS} second): har hisse mein screen wala jumla bolein.")
    ask("   Tayyar hon to Enter dabayen...")
    guided_test(model)
    print("   (Agar ghalat trigger zyada hon to TEST_WAKEWORD.bat chala kar 'haan' kahen, model behtar ho jayega.)")
    t = float(model["threshold"])
    print("\nMukammal! Ab START_JARVIS.bat chalayen. Agar naam baar baar chhoot jaye to config.json mein")
    print(f'"wakeword_threshold" ko {max(0.3, t - 0.1):.2f} kar dein; agar bina naam ke bhi trigger ho to {min(0.95, t + 0.1):.2f}.')


LIVE_DIR = DATA / "live"
LIVE_VERSION = 2          # purane (v1) sessions training mein istemal nahi hote: un ki baaton mein naam aa gaya tha
STEP_SECONDS = 8
TALK_LINES = [
    "Aaj mausam acha hai, shaam ko bahar chalte hain.",
    "Mujhe chai pasand hai, lekin aaj coffee piyunga.",
    "Kal bazaar se sabzi aur phal le kar aana hai.",
    "Ye kitaab bohat dilchasp hai, zaroor parhna.",
    "Bachon ka imtihan agle hafte shuru ho raha hai.",
    "Gaari ki service karwani hai, kal workshop jaunga.",
]
NAME_LINES = ["WhatsApp kholo", "awaaz barha do", "mausam batao", "time kya hua hai", "YouTube kholo", "screenshot lo"]


def guided_test(model: dict, n_names: int = 4):
    """Screen par hidayat: 'parhein' wale hisse mein diya gaya jumla (naam ke baghair), 'kahen' wale
    hisse mein "Huzaifa, <command>". Audio aur triggers save hote hain, taake pata chale ghalat trigger
    kahan se aaye, aur in se model behtar ho sake."""
    import random
    import pyaudio
    from openwakeword.utils import AudioFeatures
    thr = float(model["threshold"])
    patience = int(model.get("patience", PATIENCE))
    talks, names = random.sample(TALK_LINES, n_names + 1), random.sample(NAME_LINES, n_names)
    steps = []
    for i in range(n_names):
        steps += [("talk", talks[i]), ("name", f"{NAME}, {names[i]}")]
    steps.append(("talk", talks[-1]))
    feats = AudioFeatures(inference_framework="onnx")
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=SR, input=True, frames_per_buffer=CHUNK)
    chunks, hits, step, last, run = [], [], -1, -99.0, 0
    for i in range(int(len(steps) * STEP_SECONDS * SR / CHUNK)):
        t = i * CHUNK / SR
        k = min(int(t // STEP_SECONDS), len(steps) - 1)
        if k != step:
            step = k
            kind, text = steps[k]
            label = "Ye jumla parhein (naam NAHI)" if kind == "talk" else "Ab ye kahen"
            print(f'\n[{k + 1}/{len(steps)}] {label}:   "{text}"')
        chunk = stream.read(CHUNK, exception_on_overflow=False)
        chunks.append(chunk)
        feats(np.frombuffer(chunk, dtype=np.int16))
        if i < 25:
            continue
        s = float(score(model, feats.get_features(16).reshape(1, -1))[0])
        run = run + 1 if s >= thr else 0
        if run >= patience and t - last > 1.5:
            last = t
            hits.append((round(t + CHUNK / SR, 2), round(s, 2)))
            print(f"   ✓ Naam suna  (score {s:.2f})")
    stream.stop_stream()
    stream.close()
    pa.terminate()

    # Har trigger kis hisse ka hai. Naam wale hisse ke foran baad (1.5 s) wala usi naam ka.
    caught, dupes, false = set(), 0, 0
    for t, s in hits:
        k = min(int(t // STEP_SECONDS), len(steps) - 1)
        if steps[k][0] == "talk" and k > 0 and t - k * STEP_SECONDS < 1.5:
            k -= 1
        if steps[k][0] == "name":
            dupes += k in caught
            caught.add(k)
        else:
            false += 1
    print(f"\nNateeja: {n_names} mein se {len(caught)} dafa naam pakra. "
          f"Ek hi naam par extra trigger: {dupes}. Parhne wale jumlon par ghalat trigger: {false}.")

    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    save_wav(LIVE_DIR / f"{stamp}.wav", np.frombuffer(b"".join(chunks), dtype=np.int16))
    (LIVE_DIR / f"{stamp}.json").write_text(json.dumps(
        {"v": LIVE_VERSION, "steps": [s[0] for s in steps], "texts": [s[1] for s in steps],
         "step_seconds": STEP_SECONDS, "threshold": thr, "hits": hits,
         "caught": len(caught), "duplicates": dupes, "false": false}, indent=1), encoding="utf-8")
    return len(caught), dupes, false


def _live_sessions():
    for meta_file in sorted(LIVE_DIR.glob("*.json")):
        wav = meta_file.with_suffix(".wav")
        if not wav.exists():
            continue
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if meta.get("v") != LIVE_VERSION:
            continue
        yield meta, load_wav(wav)


def live_negatives():
    """'Parhein' wale hisse (naam ke baghair jumle) = aap ki asal awaaz mein 'naam nahi' misaalein.
    Shuru ke 2.5 s chhor do: pichle hisse ka naam der se bola gaya ho sakta hai."""
    out = []
    for meta, audio in _live_sessions():
        sec = meta["step_seconds"]
        for k, kind in enumerate(meta["steps"]):
            if kind == "talk":
                seg = audio[int((k * sec + (2.5 if k else 0)) * SR):int((k + 1) * sec * SR)]
                if len(seg) > CLIP:
                    out.append(seg)
    return out


def live_name_clips(model: dict):
    """'Kahen' wale hisse: model jahan sab se zyada 'Huzaifa' samjhe, wahan khatam hone wali 2 s khirki.
    Agar model ko wahan naam ka koi ishara hi na mile (score < 0.2) to wo hissa chhor do."""
    out = []
    for meta, audio in _live_sessions():
        sec = meta["step_seconds"]
        for k, kind in enumerate(meta["steps"]):
            if kind != "name":
                continue
            start = int(k * sec * SR)
            ends = range(start + int(1.5 * SR), start + int(5.5 * SR), CHUNK)
            wins = [audio[e - CLIP:e] for e in ends if e - CLIP >= 0 and e <= len(audio)]
            if not wins:
                continue
            s = score(model, embed(np.stack(wins).astype(np.int16)))
            best = int(np.argmax(s))
            if s[best] >= 0.2:
                for d in (-1, 0, 1):
                    out.append(wins[min(max(best + d, 0), len(wins) - 1)])
    return out


def retrain(use_live=True):
    """Mojooda recordings (aur live test) se model dobara banao, bina naya record kiye."""
    pos_dir, neg_dir = DATA / "positive", DATA / "negative"
    positives = [load_wav(f) for f in sorted(pos_dir.glob("*.wav"))]
    silence = load_wav(neg_dir / "silence.wav") if (neg_dir / "silence.wav").exists() else None
    talk_file = neg_dir / "talking.wav"
    val_talk = load_wav(talk_file) if talk_file.exists() else None
    neg_train = [load_wav(f) for f in sorted(neg_dir.glob("*.wav")) if f != talk_file]
    # Training se PEHLE purane model ki copy. Na ban sake to training hi nahi (purana model waisa hi rahe).
    backup_model()
    extra_pos = []
    if use_live:
        neg_train += live_negatives()
        if MODEL_FILE.exists():
            extra_pos = live_name_clips(dict(np.load(MODEL_FILE)))
    model, stats = train_and_evaluate(positives, tts_positives(), neg_train, tts_negatives(), silence,
                                      val_talk, extra_pos=extra_pos)
    save_model_safely(model)
    return model, stats


MODEL_BACKUP_DIR = DATA / "model_backups"
MODEL_KEYS = ("coef", "intercept", "mean", "std", "threshold", "patience")


class ModelSafetyError(RuntimeError):
    """Model ki hifazat ka masla: purana model nahi chhua gaya."""


def backup_model():
    """Maujood model ki COPY wakeword_data/model_backups/wakeword_model_<waqt>.npz mein (purane backups
    kabhi nahi hatte, kisi ke upar nahi likhta). Pehli dafa (model nahi) to kuch nahi. Copy na bane to error."""
    if not MODEL_FILE.exists():
        return None
    stamp = time.strftime("%Y%m%d_%H%M%S")
    try:
        MODEL_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        data = MODEL_FILE.read_bytes()
        n = 0
        while True:
            dest = MODEL_BACKUP_DIR / (f"wakeword_model_{stamp}.npz" if n == 0 else f"wakeword_model_{stamp}_{n}.npz")
            try:
                with open(dest, "xb") as f:  # sirf nayi file: pehle ke backup ke upar kabhi nahi
                    f.write(data)
                break
            except FileExistsError:
                n += 1
        if dest.stat().st_size != len(data):
            raise OSError(f"backup ka size theek nahi: {dest}")
    except Exception as e:
        raise ModelSafetyError(f"Purane model ka backup nahi ban saka ({e}). Hifazat ke liye training rok di; "
                               f"purana model waisa hi hai.") from e
    print(f"   Purane model ka backup: {dest}")
    return dest


def save_model_safely(model: dict):
    """Naya model pehle alag temp file mein, phir dobara khol kar jaanch, phir hi os.replace se purane ki
    jagah (atomic). Kisi bhi qadam par masla ho to sirf apni temp file hatao; purana model bilkul unchanged."""
    tmp = DATA / f"wakeword_model.new_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}.npz"
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with open(tmp, "xb") as f:  # file object: np.savez naam ke aage .npz nahi jorta
            np.savez(f, **model)
        with np.load(tmp) as check:  # jaanch: saari cheezein maujood aur aapas mein milti hon
            missing = [k for k in MODEL_KEYS if k not in check.files]
            if missing:
                raise ValueError(f"naye model mein ye nahi: {missing}")
            if not (check["coef"].shape == check["mean"].shape == check["std"].shape) or check["coef"].size == 0:
                raise ValueError("naye model ki shakal theek nahi")
        os.replace(tmp, MODEL_FILE)  # wohi folder: purana model ek hi qadam mein badalta hai
    except Exception as e:
        try:
            if tmp.exists():
                tmp.unlink()  # sirf apni banayi hui temp file
        except OSError:
            pass
        raise ModelSafetyError(f"Naya model save nahi ho saka ({e}). Purana model waisa hi hai.") from e


def only_live_test():
    if not MODEL_FILE.exists():
        print("Model abhi nahi bana. Pehle TRAIN_WAKEWORD.bat chalayen.")
        return
    model = dict(np.load(MODEL_FILE))
    if CONFIG.get("wakeword_threshold"):
        model["threshold"] = np.float32(CONFIG["wakeword_threshold"])
    print(f"Threshold: {float(model['threshold']):.2f}")
    print(f"Test {9 * STEP_SECONDS} second ka hai. Har hisse mein screen par jo jumla aaye, wohi bolein:")
    print(f"'parhein' wale jumle mein naam nahi hai, 'kahen' wale mein '{NAME}' aur ek command hai.")
    ask("Tayyar hon to Enter dabayen...")
    caught, dupes, false = guided_test(model)
    if false + (4 - caught) > 0:
        print("\nSirf tab 'haan' kahen jab aap ne screen wale jumle hi bole hon (parhne wale jumlon mein naam nahi liya).")
        if ask("Kya is test se model ko behtar kar dun? Takreeban 5 minute lagenge (haan/nahi): ") \
                in ("haan", "han", "h", "y", "yes", "ji"):
            print("\nModel dobara bana raha hoon...")
            model, stats = retrain()
            print("Ho gaya.")
            report(stats)
            print("Ab TEST_WAKEWORD.bat dobara chala kar dekhein.")


HUZAIFA_MUTEX_NAME = "Local\\HuzaifaVoiceAssistant_SingleInstance"  # bilkul wohi naam jo jarvis.py banata hai


def huzaifa_running():
    """Huzaifa (jarvis.py) chal raha hai? Sirf DEKHTA hai (OpenMutexW), mutex banata ya leta nahi.
    True = chal raha hai, False = nahi chal raha, None = pakka pata nahi chala (fail-closed: training nahi)."""
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_wchar_p]
        k32.OpenMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        ctypes.set_last_error(0)
        handle = k32.OpenMutexW(0x00100000, False, HUZAIFA_MUTEX_NAME)  # SYNCHRONIZE: sirf kholna, lena nahi
        if handle:
            k32.CloseHandle(handle)  # foran band: is script ki wajah se mutex zinda na rahe
            return True
        error = ctypes.get_last_error()
        if error == 2:  # ERROR_FILE_NOT_FOUND: mutex nahi, yani Huzaifa nahi chal raha
            return False
        print(f"(Huzaifa chal raha hai ya nahi, pata nahi chala: Windows error {error})")
        return None
    except Exception as e:
        print(f"(Huzaifa chal raha hai ya nahi, pata nahi chala: {e})")
        return None


if __name__ == "__main__":
    try:
        # Sab se pehle (mic, recording, download se pehle): Huzaifa chal raha ho to us ke sath mic na baantein,
        # aur guided test ke "Huzaifa, ..." jumle Huzaifa asal mein na chala de.
        running = huzaifa_running()
        if running is not False:
            if running:
                print(f"\n{NAME} abhi chal raha hai. Training ya test se pehle {NAME} ki window band karein,")
                print("phir ye dobara chalayen.")
            else:
                print("\nHifazat ke liye training/test shuru nahi kiya. Pehle Huzaifa band hai ye pakka karein, phir dobara chalayen.")
            sys.exit(1)
        if "--live-test" in sys.argv:
            only_live_test()
        else:
            main()
    except KeyboardInterrupt:
        print("\nRok diya.")
    except Exception as e:
        print(f"\nMasla aa gaya: {e}")
        sys.exit(1)
