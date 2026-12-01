"""Huzaifa ka dimagh: SYSTEM_PROMPT, chat ki yaad (CHAT_HISTORY), keyword ka ishara, ek dafa poochna (_ask_brain)
aur shuru ki jaanch (check_ollama). _ask_brain pehle Gemini (cloud, tez) aazmata hai jab "brain" config aur
hybrid privacy ijazat dein; na ho ya na chale to laptop ka Ollama (pehle jaisa).

Import par koi kaam nahi: sirf constants, EK khaali list (CHAT_HISTORY), ek exception class aur functions
banti hain. Koi network request import par nahi jati (sirf _ask_brain()/check_ollama() bulane par).

Shared state:
- CHAT_HISTORY: sirf yahin ek dafa banti hai. jarvis.py (ask_brain) isi list ko import karta hai. Ye list
  hamesha jagah par badalti hai (_remember / forget_last_turn); ise kabhi nayi list se dobara assign nahi karna,
  warna jarvis.py ke paas purani list reh jayegi. Zyada se zyada MAX_HISTORY entries (purani pehle hatti hain).
- Ollama ki shuruat (check_ollama) background thread mein: start_ollama_init(). Haalat: idle / loading / ready /
  failed. "ready" se pehle Ollama ko koi request nahi jati (OllamaNotReady).

ask_brain() (jo dobara poochta hai) jarvis.py mein hi hai, kyunke woh plan_for_log() (aur us ke zariye
ALLOWED_ACTIONS) istemal karta hai. Dependency sirf neeche ki taraf: config, contacts, logsetup. Ye module
jarvis.py ko import nahi karta.
"""

import json
import re
import threading

import requests

from huzaifa.config import CONFIG, MODEL, NAME, OLLAMA_URL
from huzaifa.contacts import CONTACTS, CONTACTS_UNAVAILABLE
from huzaifa.gemini_client import ask_text, gemini_key
from huzaifa.logsetup import print_private, redact
from huzaifa.textutil import URDU_DIGITS
# Batch B: Registry se listen (views sirf tool_specs ko lazy laata hai; masla ho to purani listen) — circular import nahi
from huzaifa.agent import views as _views

CHAT_HISTORY = []  # pichli chand baatein, taake follow-up sawal samajh aayen
MAX_HISTORY = 20   # zyada se zyada itni entries (har baat 2: user + assistant, is liye jora hamesha poora)
_last_turn = None  # aakhri _ask_brain ne jo 2 entries jori (wohi objects), ya None agar kuch nahi jora


def _remember(user_text: str, content: str):
    """Ek baat (user + assistant) yaad mein joro, phir sirf aakhri MAX_HISTORY rakho (purani pehle hatti hain;
    abhi wali baat hamesha aakhir mein hai, is liye kabhi nahi hatti). Jori hui entries _last_turn mein."""
    global _last_turn
    turn = ({"role": "user", "content": user_text}, {"role": "assistant", "content": content})
    CHAT_HISTORY.extend(turn)
    del CHAT_HISTORY[:-MAX_HISTORY]
    _last_turn = turn


def forget_last_turn():
    """Sirf wohi entries hatao jo pichle _ask_brain ne waqai jori thin (pehchan object se, jagah se nahi). Us ne
    kuch nahi jora tha (maslan jawab samajh nahi aaya) to kuch nahi hatta: pichli sahi baat kabhi nahi mitti."""
    global _last_turn
    for entry in _last_turn or ():
        for i in range(len(CHAT_HISTORY) - 1, -1, -1):
            if CHAT_HISTORY[i] is entry:
                del CHAT_HISTORY[i]
                break
    _last_turn = None


