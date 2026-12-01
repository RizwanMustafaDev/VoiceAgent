"""Huzaifa ke maujooda actions ki maloomat (Phase 1, Qadam 1: 40; 2026-11-30 se "relay" ke saath 41).

Sirf huzaifa.agent.registry import hota hai (actions, brain, jarvis nahi). Har field ka source (2026-11-30):
- name:          jarvis.py ALLOWED_ACTIONS
- prompt_line:   brain.py SYSTEM_PROMPT ki "Possible actions" lines, harf ba harf (format-template shakal)
- tarteeb:       darj karne ki tarteeb = SYSTEM_PROMPT ki tarteeb
- keywords/rank: brain.py KEYWORD_ACTIONS (rank 1 = list mein sab se pehle)
- privacy:       brain.py _PRIVATE_ACTIONS (LOCAL_ONLY); baaqi PUBLIC (command phir bhi _is_private ke doosre
                 usoolon se laptop par ja sakti hai: type/likh, contact ka naam, phone number)
- skip_memory:   actions/memory.py _SKIP_FOR
- routine:       actions/routine.py _QUIET_STEPS ("quiet"), _LOUD_STEPS ("loud")
- ui_skills:     huzaifa/ui/index.html MODULES.skills ke label aur tag, harf ba harf
- confirm:       handler mein confirm() ki jagahen (confirm_note mein file:line)
- network:       handler khud network request karta hai ya nahi. Jahan wazeh nahi (browser/doosra program
                 internet istemal karta hai, ya routine ke qadam par mabni) wahan None
- risk:          source mein kahin likha nahi, is liye sab None (abhi tay nahi kiya gaya)
"""

from huzaifa.agent.registry import REGISTRY, Confirm, Net, Privacy, Tool

# ----------------------------------------------------------------- index.html SKILLS labels (harf ba harf)
UI_WHATSAPP_OPEN = ("WhatsApp kholna", "off")
UI_CHROME_NOTEPAD = ("Chrome / Notepad kholna", "off")
UI_YOUTUBE = ("YouTube kholna", "off")
UI_LOCK = ("Laptop lock", "off")
UI_MEMORY = ("Yaaddasht (yaad rakhna / poochna / bhoolna)", "off")
UI_LAPTOP_QUICK = ("Battery / brightness / desktop / dark mode", "off")
UI_DOWNLOADS_SHOT = ("Downloads / screenshot", "off")
UI_BRIEF = ("Aaj ka khulasa (mausam, namaz, reminders)", "off")
UI_ROUTINES = ("Routines (kaam shuru / good night)", "off")
UI_FOLDER_FILE = ("Folder / file dhoondna", "ai")
UI_SCREEN = ("Screen dekh kar jawab / kaam", "ai")
UI_PUSH = ("Code push (hifazati jaanch ke saath)", "ai")
UI_DEPLOY = ("Website live karna (backup + rollback)", "ai")
UI_SETTINGS_CLOSE_SLEEP = ("Settings / app band karna / sleep", "ai")
UI_WHATSAPP_MSG_CALL = ("WhatsApp message / call", "ai")
UI_REMINDER = ("Reminder", "ai")
UI_WEATHER = ("Mausam", "ai")
UI_VOLUME_MEDIA = ("Volume / media", "ai")
UI_ASK = ("Sawal ka jawab (kaise / kya hai)", "ai")
UI_WEB = ("Internet se pata karna", "ai")
UI_BUILD = ("Bana kar dena (page, app)", "ai")
UI_TYPE = ("Type karna", "ai")
UI_CODING = ("Coding agent", "ai")
UI_RELAY = ("ChatGPT relay (report bhejo / agla prompt lao)", "off")
# Interface mein SKILLS ki tarteeb (Batch B: index.html ki static list isi tarteeb mein hai; views.ui_skills isi se banti
# hai). Sirf dikhane ki tarteeb: kisi tool ka data nahi badalta.
UI_SKILL_ORDER = (UI_WHATSAPP_OPEN, UI_CHROME_NOTEPAD, UI_YOUTUBE, UI_LOCK, UI_MEMORY, UI_LAPTOP_QUICK,
                  UI_DOWNLOADS_SHOT, UI_BRIEF, UI_ROUTINES, UI_FOLDER_FILE, UI_SCREEN, UI_PUSH, UI_DEPLOY,
                  UI_SETTINGS_CLOSE_SLEEP, UI_WHATSAPP_MSG_CALL, UI_REMINDER, UI_WEATHER, UI_VOLUME_MEDIA, UI_ASK,
                  UI_WEB, UI_BUILD, UI_TYPE, UI_CODING, UI_RELAY)

