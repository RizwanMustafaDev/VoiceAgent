"""Ollama ke baghair chalne wali chand seedhi commands: bola gaya poora jumla tay shuda list se bilkul mile to
wahi plan lautao jo Ollama deta ({"action": ...}); warna None (phir command pehle ki tarah Ollama ko jaye).

Sirf ye kaam (koi azad text, URL, naam, message ya number nahi):
- WhatsApp kholna            -> {"action": "whatsapp_open"}
- Chrome / Notepad kholna    -> {"action": "open_app", "app": "chrome" | "notepad"}  (app APP_COMMANDS mein ho)
- Laptop / computer lock     -> {"action": "power", "mode": "lock"}
- YouTube kholna / chalana   -> {"action": "youtube", "query": "", "play": False}  (query hamesha khaali)
- Qadam C (_SIMPLE): battery, brightness barhao/kam, desktop dikhao, downloads kholo, dark/light mode,
  screenshot, wifi/bluetooth settings, aaj ka khulasa / good morning (sab tay shuda plan, koi azad text nahi)

Matching: normalize karke (chhote harf, punctuation aur ghaib harf hata kar, faalto spaces, aur sirf "please",
"zara", "ذرا", "جی" hata kar) POORA jumla list ke kisi jumle ke barabar ho. Substring/hissa match kabhi nahi:
"chrome kholo aur google karo" -> None.

Ye module koi kaam khud nahi chalata, koi confirm nahi poochta aur koi handler nahi banata: sirf plan deta hai.
Plan jarvis.py ke run() ke usi raaste se guzarta hai (ALLOWED_ACTIONS, hifazati shartein, fixed_reply, aur
whatsapp_open() / open_app() / power()). Import par sirf phrase ki list banti hai; koi file, network ya Windows
API nahi chhua jata. Dependency: huzaifa.actions.system.APP_COMMANDS aur huzaifa.common.normalize_text (jarvis.py ko
import nahi karta).
"""

from huzaifa.actions.system import APP_COMMANDS
# Batch A: normalize ab huzaifa/common.py mein (public normalize_text; routine aur relay bhi wahi istemal karte hain).
# Is file ke andar purana naam _normalize hi rakha (andar ka code wese hi).
from huzaifa.common import normalize_text as _normalize

# Kaam ke alfaaz (Roman aur Urdu likhai). Google ur-PK aksar brand ka naam Latin mein aur baaqi Urdu mein
# likhta hai ("WhatsApp کھولو"), is liye Roman naam + Urdu fail bhi list mein hai.
_OPEN_VERBS_ROMAN = ("kholo", "khol do", "khol", "open karo", "open kar do", "open", "chalao", "chala do")
_OPEN_VERBS_URDU = ("کھولو", "کھول دو", "کھول", "اوپن کرو", "اوپن کر دو", "اوپن", "چلاؤ", "چلا دو")
_LOCK_VERBS_ROMAN = ("lock karo", "lock kar do", "lock")
_LOCK_VERBS_URDU = ("لاک کرو", "لاک کر دو", "لاک")

# (Roman naam, Urdu naam, plan, kaam ki qisam)
_TARGETS = (
    (("whatsapp", "whats app"), ("واٹس ایپ", "واٹس اپ", "وٹس ایپ", "واٹسایپ"),
     {"action": "whatsapp_open"}, "open"),
    (("chrome", "google chrome"), ("کروم", "گوگل کروم"),
     {"action": "open_app", "app": "chrome"}, "open"),
    (("notepad", "note pad"), ("نوٹ پیڈ", "نوٹپیڈ"),
     {"action": "open_app", "app": "notepad"}, "open"),
    (("laptop", "computer"), ("لیپ ٹاپ", "لیپٹاپ", "کمپیوٹر"),
     {"action": "power", "mode": "lock"}, "lock"),
    # YouTube sirf khulta hai (query hamesha khaali, play false: koi search ya network request nahi)
    (("youtube", "you tube"), ("یوٹیوب", "یو ٹیوب", "یوتوب"),
     {"action": "youtube", "query": "", "play": False}, "open"),
)