# ----------------------------------------------------------------- dimagh (Ollama)
# Batch B: purana (haath se likha) prompt. Asal SYSTEM_PROMPT neeche views.system_prompt se banta hai: "Possible actions"
# wala hissa Registry ki prompt lines se, sirf jab woh is ke byte ba byte barabar ho (warna yahi purana prompt).
_LEGACY_SYSTEM_PROMPT = """You are {name}, a voice assistant that controls a Windows laptop.
The user speaks Urdu, Roman Urdu or English. Understand the command and reply ONLY with one JSON object.

Possible actions and their fields:
- {{"action":"whatsapp_open"}}
- {{"action":"whatsapp_message","contact":"<name>","message":"<text to send>"}}
- {{"action":"whatsapp_call","contact":"<name>","video":false}}
- {{"action":"open_app","app":"<app name in English, e.g. chrome, notepad, calculator, vs code>"}}
- {{"action":"open_website","url":"<full url>"}}
- {{"action":"google_search","query":"<query>"}}   (ONLY when the user wants Google opened in the browser: "google par kholo", "chrome mein search karo")
- {{"action":"ask","question":"<the user's question, clear and complete>","web":false}}   (any question that needs knowledge or an explanation: how to do/make something, what is X, explain, facts, tutorials. web=true when the user says google se / internet se / search karke / pata karo / dhoondo, or it needs latest info: news, prices, rates, scores, today)
- {{"action":"youtube","query":"<what to play/search>","play":true}}   (opens YouTube. play=false only if user just wants search results. Just "youtube kholo/chalao" with nothing to play = query "" and play false)
- {{"action":"volume","mode":"up|down|mute|set","level":<0-100, only when mode is set>}}
- {{"action":"media","mode":"playpause|next|previous"}}   (only controls a song/video that is ALREADY playing: rokna / dobara chalana = playpause, agla gaana = next, pichla gaana = previous. Never opens YouTube)
- {{"action":"screenshot"}}
- {{"action":"power","mode":"lock|sleep|shutdown|restart|cancel"}}   (cancel = shutdown/restart rok do)
- {{"action":"open_folder","folder":"downloads|documents|desktop|pictures|music|videos|screenshots|projects|<drive letter like e>"}}
- {{"action":"find_file","name":"<words from the file's name>"}}   (find or open a file on the laptop by its name)
- {{"action":"settings","page":"home|wifi|network|bluetooth|display|sound|battery|power|update|apps|storage|notifications|privacy|personalization|background|mouse|keyboard|language|time|default_apps|about|vpn"}}
- {{"action":"brightness","mode":"up|down|set","level":<0-100, only when mode is set>}}   (screen ki roshni / brightness)
- {{"action":"battery"}}   (battery kitni hai / charging)
- {{"action":"window","mode":"show_desktop|switch|minimize|maximize|task_view"}}
- {{"action":"close_app","app":"<app name in English, e.g. chrome, notepad, word, whatsapp>"}}   (band karo an APP, not the laptop)
- {{"action":"theme","mode":"dark|light"}}   (Windows dark mode / light mode)
- {{"action":"git_push","project":"<project name the user said, e.g. huzaifa, online academy; empty if not said>","message":"<commit message if the user said one, else empty>"}}   (push / upload code to GitHub; project can be ANY folder/project name the user says, e.g. pos, labourly job board, pak ev)
- {{"action":"deploy","project":"<project name>","new":false}}   (put code LIVE on the server / website: "… live karo", "… deploy karo", "website par daal do". new=true ONLY when the user says it is a NEW project going live for the first time)
- {{"action":"git_projects"}}   (list the code projects that can be pushed: "projects ki list dikhao", "kaun kaun se projects hain")
- {{"action":"relay"}}   (send Claude Code's latest report to the ChatGPT chat open in the browser and bring back its next prompt: "report chatgpt ko bhejo", "chatgpt se agla prompt lao")
- {{"action":"screen_ask","question":"<the question about what is on screen>"}}   ("screen par kya hai", "ye error kya hai", "screen dekh kar batao", "is page ka khulasa")
- {{"action":"screen_task","task":"<the multi-step task, clear, in English>"}}   (do something INSIDE an open app/website by looking at the screen and clicking/typing, usually when the user says "screen dekh kar ... karo"; never for things another action can do directly)
- {{"action":"recall","query":"<the user's question>"}}   (questions about the user's OWN life or things they told you before: "meri chabi kahan hai", "mera naam kya hai", "mujhe kya pasand hai", "kya yaad hai")
- {{"action":"remember","fact":"<the thing to remember, in the user's words>"}}   ("yaad rakho ke ...")
- {{"action":"forget","query":"<what to forget>","all":false}}   ("... bhool jao"; all=true for "sab kuch bhool jao")
- {{"action":"reminder","text":"<what to remind, Roman Urdu>","minutes":<number if user said X minute/ghante baad>,"at":"<HH:MM 24-hour if user said a clock time>","fixed":<true if user said subah/dopahar/shaam/raat/am/pm>}}
- {{"action":"weather","city":"<city name, or empty if not said>"}}
- {{"action":"brief"}}   (the day's summary: time, date, weather, next namaz, today's reminders: "good morning", "aaj ka khulasa", "aaj ka din kaisa hai", "agli namaz kab hai")
- {{"action":"routine","name":"<routine name the user said>"}}   (run a saved routine: "kaam shuru wali routine chalao", "raat wali routine")
- {{"action":"build","task":"<what to build, clear and complete, in English>","update":false}}   (make something NEW: a page, website, app, game, calculator, form, script. update=true when the user wants to change the thing just built: "is mein ... daal do", "is ka rang badlo")
- {{"action":"coding_task","task":"<clear task for the coding agent, in English>"}}   (ONLY for work inside the user's existing project: "project mein", "coding agent", "aider")
- {{"action":"type_text","text":"<text to type where the cursor is>"}}
- {{"action":"time"}}
- {{"action":"exit"}}   (when user says stop/band/bye)
- {{"action":"save_contact","name":"<person's name in Roman Urdu, lowercase>","number":"<digits as said>"}}
- {{"action":"delete_contact","name":"<name from the contacts list>"}}
- {{"action":"chat","reply":"<short answer>"}}   (greetings, small talk, or anything else; real questions use ask)

Examples (user -> JSON):
- "ali ko message karo ke main 5 baje aunga" -> {{"action":"whatsapp_message","contact":"ali","message":"main 5 baje aunga","reply":"Ali ko message likh raha hoon."}}
- "ammi ko bolo khana bana dein" -> {{"action":"whatsapp_message","contact":"ammi","message":"khana bana dein","reply":"Ammi ko message likh raha hoon."}}
- "awaaz barha do" -> {{"action":"volume","mode":"up","reply":"Awaaz barha di."}}
- "awaaz kam karo" -> {{"action":"volume","mode":"down","reply":"Awaaz kam kar di."}}
- "gaana roko" -> {{"action":"media","mode":"playpause","reply":"Theek hai."}}
- "agla gaana lagao" -> {{"action":"media","mode":"next","reply":"Theek hai."}}
- "pichla gaana lagao" -> {{"action":"media","mode":"previous","reply":"Theek hai."}}
- "youtube kholo" / "youtube chalao" / "یوٹیوب کھولو" -> {{"action":"youtube","query":"","play":false,"reply":"Theek hai."}}
- "youtube par naat lagao" -> {{"action":"youtube","query":"naat","play":true,"reply":"Theek hai."}}
- "10 minute baad yaad dilana chai bani hai" -> {{"action":"reminder","text":"chai bani hai","minutes":10,"reply":"Theek hai."}}
- "2 ghante baad yaad dilana dawai leni hai" -> {{"action":"reminder","text":"dawai leni hai","minutes":120,"reply":"Theek hai."}}
- "band ho jao" / "khud ko band karo" / "bas karo" / "allah hafiz" -> {{"action":"exit","reply":"Allah Hafiz!"}}
- "laptop band karo" / "computer shutdown karo" -> {{"action":"power","mode":"shutdown","reply":"Theek hai."}}
- "bilal ka number save karo 0300 1234567" -> {{"action":"save_contact","name":"bilal","number":"03001234567","reply":"Theek hai."}}
- "login page kaise banate hain" -> {{"action":"ask","question":"login page kaise banate hain","web":false,"reply":"Theek hai."}}
- "google se pata karo youtube ke liye animation kaise banti hai" -> {{"action":"ask","question":"youtube videos ke liye animation kaise banate hain","web":true,"reply":"Theek hai."}}
- "aaj dollar ka rate kya hai" -> {{"action":"ask","question":"aaj Pakistan mein dollar ka rate kya hai","web":true,"reply":"Theek hai."}}
- "google par cricket score kholo" -> {{"action":"google_search","query":"cricket score","reply":"Theek hai."}}
- "mera huzaifa ka code push kar do" -> {{"action":"git_push","project":"huzaifa","message":"","reply":"Theek hai."}}
- "pak ev ka code push karo" -> {{"action":"git_push","project":"pak ev","message":"","reply":"Theek hai."}}
- "aban travels ka naya code live kar do" -> {{"action":"deploy","project":"aban travels","new":false,"reply":"Theek hai."}}
- "pak ev naya project hai, isay live karo" -> {{"action":"deploy","project":"pak ev","new":true,"reply":"Theek hai."}}
- "projects ki list dikhao" -> {{"action":"git_projects","reply":"Theek hai."}}
- "online academy ka code github par daal do" -> {{"action":"git_push","project":"online academy","message":"","reply":"Theek hai."}}
- "screen par ye error kya hai" -> {{"action":"screen_ask","question":"ye error kya hai aur kaise theek hoga","reply":"Theek hai."}}
- "screen dekh kar youtube par naat search karo" -> {{"action":"screen_task","task":"in the open browser, search YouTube for naat","reply":"Theek hai."}}
- "meri bike ki chabi kahan hai" -> {{"action":"recall","query":"meri bike ki chabi kahan hai","reply":"Theek hai."}}
- "mera naam kya hai" -> {{"action":"recall","query":"mera naam kya hai","reply":"Theek hai."}}
- "downloads folder kholo" -> {{"action":"open_folder","folder":"downloads","reply":"Theek hai."}}
- "E drive kholo" -> {{"action":"open_folder","folder":"e","reply":"Theek hai."}}
- "meri resume wali file kholo" -> {{"action":"find_file","name":"resume","reply":"Theek hai."}}
- "wifi ki settings kholo" -> {{"action":"settings","page":"wifi","reply":"Theek hai."}}
- "brightness kam karo" / "screen ki roshni kam karo" -> {{"action":"brightness","mode":"down","reply":"Theek hai."}}
- "brightness 50 kar do" -> {{"action":"brightness","mode":"set","level":50,"reply":"Theek hai."}}
- "battery kitni hai" -> {{"action":"battery","reply":"Theek hai."}}
- "desktop dikhao" -> {{"action":"window","mode":"show_desktop","reply":"Theek hai."}}
- "chrome band karo" -> {{"action":"close_app","app":"chrome","reply":"Theek hai."}}
- "dark mode laga do" -> {{"action":"theme","mode":"dark","reply":"Theek hai."}}
- "laptop ko sleep kar do" -> {{"action":"power","mode":"sleep","reply":"Theek hai."}}
- "mujhe ek login page bana do" -> {{"action":"build","task":"a modern login page with email and password fields","update":false,"reply":"Theek hai."}}
- "ek calculator app bana kar do" -> {{"action":"build","task":"a calculator web app","update":false,"reply":"Theek hai."}}
- "is mein dark mode bhi daal do" -> {{"action":"build","task":"add a dark mode toggle","update":true,"reply":"Theek hai."}}
- "coding agent se kaho project mein login ka bug theek kare" -> {{"action":"coding_task","task":"fix the login bug","reply":"Theek hai."}}
- "aaj ka khulasa batao" / "good morning huzaifa" -> {{"action":"brief","reply":"Theek hai."}}
- "agli namaz kab hai" -> {{"action":"brief","reply":"Theek hai."}}
- "raat wali routine chalao" -> {{"action":"routine","name":"raat","reply":"Theek hai."}}
- "kaise ho" -> {{"action":"chat","reply":"Main theek hoon, shukriya! Aap bataiye kya karna hai?"}}
- "kal subah 8 baje yaad dilana meeting hai" -> {{"action":"reminder","text":"meeting hai","at":"08:00","fixed":true,"reply":"Theek hai."}}

Rules:
- "message karo / message bhejo / ko bolo / ko likho" ALWAYS means whatsapp_message, even if it mentions a time. Only "yaad dilana / reminder / alarm" means reminder.
- "awaaz" or "volume" means the volume action, never media. "brightness" / "roshni" means brightness, never volume.
- "<app> band karo" (chrome, notepad, word...) means close_app. Only "laptop/computer band karo" means power shutdown.
- "youtube" / "یوٹیوب" / "یوتوب" means the youtube action (never media, never open_website), EXCEPT a question about youtube (kaise / kya / pata karo) is ask. "agla gaana" / "pichla gaana" / "gaana roko" mean media.
- For reminder, "text" must keep the full thing to remember (all words after "yaad dilana" / before it).
- "aaj ka khulasa" / "din ka khulasa" means brief; "screen / page / is ka khulasa" means screen_ask.
- Every JSON must also have "reply": a SHORT confirmation in Roman Urdu (Latin letters only), e.g. "Theek hai, WhatsApp khol raha hoon."
- For whatsapp contact names, choose the closest name from this list: {contacts}
- Keep the WhatsApp message in the same language the user wanted it in.
- Output JSON only, nothing else."""
SYSTEM_PROMPT = _views.system_prompt(_LEGACY_SYSTEM_PROMPT)


