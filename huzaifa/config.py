"""config.json se settings (Huzaifa ka configuration).

Sirf parhta hai, kuch likhta nahi. pyautogui, ctypes ya koi aur bhari cheez yahan import nahi hoti, taake
jarvis.py mein import ki tarteeb (pyautogui ki DPI awareness, Windows API restype) bilkul pehle jaisi rahe.
"""

import json
import sys
from pathlib import Path

# Project ka root folder (jahan jarvis.py, config.json, contacts.json, reminders.json, logs/, wakeword_data/
# hain), huzaifa/ folder NAHI. Ye file huzaifa/config.py hai, is liye do qadam upar.
BASE = Path(__file__).resolve().parent.parent
CONFIG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))

NAME = CONFIG.get("assistant_name", "Jarvis")
WAKE_WORDS = [w.lower() for w in CONFIG.get("wake_words", ["jarvis"])]
LANG = CONFIG.get("speech_language", "ur-PK")
OLLAMA_URL = CONFIG.get("ollama_url", "http://localhost:11434")
MODEL = CONFIG.get("ollama_model", "qwen2.5:3b")
CONFIRM = CONFIG.get("confirm_before_send", True)
TEXT_MODE = "--text" in sys.argv

TTS_ENGINE = CONFIG.get("tts_engine", "edge")          # "edge" = Urdu awaaz (internet), "windows" = offline
TTS_VOICE = CONFIG.get("tts_voice", "ur-PK-AsadNeural")
TTS_RATE = CONFIG.get("tts_rate", "+0%")              # tez: "+15%", aahista: "-10%"