# Qadam C: laptop ke seedhe kaam (koi azad text nahi). Har jumla POORA match hona chahiye.
_SIMPLE = (
    ({"action": "battery"}, ("battery kitni hai", "battery kitni he", "battery batao", "battery status",
                             "kitni battery hai", "بیٹری کتنی ہے", "بیٹری بتاؤ", "کتنی بیٹری ہے")),
    ({"action": "brightness", "mode": "up"}, ("brightness barhao", "brightness badhao", "brightness barha do",
                                              "brightness zyada karo", "brightness up", "روشنی بڑھاؤ",
                                              "brightness بڑھاؤ", "برائٹنس بڑھاؤ")),
    ({"action": "brightness", "mode": "down"}, ("brightness kam karo", "brightness kam kar do", "brightness ghatao",
                                                "brightness down", "روشنی کم کرو", "brightness کم کرو",
                                                "برائٹنس کم کرو")),
    ({"action": "window", "mode": "show_desktop"}, ("desktop dikhao", "show desktop", "ڈیسک ٹاپ دکھاؤ",
                                                    "desktop دکھاؤ")),
    ({"action": "open_folder", "folder": "downloads"}, ("downloads kholo", "download folder kholo",
                                                        "downloads folder kholo", "open downloads",
                                                        "ڈاؤن لوڈز کھولو", "ڈاؤنلوڈز کھولو", "downloads کھولو")),
    ({"action": "theme", "mode": "dark"}, ("dark mode lagao", "dark mode laga do", "dark mode on karo",
                                           "dark mode karo", "ڈارک موڈ لگاؤ", "dark mode لگاؤ")),
    ({"action": "theme", "mode": "light"}, ("light mode lagao", "light mode laga do", "light mode on karo",
                                            "light mode karo", "لائٹ موڈ لگاؤ", "light mode لگاؤ")),
    ({"action": "screenshot"}, ("screenshot lo", "screenshot le lo", "screenshot lelo", "take screenshot",
                                "اسکرین شاٹ لو", "سکرین شاٹ لو", "screenshot لو")),
    ({"action": "settings", "page": "wifi"}, ("wifi settings kholo", "wifi ki settings kholo",
                                              "وائی فائی سیٹنگز کھولو")),
    ({"action": "brief"}, ("good morning", "subah bakhair", "subha bakhair", "aaj ka khulasa", "aaj ka khulasa batao",
                           "subah ka khulasa", "din ka khulasa", "khulasa batao", "aaj ka haal batao",
                           "agli namaz kab hai", "namaz ka waqt batao", "صبح بخیر", "آج کا خلاصہ", "خلاصہ بتاؤ",
                           "اگلی نماز کب ہے")),
    # Relay: sirf wazeh jumle jin mein ChatGPT (ya "relay") ho. Akela "report bhejo" kabhi nahi (R-M4): woh kisi aur
    # ko bhejna bhi ho sakta hai. Baaqi ChatGPT + report wale jumle relay.relay_plan() pakadta hai (AI se pehle).
    ({"action": "relay"}, ("report chatgpt ko bhejo", "report chatgpt ko bhej do", "chatgpt ko report bhejo",
                           "chatgpt ko report bhej do", "report chat gpt ko bhejo", "report chat gpt ko bhej do",
                           "chat gpt ko report bhejo", "chat gpt ko report bhej do", "ye report chatgpt ko bhejo",
                           "ye report chatgpt ko bhej do", "yeh report chatgpt ko bhejo", "report chatgpt par bhejo",
                           "send report to chatgpt", "send the report to chatgpt", "chatgpt ko bhejo",
                           "chatgpt se agla prompt lao", "chat gpt se agla prompt lao", "relay karo", "relay chalao",
                           "رپورٹ چیٹ جی پی ٹی کو بھیجو", "رپورٹ چیٹ جی پی ٹی کو بھیج دو",
                           "چیٹ جی پی ٹی کو رپورٹ بھیجو", "چیٹ جی پی ٹی کو رپورٹ بھیج دو")),
    ({"action": "settings", "page": "bluetooth"}, ("bluetooth settings kholo", "bluetooth ki settings kholo",
                                                   "bluetooth kholo", "بلوٹوتھ کھولو")),
)


def _phrases_for(roman_names, urdu_names, kind):
    """Ek kaam ke saare poore jumle (normalize shuda). Har jumla poora match hona chahiye."""
    if kind == "open":
        verbs_roman, verbs_urdu, english_verb = _OPEN_VERBS_ROMAN, _OPEN_VERBS_URDU, "open"
    else:
        verbs_roman, verbs_urdu, english_verb = _LOCK_VERBS_ROMAN, _LOCK_VERBS_URDU, "lock"
    out = set()
    for name in roman_names:
        out.add(f"{english_verb} {name}")                     # "open chrome", "lock laptop"
        for verb in verbs_roman:
            out.update({f"{name} {verb}", f"{name} ko {verb}"})  # "chrome kholo", "laptop ko lock karo"
        for verb in verbs_urdu:
            out.update({f"{name} {verb}", f"{name} کو {verb}"})  # "whatsapp کھولو"
    for name in urdu_names:
        for verb in verbs_urdu:
            out.update({f"{name} {verb}", f"{name} کو {verb}"})  # "واٹس ایپ کھولو"
    return {_normalize(p) for p in out}


def _build_table() -> dict:
    """Jumla -> plan. App wala plan sirf tab jab app APP_COMMANDS mein ho. Agar kabhi ek hi jumla do alag plan
    banaye to wo jumla nikal diya jata hai (shak ho to offline kuch nahi; command Ollama ko jayegi)."""
    table, ambiguous = {}, set()
    for roman_names, urdu_names, plan, kind in _TARGETS:
        if plan.get("action") == "open_app" and plan.get("app") not in APP_COMMANDS:
            continue
        for phrase in _phrases_for(roman_names, urdu_names, kind):
            if phrase in table and table[phrase] != plan:
                ambiguous.add(phrase)
            table[phrase] = plan
    for plan, phrases in _SIMPLE:
        for phrase in {_normalize(p) for p in phrases}:
            if phrase in table and table[phrase] != plan:
                ambiguous.add(phrase)
            table[phrase] = plan
    for phrase in ambiguous:
        del table[phrase]
    return table


_PHRASES = _build_table()


def local_plan(command):
    """Bola gaya command list ke kisi jumle se POORA mile to us ka plan (nayi dict), warna None.
    None ka matlab: offline kuch nahi karna, command pehle ki tarah Ollama ko jaye."""
    text = _normalize(command)
    if not text:
        return None
    plan = _PHRASES.get(text)
    if plan is None:
        return None
    if plan.get("action") == "open_app" and plan.get("app") not in APP_COMMANDS:  # dobara pakki jaanch
        return None
    return dict(plan)