# Chhota AI model kabhi kabhi ghalat kaam chun leta hai. Ye saaf alfaaz mil jayen to
# AI ko ishara de kar dobara poochte hain. Tarteeb ahem hai: pehle wala jeetta hai.
# Batch B: purani list; asal KEYWORD_ACTIONS neeche Registry se (keyword_rank ki tarteeb), sirf barabar hone par.
_LEGACY_KEYWORD_ACTIONS = [
    ("reminder", ["yaad dila", "yad dila", "yaad karwa", "reminder", "alarm", "یاد دلا", "یاد کروا", "الارم"]),
    ("save_contact", ["number save", "number add", "number likh", "contact save", "contact add",
                      "number mehfooz", "نمبر سیو", "نمبر ایڈ", "نمبر محفوظ", "نمبر لکھ", "کانٹیکٹ"]),
    ("delete_contact", ["number hata", "number delete", "number mita", "contact hata", "contact delete",
                        "نمبر ہٹا", "نمبر ڈیلیٹ", "نمبر مٹا"]),
    # Aam taur par memory_plan (bina AI) pehle hi pakad leta hai; ye sirf hybrid privacy ke liye (Ollama par rahe)
    ("remember", ["yaad rakh", "yad rakh", "yaad rkh", "yad rkh", "یاد رکھ"]),
    ("forget", ["bhool ja", "bhul ja", "بھول جا"]),
    ("weather", ["mausam", "mosam", "weather", "موسم"]),
    ("whatsapp_message", ["message", "msg", "ko bolo", "ko kaho", "ko keh do", "ko likho", "ko bata do",
                          "میسج", "میسیج", "کو بولو", "کو کہو", "کو کہہ دو", "کو لکھو", "کو بتا دو"]),
    ("whatsapp_call", ["call", "کال"]),
    ("deploy", ["live kar", "live kr", "deploy", "لائیو کر", "ڈیپلائے"]),  # push se pehle: "push kar ke live karo"
    ("git_push", ["code push", "push kar", "push kr", "push karo", "github par daal", "github pe daal", "پش کر",
                  "پش کرو"]),
    ("brightness", ["brightness", "roshni", "روشنی", "برائٹنس"]),  # volume se pehle: "screen ki roshni"
    ("volume", ["awaaz", "aawaz", "awaz", "volume", "آواز", "والیوم"]),
    # "resume wali file dhoondo" file dhoondna rahe, sawal (ask) nahi: is liye ask se pehle
    ("find_file", ["file dhoond", "file talash", "file search", "file find", "wali file", "file kahan",
                   "فائل ڈھونڈ", "فائل تلاش", "والی فائل", "فائل کہاں"]),
    # "youtube animation kaise banti hai google se pata karo" sawal rahe (youtube kholna nahi)
    ("ask", ["pata karo", "pata kro", "pta karo", "pta kro", "pata lagao", "search karke", "search kar ke",
             "google se", "internet se", "dhoond kar", "dhoondo", "پتا کرو", "پتہ کرو", "پتا لگاؤ", "گوگل سے",
             "انٹرنیٹ سے", "سرچ کر کے", "ڈھونڈو"]),
    # Aakhir mein: "ali ko youtube ka link message karo" message rahe, "youtube ki awaaz barhao" volume rahe
    ("youtube", ["youtube", "you tube", "یوٹیوب", "یو ٹیوب", "یوتوب"]),
]
KEYWORD_ACTIONS = _views.keyword_actions(_LEGACY_KEYWORD_ACTIONS)