_add = REGISTRY.register

# ----------------------------------------------------------------- tools (SYSTEM_PROMPT ki tarteeb)
_add(Tool(
    name="whatsapp_open",
    prompt_line='''- {{"action":"whatsapp_open"}}''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    ui_skills=(UI_WHATSAPP_OPEN,),
))
_add(Tool(
    name="whatsapp_message",
    prompt_line='''- {{"action":"whatsapp_message","contact":"<name>","message":"<text to send>"}}''',
    keywords=("message", "msg", "ko bolo", "ko kaho", "ko keh do", "ko likho", "ko bata do",
              "میسج", "میسیج", "کو بولو", "کو کہو", "کو کہہ دو", "کو لکھو", "کو بتا دو"),
    keyword_rank=7,
    privacy=Privacy.LOCAL_ONLY, skip_memory=True,
    network=None,  # handler khud request nahi karta; WhatsApp app internet istemal karti hai
    confirm=Confirm.SETTING, confirm_note="actions/whatsapp.py:50 (setting_applies=True)",
    ui_skills=(UI_WHATSAPP_MSG_CALL,),
))
_add(Tool(
    name="whatsapp_call",
    prompt_line='''- {{"action":"whatsapp_call","contact":"<name>","video":false}}''',
    keywords=("call", "کال"),
    keyword_rank=8,
    privacy=Privacy.LOCAL_ONLY, skip_memory=True,
    network=None,  # handler khud request nahi karta; WhatsApp app internet istemal karti hai
    confirm=Confirm.SETTING, confirm_note="actions/whatsapp.py:167 (setting_applies=True)",
    ui_skills=(UI_WHATSAPP_MSG_CALL,),
))
_add(Tool(
    name="open_app",
    prompt_line='''- {{"action":"open_app","app":"<app name in English, e.g. chrome, notepad, calculator, vs code>"}}''',
    network=Net.OFFLINE,
    confirm=Confirm.CONDITIONAL,
    confirm_note="actions/system.py:76 sirf list se bahar wali app (Windows search) par, setting_applies=True",
    routine="quiet",
    ui_skills=(UI_CHROME_NOTEPAD,),
))
_add(Tool(
    name="open_website",
    prompt_line='''- {{"action":"open_website","url":"<full url>"}}''',
    network=None,  # handler sirf browser kholta hai; page browser internet se laata hai
    confirm=Confirm.ALWAYS, confirm_note="jarvis.py:268 open_website (routine.py ka qadam bina confirm, sirf https)",
    routine="quiet",
))
_add(Tool(
    name="google_search",
    prompt_line='''- {{"action":"google_search","query":"<query>"}}   (ONLY when the user wants Google opened in the browser: "google par kholo", "chrome mein search karo")''',
    network=None,  # handler sirf browser kholta hai (jarvis.py do_action mein inline)
    confirm=Confirm.NONE,
))
_add(Tool(
    name="ask",
    prompt_line='''- {{"action":"ask","question":"<the user's question, clear and complete>","web":false}}   (any question that needs knowledge or an explanation: how to do/make something, what is X, explain, facts, tutorials. web=true when the user says google se / internet se / search karke / pata karo / dhoondo, or it needs latest info: news, prices, rates, scores, today)''',
    keywords=("pata karo", "pata kro", "pta karo", "pta kro", "pata lagao", "search karke", "search kar ke",
              "google se", "internet se", "dhoond kar", "dhoondo", "پتا کرو", "پتہ کرو", "پتا لگاؤ", "گوگل سے",
              "انٹرنیٹ سے", "سرچ کر کے", "ڈھونڈو"),
    keyword_rank=14,
    network=Net.ONLINE,  # Gemini + DuckDuckGo; fallback bhi Google browser mein
    confirm=Confirm.CONDITIONAL, confirm_note="actions/ask.py:154 sirf niji lagne wale sawal par",
    ui_skills=(UI_ASK, UI_WEB),
))
_add(Tool(
    name="youtube",
    prompt_line='''- {{"action":"youtube","query":"<what to play/search>","play":true}}   (opens YouTube. play=false only if user just wants search results. Just "youtube kholo/chalao" with nothing to play = query "" and play false)''',
    keywords=("youtube", "you tube", "یوٹیوب", "یو ٹیوب", "یوتوب"),
    keyword_rank=15,
    network=None,  # play=true par handler request karta hai (actions/system.py:200), warna sirf browser
    confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_YOUTUBE,),
))
_add(Tool(
    name="volume",
    prompt_line='''- {{"action":"volume","mode":"up|down|mute|set","level":<0-100, only when mode is set>}}''',
    keywords=("awaaz", "aawaz", "awaz", "volume", "آواز", "والیوم"),
    keyword_rank=12,
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_VOLUME_MEDIA,),
))
_add(Tool(
    name="media",
    prompt_line='''- {{"action":"media","mode":"playpause|next|previous"}}   (only controls a song/video that is ALREADY playing: rokna / dobara chalana = playpause, agla gaana = next, pichla gaana = previous. Never opens YouTube)''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_VOLUME_MEDIA,),
))
_add(Tool(
    name="screenshot",
    prompt_line='''- {{"action":"screenshot"}}''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    ui_skills=(UI_DOWNLOADS_SHOT,),
))
_add(Tool(
    name="power",
    prompt_line='''- {{"action":"power","mode":"lock|sleep|shutdown|restart|cancel"}}   (cancel = shutdown/restart rok do)''',
    network=Net.OFFLINE,
    confirm=Confirm.CONDITIONAL,
    confirm_note="actions/system.py:285 sleep, :291 cancel, :298 shutdown/restart; lock bina confirm. "
                 "jarvis.py run() mein shutdown/restart ki alag shart (laptop/computer ka zikr)",
    ui_skills=(UI_LOCK, UI_SETTINGS_CLOSE_SLEEP),
))
_add(Tool(
    name="open_folder",
    prompt_line='''- {{"action":"open_folder","folder":"downloads|documents|desktop|pictures|music|videos|screenshots|projects|<drive letter like e>"}}''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_DOWNLOADS_SHOT, UI_FOLDER_FILE),
))
_add(Tool(
    name="find_file",
    prompt_line='''- {{"action":"find_file","name":"<words from the file's name>"}}   (find or open a file on the laptop by its name)''',
    keywords=("file dhoond", "file talash", "file search", "file find", "wali file", "file kahan",
              "فائل ڈھونڈ", "فائل تلاش", "والی فائل", "فائل کہاں"),
    keyword_rank=13,
    network=Net.OFFLINE, confirm=Confirm.NONE,
    ui_skills=(UI_FOLDER_FILE,),
))
_add(Tool(
    name="settings",
    prompt_line='''- {{"action":"settings","page":"home|wifi|network|bluetooth|display|sound|battery|power|update|apps|storage|notifications|privacy|personalization|background|mouse|keyboard|language|time|default_apps|about|vpn"}}''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_SETTINGS_CLOSE_SLEEP,),
))
_add(Tool(
    name="brightness",
    prompt_line='''- {{"action":"brightness","mode":"up|down|set","level":<0-100, only when mode is set>}}   (screen ki roshni / brightness)''',
    keywords=("brightness", "roshni", "روشنی", "برائٹنس"),
    keyword_rank=11,
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_LAPTOP_QUICK,),
))
_add(Tool(
    name="battery",
    prompt_line='''- {{"action":"battery"}}   (battery kitni hai / charging)''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="loud",
    ui_skills=(UI_LAPTOP_QUICK,),
))
_add(Tool(
    name="window",
    prompt_line='''- {{"action":"window","mode":"show_desktop|switch|minimize|maximize|task_view"}}''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_LAPTOP_QUICK,),
))
_add(Tool(
    name="close_app",
    prompt_line='''- {{"action":"close_app","app":"<app name in English, e.g. chrome, notepad, word, whatsapp>"}}   (band karo an APP, not the laptop)''',
    network=Net.OFFLINE,
    confirm=Confirm.ALWAYS, confirm_note="actions/laptop.py:287 (Edge aur list se bahar wali app pehle hi mana)",
    ui_skills=(UI_SETTINGS_CLOSE_SLEEP,),
))
_add(Tool(
    name="theme",
    prompt_line='''- {{"action":"theme","mode":"dark|light"}}   (Windows dark mode / light mode)''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    routine="quiet",
    ui_skills=(UI_LAPTOP_QUICK,),
))
_add(Tool(
    name="git_push",
    prompt_line='''- {{"action":"git_push","project":"<project name the user said, e.g. huzaifa, online academy; empty if not said>","message":"<commit message if the user said one, else empty>"}}   (push / upload code to GitHub; project can be ANY folder/project name the user says, e.g. pos, labourly job board, pak ev)''',
    keywords=("code push", "push kar", "push kr", "push karo", "github par daal", "github pe daal", "پش کر",
              "پش کرو"),
    keyword_rank=10,
    network=Net.ONLINE,  # git fetch / push (actions/git_push.py:319)
    confirm=Confirm.ALWAYS,
    confirm_note="actions/git_push.py:397 aakhri tasdeeq hamesha; :357, :366, :372, :380, :384 masle par",
    ui_skills=(UI_PUSH,),
))
_add(Tool(
    name="deploy",
    prompt_line='''- {{"action":"deploy","project":"<project name>","new":false}}   (put code LIVE on the server / website: "… live karo", "… deploy karo", "website par daal do". new=true ONLY when the user says it is a NEW project going live for the first time)''',
    keywords=("live kar", "live kr", "deploy", "لائیو کر", "ڈیپلائے"),
    keyword_rank=9,
    network=Net.ONLINE,  # ssh ke zariye server
    confirm=Confirm.ALWAYS, confirm_note="actions/deploy.py:466 (jaanch ke baad), :493 (switch se pehle)",
    ui_skills=(UI_DEPLOY,),
))
_add(Tool(
    name="git_projects",
    prompt_line='''- {{"action":"git_projects"}}   (list the code projects that can be pushed: "projects ki list dikhao", "kaun kaun se projects hain")''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
))
_add(Tool(
    name="relay",
    prompt_line='''- {{"action":"relay"}}   (send Claude Code's latest report to the ChatGPT chat open in the browser and bring back its next prompt: "report chatgpt ko bhejo", "chatgpt se agla prompt lao")''',
    network=None,  # handler khud request nahi karta; browser mein ChatGPT (OpenAI) ko jata hai
    confirm=Confirm.ALWAYS,
    confirm_note="actions/relay.py relay_send: report bhejne se pehle, aur prompt clipboard par rakhne se pehle",
    ui_skills=(UI_RELAY,),
))
_add(Tool(
    name="screen_ask",
    prompt_line='''- {{"action":"screen_ask","question":"<the question about what is on screen>"}}   ("screen par kya hai", "ye error kya hai", "screen dekh kar batao", "is page ka khulasa")''',
    network=Net.ONLINE,  # screenshot Gemini ko
    confirm=Confirm.CONDITIONAL, confirm_note="actions/screen.py:88 har session mein pehli dafa ijazat",
    ui_skills=(UI_SCREEN,),
))
_add(Tool(
    name="screen_task",
    prompt_line='''- {{"action":"screen_task","task":"<the multi-step task, clear, in English>"}}   (do something INSIDE an open app/website by looking at the screen and clicking/typing, usually when the user says "screen dekh kar ... karo"; never for things another action can do directly)''',
    network=Net.ONLINE,  # screenshots Gemini ko
    confirm=Confirm.CONDITIONAL,
    confirm_note="actions/screen.py:88 session ki pehli ijazat, :269 har ahem (risky) qadam par",
    ui_skills=(UI_SCREEN,),
))
_add(Tool(
    name="recall",
    prompt_line='''- {{"action":"recall","query":"<the user's question>"}}   (questions about the user's OWN life or things they told you before: "meri chabi kahan hai", "mera naam kya hai", "mujhe kya pasand hai", "kya yaad hai")''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    ui_skills=(UI_MEMORY,),
))
_add(Tool(
    name="remember",
    prompt_line='''- {{"action":"remember","fact":"<the thing to remember, in the user's words>"}}   ("yaad rakho ke ...")''',
    keywords=("yaad rakh", "yad rakh", "yaad rkh", "yad rkh", "یاد رکھ"),
    keyword_rank=4,
    privacy=Privacy.LOCAL_ONLY,
    network=Net.OFFLINE, confirm=Confirm.NONE,
    ui_skills=(UI_MEMORY,),
))
_add(Tool(
    name="forget",
    prompt_line='''- {{"action":"forget","query":"<what to forget>","all":false}}   ("... bhool jao"; all=true for "sab kuch bhool jao")''',
    keywords=("bhool ja", "bhul ja", "بھول جا"),
    keyword_rank=5,
    privacy=Privacy.LOCAL_ONLY,
    network=Net.OFFLINE,
    confirm=Confirm.ALWAYS, confirm_note="actions/memory.py:225 (sab), :228 (ek baat)",
    ui_skills=(UI_MEMORY,),
))
_add(Tool(
    name="reminder",
    prompt_line='''- {{"action":"reminder","text":"<what to remind, Roman Urdu>","minutes":<number if user said X minute/ghante baad>,"at":"<HH:MM 24-hour if user said a clock time>","fixed":<true if user said subah/dopahar/shaam/raat/am/pm>}}''',
    keywords=("yaad dila", "yad dila", "yaad karwa", "reminder", "alarm", "یاد دلا", "یاد کروا", "الارم"),
    keyword_rank=1,
    privacy=Privacy.LOCAL_ONLY, skip_memory=True,
    network=Net.OFFLINE, confirm=Confirm.NONE,
    ui_skills=(UI_REMINDER,),
))
_add(Tool(
    name="weather",
    prompt_line='''- {{"action":"weather","city":"<city name, or empty if not said>"}}''',
    keywords=("mausam", "mosam", "weather", "موسم"),
    keyword_rank=6,
    network=Net.ONLINE,  # wttr.in (jarvis.py weather)
    confirm=Confirm.NONE,
    routine="loud",
    ui_skills=(UI_WEATHER,),
))
_add(Tool(
    name="brief",
    prompt_line='''- {{"action":"brief"}}   (the day's summary: time, date, weather, next namaz, today's reminders: "good morning", "aaj ka khulasa", "aaj ka din kaisa hai", "agli namaz kab hai")''',
    network=Net.OPTIONAL,  # mausam wttr.in se; na mile to baaqi khulasa offline (actions/routine.py daily_brief)
    confirm=Confirm.NONE,
    routine="loud",
    ui_skills=(UI_BRIEF,),
))
_add(Tool(
    name="routine",
    prompt_line='''- {{"action":"routine","name":"<routine name the user said>"}}   (run a saved routine: "kaam shuru wali routine chalao", "raat wali routine")''',
    network=None,  # routine ke qadam par mabni (weather / brief / open_website ho sakte hain)
    confirm=Confirm.NONE,
    confirm_note="routine khud nahi poochti; qadam sirf bina-confirm wale kaam (actions/routine.py _valid_step)",
    ui_skills=(UI_ROUTINES,),
))
_add(Tool(
    name="build",
    prompt_line='''- {{"action":"build","task":"<what to build, clear and complete, in English>","update":false}}   (make something NEW: a page, website, app, game, calculator, form, script. update=true when the user wants to change the thing just built: "is mein ... daal do", "is ka rang badlo")''',
    network=Net.ONLINE,  # Gemini
    confirm=Confirm.CONDITIONAL, confirm_note="actions/build.py:186 sirf niji lagne wale kaam par",
    ui_skills=(UI_BUILD,),
))
_add(Tool(
    name="coding_task",
    prompt_line='''- {{"action":"coding_task","task":"<clear task for the coding agent, in English>"}}   (ONLY for work inside the user's existing project: "project mein", "coding agent", "aider")''',
    network=None,  # handler aider ki window kholta hai; aider ka model config par mabni
    confirm=Confirm.ALWAYS, confirm_note="actions/coding.py:535",
    ui_skills=(UI_CODING,),
))
_add(Tool(
    name="type_text",
    prompt_line='''- {{"action":"type_text","text":"<text to type where the cursor is>"}}''',
    network=Net.OFFLINE,
    confirm=Confirm.ALWAYS, confirm_note="actions/system.py:157 (terminal ya na pehchani window pehle hi mana)",
    ui_skills=(UI_TYPE,),
))
_add(Tool(
    name="time",
    prompt_line='''- {{"action":"time"}}''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    confirm_note="jarvis.py run() khud jawab deta hai (do_action tak nahi jata)",
    routine="loud",
))
_add(Tool(
    name="exit",
    prompt_line='''- {{"action":"exit"}}   (when user says stop/band/bye)''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    confirm_note="jarvis.py run() khud sambhalta hai (do_action tak nahi jata)",
))
_add(Tool(
    name="save_contact",
    prompt_line='''- {{"action":"save_contact","name":"<person's name in Roman Urdu, lowercase>","number":"<digits as said>"}}''',
    keywords=("number save", "number add", "number likh", "contact save", "contact add",
              "number mehfooz", "نمبر سیو", "نمبر ایڈ", "نمبر محفوظ", "نمبر لکھ", "کانٹیکٹ"),
    keyword_rank=2,
    privacy=Privacy.LOCAL_ONLY, skip_memory=True,
    network=Net.OFFLINE,
    confirm=Confirm.ALWAYS, confirm_note="jarvis.py:165 save_contact",
))
_add(Tool(
    name="delete_contact",
    prompt_line='''- {{"action":"delete_contact","name":"<name from the contacts list>"}}''',
    keywords=("number hata", "number delete", "number mita", "contact hata", "contact delete",
              "نمبر ہٹا", "نمبر ڈیلیٹ", "نمبر مٹا"),
    keyword_rank=3,
    privacy=Privacy.LOCAL_ONLY, skip_memory=True,
    network=Net.OFFLINE,
    confirm=Confirm.ALWAYS, confirm_note="jarvis.py:185 delete_contact",
))
_add(Tool(
    name="chat",
    prompt_line='''- {{"action":"chat","reply":"<short answer>"}}   (greetings, small talk, or anything else; real questions use ask)''',
    network=Net.OFFLINE, confirm=Confirm.NONE,
    confirm_note="jarvis.py run() jawab offline awaaz mein bolta hai (do_action mein sirf khaali jawab par 'Ji?')",
))