def expected_action(command: str):
    low = command.lower()
    for action, words in KEYWORD_ACTIONS:
        if any(w in low for w in words):
            return action
    return None


class BrainResponseError(Exception):
    """Ollama ka jawab adhoora ya ghalat: is par koi kaam nahi chalana."""


class OllamaNotReady(Exception):
    """Ollama abhi tayyar nahi (args[0]: "loading" / "failed" / "idle"): koi request nahi bheji gayi."""


# ----------------------------------------------------------------- Gemini (cloud, tez) + hybrid privacy
# config.json "brain": "hybrid" (default; key ho to), "gemini" ya "ollama". Hybrid aur gemini dono: niji commands
# (message, call, contact, reminder, type/likh, contact ka naam ya phone number) HAMESHA laptop ke Ollama par; baaqi
# Gemini par. (2026-11-30 se "gemini" mode bhi privacy ki jaanch nahi chhorta.)
# Gemini ko kabhi nahi bheja jata: contacts ki list, CHAT_HISTORY (pichli baatein). Key sirf GEMINI_API_KEY
# environment variable se (kabhi config, log ya console mein nahi). Gemini na chale to chupchap Ollama.
GEMINI_MODEL = str(CONFIG.get("gemini_model") or "gemini-3.5-flash-lite")
GEMINI_TIMEOUT = 15
BRAIN_MODE = str(CONFIG.get("brain") or "hybrid").lower()
_LEGACY_PRIVATE_ACTIONS = {"whatsapp_message", "whatsapp_call", "save_contact", "delete_contact", "reminder",
                           "remember", "forget"}
_PRIVATE_ACTIONS = _views.private_actions(_LEGACY_PRIVATE_ACTIONS)  # Batch B: Registry (LOCAL_ONLY), barabar ho to
# "code/coding" 2026-11-28 se niji nahi: user ne "bana kar do" aur coding agent ke liye Gemini ki ijazat di.
_PRIVATE_WORDS = re.compile(r"(?<!\w)(type|likh\w*|ٹائپ|لکھ\w*)(?!\w)")
_TYPE_WORDS = re.compile(r"(?<!\w)(type|ٹائپ)(?!\w)")
# Aam sawal ("login page ka code kaise likhte hain"): sirf code/likh lafz ki wajah se niji nahi. "type" wali
# command, contact ka naam, number aur niji kaam (message, reminder...) phir bhi laptop par hi.
_QUESTION_WORDS = re.compile(r"(?<!\w)(kaise|kaisay|kese|kesy|kaisy|kya hai|kia hai|kyun|kyu|kis tarah|kesay|"
                             r"samjhao|sikhao|batao kaise|how|what is|why|explain|tutorial|pata karo|pta kro|"
                             r"کیسے|کیا ہے|کیوں|کس طرح|سمجھاؤ|سکھاؤ|پتا کرو)(?!\w)")
_PHONE_LIKE = re.compile(r"\d(?:[\s,.\-]{0,3}\d){6,}")
# Kisi aur ko paigham / call / WhatsApp / email ka irada (I-2, 2026-11-30): contact saved ho ya na ho, naam maloom
# ho ya na ho, hamesha niji (sirf laptop ka AI). Sirf privacy ke liye: KEYWORD_ACTIONS (tarteeb aur dobara poochne
# ka ishara) nahi badla. Usool mehdood hain (sirf kisi DOOSRE se baat ka dhancha), taake aam sawal Gemini par rahein;
# shak ho to niji (zyada se zyada command laptop ke AI par jati hai, koi data bahar nahi).
_TELL = (r"(?:kaho|kahen|kahein|kehna|keh\s*do|keh\s*dena|kah\s*do|kehdo|kahdo|bolo|bol\s*do|bolna|bol\s*dena|"
         r"batao|bata\s*do|bata\s*dena|batana|batado|batadena)")
_TELL_UR = r"(?:کہو|کہیں|کہنا|کہہ\s*دو|کہہ\s*دینا|بولو|بول\s*دو|بولنا|بتاؤ|بتا\s*دو|بتا\s*دینا|بتانا)"
_PERSON = (r"(?:dost|bhai|bhaiya|behan|behen|baji|ammi|ami|amma|abbu|abu|abba|walid|walida|biwi|bivi|wife|husband|"
           r"shohar|beta|beti|chacha|chachi|mamu|mamoon|khala|phupho|phuppo|nana|nani|dada|dadi|bhabhi|cousin|boss|"
           r"sir|madam|teacher|ustad|colleague|family|yaar)")
_COMM_INTENT = re.compile(
    # "ahmed se kaho / se keh do" (mujh se, zor se, phir se, dobara se nahi)
    r"(?<!mujh\s)(?<!ham\s)(?<!hum\s)(?<!zor\s)(?<!phir\s)(?<!dobara\s)(?<!\w)se\s+" + _TELL + r"(?!\w)"
    # "ammi ko kehna / ko bata dena / ko batao" (mujh ko nahi)
    r"|(?<!mujh\s)(?<!ham\s)(?<!hum\s)(?<!\w)ko\s+" + _TELL + r"(?!\w)"
    # "usay bata do", "unhein keh do", "usko call karo"
    r"|(?<!\w)(?:usay|usey|use|usse|unhein|unhen|unhe|unko|usko|us\s+ko|un\s+ko)\s+(?:" + _TELL +
    r"|message\w*|msg|call\w*|phone\w*|whats\s*app\w*)(?!\w)"
    # "whatsapp kar do / whatsapp par bhej do / whatsapp bhejo" (whatsapp kholo / band karo nahi)
    r"|(?<!\w)whats\s*app\s+(?:(?:par|pe|pr|per|mein|me)\s+)?(?:kar\w*|kr\w*|bhej\w*|send\w*|bata\w*|bol\w*|"
    r"keh\w*|kah\w*|likh\w*|message\w*|msg|call\w*|text\w*)(?!\w)"
    # "phone karo / phone lagao / phone milao"
    r"|(?<!\w)(?:phone|fone|fon)\s+(?:kar\w*|kr\w*|laga\w*|mila\w*)(?!\w)"
    # "email kar do / mail bhejo / sms karo / text bhejo"
    r"|(?<!\w)(?:e-?mail|mail|sms|text)\s+(?:kar\w*|kr\w*|bhej\w*|send\w*)(?!\w)"
    # "ali ko ye link bhej do" (ko ke baad 5 alfaaz tak; mujh ko nahi)
    r"|(?<!mujh\s)(?<!ham\s)(?<!hum\s)(?<!\w)ko\s+(?:\S+\s+){0,5}?(?:bhej\w*|send\w*|forward\w*)(?!\w)"
    # "meri taraf se keh do"
    r"|(?<!\w)(?:meri|hamari)\s+taraf\s+se(?!\w)"
    # "mere dost ko", "meri behan se"
    r"|(?<!\w)(?:mere|meri|mera|hamare|hamari|apne|apni)\s+" + _PERSON + r"\w*\s+(?:ko|se)(?!\w)"
    # English: "tell him", "text my brother", "send her a message"
    r"|(?<!\w)(?:tell|text|inform|ping)\s+(?:him|her|them|my\s+\w+)(?!\w)"
    r"|(?<!\w)send\s+(?:him|her|them|my\s+\w+|a\s+message|an?\s+e-?mail|a\s+text|whats\s*app)(?!\w)"
    # Urdu likhai: "سے کہو", "کو بتانا", "اسے بتا دو", "واٹس ایپ کر دو", "فون کرو", "میری طرف سے", "کو ... بھیج دو"
    r"|(?<!مجھ\s)(?<!\w)سے\s+" + _TELL_UR + r"(?!\w)"
    r"|(?<!مجھ\s)(?<!\w)کو\s+" + _TELL_UR + r"(?!\w)"
    r"|(?<!\w)(?:اسے|انہیں|انھیں|اس\s+کو|ان\s+کو)\s+(?:بتا\w*|کہہ\w*|کہو|بول\w*|میسج\w*|کال\w*|فون\w*)(?!\w)"
    r"|(?<!\w)(?:واٹس|وٹس)\s*(?:ایپ|اپ)\s+(?:(?:پر|پہ|میں)\s+)?(?:کر\w*|بھیج\w*|بتا\w*|بول\w*|کہہ\w*|لکھ\w*|"
    r"میسج\w*|کال\w*)(?!\w)"
    r"|(?<!\w)فون\s+(?:کر\w*|لگا\w*|ملا\w*)(?!\w)"
    r"|(?<!\w)(?:میری|ہماری)\s+طرف\s+سے(?!\w)"
    r"|(?<!مجھ\s)(?<!\w)کو\s+(?:\S+\s+){0,5}?(?:بھیج\w*)(?!\w)"
)
_gemini_failures = 0


_gemini_key = gemini_key  # purana naam (isi module ke andar istemal hota hai)


def brain_label() -> str:
    """Interface/console ke liye dimagh ka naam (key kabhi nahi)."""
    if BRAIN_MODE == "ollama" or not _gemini_key():
        return f"Ollama {MODEL}"
    if BRAIN_MODE == "gemini":
        return f"Gemini {GEMINI_MODEL}"
    return "Gemini + Ollama (hybrid)"


def is_private(command: str) -> bool:
    """Hybrid ke liye: is command mein niji baat ho sakti hai? Shak ho to True (laptop par hi rahe).
    Public helper (Batch A): ask, build, screen, coding aur tts isi ko istemal karte hain.
    M1: contacts ki list maloom na ho (load nahi hui / storage ki ghalti) to HAR command niji: kisi shakhs ka naam
    pehchana nahi ja sakta, is liye command sirf laptop ke AI par, aur ask/build/screen/coding apni haan/nahi poochte
    hain. Ye jaanch sab se pehle, taake koi doosra raasta isay bypass na kare."""
    if CONTACTS_UNAVAILABLE.is_set():
        return True
    low = command.lower()
    if expected_action(low) in _PRIVATE_ACTIONS or _TYPE_WORDS.search(low):
        return True
    if _COMM_INTENT.search(low):  # kisi ko paigham/call/WhatsApp/email ka irada: contact saved na ho tab bhi niji
        return True
    if _PRIVATE_WORDS.search(low) and not _QUESTION_WORDS.search(low):
        return True
    for name in CONTACTS:  # contact ka naam poore lafz ki tarah
        if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", low):
            return True
    return bool(_PHONE_LIKE.search(low.translate(URDU_DIGITS)))


_is_private = is_private  # purana naam (isi module ke andar aur purane references ke liye); bahar public is_private


def _use_gemini(command: str) -> bool:
    """Gemini se poochna hai? Niji command HAR mode mein (hybrid aur gemini dono) sirf laptop ke AI par: privacy ki
    jaanch Gemini request se pehle hamesha. "gemini" mode ka matlab: aam commands Gemini par (pehle jaisa)."""
    if BRAIN_MODE == "ollama" or not _gemini_key():
        return False
    return not _is_private(command)


def _json_from_text(content: str):
    """Model ke text se JSON object (```json ... ``` ya aage peeche ki baat ho to bhi). Na mile to None."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1] if "{" in text else ""):
        try:
            value = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(value, dict):
            return value
    return None


def _ask_gemini(command: str):
    """Gemini se plan (dict) aur us ka asal text, ya (None, wajah). Koi exception bahar nahi jati.
    HTTP aur key gemini_client.py mein (store=false: Google request save nahi karta, docs ke mutabiq)."""
    content, reason = ask_text(GEMINI_MODEL, SYSTEM_PROMPT.format(name=NAME, contacts="(private, not shared)"),
                               command, GEMINI_TIMEOUT)
    if content is None:
        return None, reason
    plan = _json_from_text(content)
    if plan is None:
        return None, "jawab mein plan nahi"
    return plan, content


def _ask_brain(command: str, remember_as: str = None) -> dict:
    global _gemini_failures, _last_turn
    _last_turn = None  # is koshish ne abhi kuch nahi jora (forget_last_turn pichli baat na mitaye)
    if _use_gemini(command):
        plan, content = _ask_gemini(command)
        if plan is not None:
            _gemini_failures = 0
            # Yaad sirf laptop par (Ollama ko jati hai, Gemini ko kabhi nahi); ask_brain ki safai bhi sahi rahe
            _remember(remember_as or command, content)
            return plan
        _gemini_failures += 1
        if _gemini_failures == 1 or _gemini_failures % 10 == 0:  # har command par spam nahi
            print(f"(Gemini se jawab nahi mila ({content}), laptop wale AI (Ollama) se pooch raha hoon)")
    state = ollama_state()
    if state != "ready":  # tayyar hone se pehle Ollama ko koi request nahi
        if state in ("idle", "failed"):
            start_ollama_init()  # dobara jaanch (ek waqt mein sirf ek thread)
        raise OllamaNotReady(state)
    payload = {
        "model": MODEL,
        "stream": False,
        "format": "json",
        "keep_alive": "30m",  # model memory mein rahe, agla jawab jaldi aaye
        "options": {"temperature": 0},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT.format(name=NAME, contacts=", ".join(CONTACTS) or "none")},
            *CHAT_HISTORY[-6:],
            {"role": "user", "content": command},
        ],
    }
    r = requests.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=180)
    r.raise_for_status()
    # Ollama ka jawab istemal se pehle jaancho: JSON ho, us mein message ho, aur message mein khaali na ho
    try:
        data = r.json()
    except ValueError as e:
        raise BrainResponseError(f"Ollama ka jawab JSON nahi tha: {e}") from e
    message = data.get("message") if isinstance(data, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        # Data khud error mein nahi (log mein jata hai), sirf us ki qisam aur lambai
        raise BrainResponseError(f"Ollama ke jawab mein message/content nahi ya khaali: "
                                 f"{type(data).__name__} {redact(data)}")
    try:
        plan = json.loads(content)
        if not isinstance(plan, dict):
            raise ValueError
    except (json.JSONDecodeError, ValueError):
        print_private(f"(AI ka jawab samajh nahi aaya, koi kaam nahi kiya: {content[:200]})",
                      f"(AI ka jawab samajh nahi aaya, koi kaam nahi kiya: {redact(content)})")
        return {"action": "chat", "reply": "Maaf kijiye, main samajh nahi saka. Dobara boliye."}
    _remember(remember_as or command, content)
    return plan


# ----------------------------------------------------------------- shuru ki jaanch
def check_ollama() -> bool:
    """Shuru mein ek dafa: Ollama chal raha hai aur model maujood hai? Kuch bhi ajeeb ho to sirf warning,
    Huzaifa ka shuru hona nahi rukta (commands ke waqt run() apni jaanch alag karta hai)."""
    try:
        response = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        response.raise_for_status()
    except requests.HTTPError:
        print(f"(Ollama ne error diya: HTTP {response.status_code}. Model ki jaanch chhor raha hoon.)")
        return False
    except requests.RequestException:
        print("(Ollama nahi chal raha. Pehle Ollama install karke kholen.)")
        return False
    try:
        tags = response.json()
    except ValueError:  # requests ka JSONDecodeError bhi
        print("(Ollama ka jawab samajh nahi aaya (JSON nahi). Model ki jaanch chhor raha hoon.)")
        return False
    models = tags.get("models") if isinstance(tags, dict) else None
    if not isinstance(models, list):
        print("(Ollama ke jawab mein models ki list nahi mili. Model ki jaanch chhor raha hoon.)")
        return False
    names = [m["name"] for m in models if isinstance(m, dict) and isinstance(m.get("name"), str)]
    if len(names) != len(models):
        print(f"(Ollama ke jawab mein {len(models) - len(names)} model entry ghalat thi, unhein chhor diya)")
    if not any(n.startswith(str(MODEL)) for n in names):
        print(f"(Model '{MODEL}' nahi mila. CMD mein chalayen: ollama pull {MODEL})")
        return False
    # Model ko pehle se memory mein load kar lo, taake pehla command der na lagaye
    print("(AI model load ho raha hai...)")
    try:
        requests.post(f"{OLLAMA_URL}/api/generate",
                      json={"model": MODEL, "prompt": "", "keep_alive": "30m"}, timeout=180)
    except requests.RequestException:
        pass
    return True


# ----------------------------------------------------------------- Ollama ki shuruat (background)
# check_ollama() model load karte hue 180 s tak le sakta hai: ab Huzaifa ka shuru hona us ka intezar nahi karta.
# Ek waqt mein sirf EK jaanch wala thread (lock ke saath). _ask_brain "ready" se pehle Ollama ko kuch nahi bhejta.
_ollama_lock = threading.Lock()
_ollama_state = "idle"   # idle (abhi shuru nahi) | loading | ready | failed


def ollama_state() -> str:
    return _ollama_state


def start_ollama_init() -> bool:
    """check_ollama() background thread mein. Pehle se loading ya ready ho to kuch nahi (False)."""
    global _ollama_state
    with _ollama_lock:
        if _ollama_state in ("loading", "ready"):
            return False
        _ollama_state = "loading"
    try:
        threading.Thread(target=_ollama_init_worker, daemon=True, name="ollama-init").start()
    except RuntimeError as e:  # thread na ban saka: "failed", taake agli dafa phir koshish ho
        print(f"(Ollama ki jaanch shuru nahi ho saki: {e})")
        with _ollama_lock:
            _ollama_state = "failed"
        return False
    return True


def _ollama_init_worker():
    """check_ollama() ke apne timeouts hain (5 s list, 180 s model load). Koi bhi ghalti = "failed"."""
    global _ollama_state
    try:
        ok = check_ollama()
    except Exception as e:  # check_ollama ke bahar ki koi anjaani ghalti: thread chupchap na mare
        print(f"(Ollama ki jaanch mein masla: {type(e).__name__})")
        ok = False
    with _ollama_lock:
        _ollama_state = "ready" if ok else "failed"
    print("(Laptop wala AI (Ollama) tayyar hai)" if ok else "(Laptop wala AI (Ollama) abhi tayyar nahi)")
