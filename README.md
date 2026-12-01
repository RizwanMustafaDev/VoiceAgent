# Huzaifa – Free Voice Assistant (Windows)

Aap kamre mein aa kar kahen **"Huzaifa, WhatsApp kholo"** ya **"Huzaifa, Ali ko message karo ke main 5 baje aunga"**, aur ye kaam kar dega. Sab kuch free hai.

## Kya kya kar sakta hai
- WhatsApp kholna, kisi ko message bhejna, call / video call lagana
- Koi bhi app kholna (Chrome, Notepad, VS Code...)
- Website kholna, Google search, YouTube par gaana/video seedha chalana
- Coding agent (Aider) ko kaam dena
- Jahan cursor ho wahan text likhna
- Waqt aur tareekh batana, chhote sawalon ke jawab dena
- Volume aur gaane control karna, screenshot, laptop lock/shutdown, reminder, mausam

## Naye features (November 2026)
- **Interface:** Huzaifa shuru hote hi apni window (Edge app) mein HUD interface kholta hai: chat, mic, likhi commands, ROKO button, Yaaddasht / Salahiyatein / Tarteebaat. Sirf `127.0.0.1` par, har session ka khufiya token.
- **Tez dimagh (hybrid):** aam commands Gemini (free tier, `GEMINI_API_KEY` Windows environment variable mein) se ~2 second mein; niji commands (message, contacts, numbers, reminder, yaaddasht) laptop ke Ollama par. `config.json` mein `"brain": "hybrid" | "gemini" | "ollama"`.
- **Sawal ka jawab:** "login page kaise banate hain", "google se pata karo …" – poora jawab interface mein (code + Copy), khulasa awaaz mein.
- **Bana kar do:** "ek calculator app bana do", phir "is mein dark mode daal do" – files `build_folder` (`E:\Huzaifa Projects`) ke naye folder mein, browser mein khulti hain (kabhi khud nahi chalti).
- **Laptop control:** folder/file dhoondna, Windows settings, brightness, battery, windows, app band karna, dark/light mode, sleep.
- **Yaaddasht:** "yaad rakho ke …", "meri chabi kahan hai", "… bhool jao" – sirf laptop par (`%LOCALAPPDATA%\Huzaifa\memory.json`). Interface se ek saath kai baatein.
- **Screen dekh kar:** "screen par ye error kya hai", "screen dekh kar YouTube par naat search karo" – screenshot Google Gemini ko jata hai, is liye ijazat (likh kar): **awaaz se aayi** screen request par har dafa; **likhi** aam request par har session mein pehli dafa, aur niji lagne wali likhi request par har dafa. ROKO / mouse kone mein = foran stop.
- **Baat-cheet (follow-up) mode: filhaal band.** Jawab ke baad naam ke baghair khud sunna privacy ki wajah se band hai (`"followup_seconds"` ka abhi asar nahi). Awaaz mode mein har nayi command se pehle naam (laptop par pehchana jata hai) dobara lena zaroori hai. Interface mein likhi command ke liye naam ki zaroorat nahi, aur haan/nahi hamesha likh kar diya jata hai (interface ki chat mein; text mode mein console mein).
- **Aaj ka khulasa:** din mein Huzaifa pehli dafa chale (ya "good morning" / "aaj ka khulasa" / "agli namaz kab hai" kahen) to: din, tareekh, waqt, mausam, agli namaz (bilkul offline hisaab, Karachi tareeqa + Hanafi Asr), battery kam ho to, aur aaj ke baaqi reminders (sirf offline awaaz mein). Khud wala khulasa band karna ho to `"auto_brief": false`.
- **Routines:** ek jumla, kai kaam: "kaam shuru karo" (VS Code + Chrome), "good night" (dark mode, brightness 30, awaaz 20). Ya "raat wali routine chalao". Apni routine `config.json` ke `"routines"` mein likhein: `"phrases"` (jumle) aur `"steps"` (kaam: `open_app` sirf list wali apps, `open_folder`, `open_website` sirf https, `volume`, `brightness`, `theme`, `media`, `window`, `settings`, `youtube`, `brief`, `weather`, `battery`, `time`). Message, call, band karna, push ya deploy jaise haan/nahi wale kaam routine mein nahi chalte.
- **ChatGPT relay:** "report chatgpt ko bhejo" kahein. Claude Code ki aakhri report (`%LOCALAPPDATA%\Huzaifa\relay\report.md`) Chrome mein khuli ChatGPT chat ko hisson mein jati hai, aur ChatGPT ka agla prompt interface mein aata hai. Do dafa "haan": bhejne se pehle, aur prompt clipboard par rakhne se pehle. Claude Code mein Ctrl+V aur Enter aap khud dabate hain. ChatGPT wala tab samne khula hona chahiye; intezar ke dauran Chrome ko samne rehne dein. ROKO se ruk jata hai.
- **Saaf Urdu awaaz:** aam jumle Urdu likhai mein badal kar Microsoft ki Urdu awaaz, aur mp3 cache (`%LOCALAPPDATA%\Huzaifa`) – baar baar wale jumle foran.

### Misaalein (pehle "Huzaifa" kahen)
| Kaam | Kya kahen |
|---|---|
| Gaana | "YouTube par Atif Aslam ka gaana chalao" |
| Volume | "awaaz barha do" · "awaaz kam karo" · "volume 40 kar do" · "mute karo" |
| Gaana rokna | "gaana roko" · "agla gaana" · "pichla gaana" |
| Screenshot | "screenshot lo" (Pictures\Huzaifa Screenshots mein save hota hai) |
| Laptop | "laptop lock karo" · "laptop band karo" · "restart karo" · "shutdown cancel karo" |
| Reminder | "10 minute baad yaad dilana chai bani hai" · "shaam 7 baje yaad dilana namaz" |
| Mausam | "mausam kaisa hai" · "Karachi ka mausam batao" |
| Contact | "Bilal ka number save karo 0300 1234567" · "Bilal ka number hata do" |
| Band | "band ho jao" (sirf Huzaifa band hota hai; laptop tab band hota hai jab "laptop" kahen) |

- Number save karne se pehle Huzaifa number ek ek digit bol kar poochta hai. Ghalat ho to jawab mein "nahi" likh dein (haan/nahi hamesha likh kar, neeche "Zaroori baatein" dekhein).
- Har baat aur har masla `logs\huzaifa.log` mein waqt ke sath likha jata hai. Kuch ghalat ho to ye file dekhein ya Claude ko dikhayen. Log nahi chahiye to `config.json` mein `"log_enabled": false` likh dein.

- Shutdown aur restart dono se pehle "haan ya nahi" poochta hai (jawab likh kar), phir 60 second deta hai, taake aap rok saken.
- Rokne ke liye kahen ya likhein "Huzaifa, shutdown cancel karo" (ye bhi "haan ya nahi" poochta hai: saaf "haan" likhein). Ya khud rokna ho to Windows mein `Win + R` daba kar `shutdown /a` likhein aur Enter dabayen.
- Reminders `reminders.json` mein save hote hain, Huzaifa band ho kar dobara chale to bhi yaad rehte hain. Agar "5 baje" kahen aur subah/shaam na batayen, to jo 5 baje pehle aaye us par yaad dilata hai.
- Mausam ke liye shehar na batayen to internet se aap ka shehar andaza lagata hai. Hamesha ek hi shehar chahiye to `config.json` mein `"city": "Lahore"` likh dein.

## Setup (ek dafa karna hai)

### 1. Python install karein
python.org se **Python 3.11 ya 3.12** download karein. Install karte waqt **"Add Python to PATH"** ka box zaroor tick karein.

### 2. Ollama install karein (AI ka dimagh, free)
ollama.com/download se Windows wala installer chalayen. Phir **CMD** khol kar:
```
ollama pull qwen2.5:3b
```
- 8 GB RAM: `qwen2.5:3b` (default) theek hai
- 16 GB RAM ya zyada: `qwen2.5:7b` lein, ye Urdu behtar samajhta hai. Phir `config.json` mein `ollama_model` bhi badal dein.

### 3. Libraries install karein
Is folder mein CMD kholen (folder ke address bar mein `cmd` likh kar Enter) aur chalayen:
```
pip install -r requirements.txt
```

### 4. Contacts daalein
`contacts.json` Notepad mein kholen aur apne log likhein. Number country code ke sath likhein, `+` ya `0` ke baghair:
```
{
  "ali": "923001234567",
  "ammi": "923211234567"
}
```

### 5. WhatsApp Desktop
Microsoft Store se **WhatsApp** install karke phone se link kar lein.

### 6. Call button ki tasveer (sirf call ke liye)
1. WhatsApp mein kisi ki chat kholen.
2. **Windows + Shift + S** daba kar sirf **call wale button** ka chhota sa screenshot lein.
3. Paint mein paste karke is folder ke andar `images` folder mein `call_button.png` naam se save karein.
4. Video call ke liye bhi isi tarah `video_call_button.png` bana lein.

Agar call button dabane ke baad WhatsApp ek aur option dikhata hai (jaise "Voice call"), to uski tasveer bhi le lein aur `config.json` mein dono likhein:
`"call_steps": ["call_button.png", "voice_call_option.png"]`

## Chalana
```
python jarvis.py
```
Pehle bina mic ke test karna ho to:
```
python jarvis.py --text
```

Band karne ke liye kahen "Huzaifa band ho jao", ya CMD mein **Ctrl + C** dabayen.
Emergency: mouse ko screen ke **upar wale baayen kone** mein le jayen, sab ruk jayega.

## "Huzaifa" ko laptop par hi sunna (ek dafa training, ~5 minute)
`TRAIN_WAKEWORD.bat` par double-click karein aur hidayat par amal karein:
1. Har beep par ek dafa "Huzaifa" kahen (25 dafa). Kabhi aahista, kabhi zor se, kabhi door se.
2. Diye gaye jumle parhein, phir thori der baat karein, phir khamosh rahein.
3. Aakhir mein live test hota hai: naam lein to "✓ Naam suna!" aana chahiye.

**Phir `TEST_WAKEWORD.bat` chalayen:** screen batati hai kab baat karni hai aur kab naam lena hai. Aakhir mein batata hai kitne naam pakre aur kitne ghalat trigger hue. Ghalat trigger hon to console mein "haan" likhein: aap ki un baaton se model khud behtar ho jata hai. 2-3 dafa ye karne se kaafi farq parta hai.

**Awaaz mode sirf aap ki rajamandi se:** default mein mic band hai aur Huzaifa sirf likhi command leta hai. Sab se aasan: interface mein **"mic on karo"** likhein. Aap ki ye likhi command hi rajamandi hai (alag haan/nahi nahi): Huzaifa "Mic on kar diya" keh kar `config.json` mein `"voice_cloud_consent": true` aur `"wake_engine": "local"` khud save kar deta hai. Kya Google/Gemini ko jata hai, ye har startup par chat ke notice mein likha hota hai (awaaz mein sirf chhota jumla). **"mic band karo"** (likh kar ya bol kar) mic foran band karta hai aur rajamandi wapas `false` kar deta hai (agli dafa bhi band); save na ho sake to Huzaifa saaf batata hai ke agli dafa awaaz dobara on ho sakti hai. Interface ka **mic button** sirf filhaal (is session ke liye) mic band/on karta hai, rajamandi nahi badalta. Mic ke liye wazeh alfaaz chahiyein ("mic", "microphone", "awaaz mode", "voice mode"); akela "voice" ya "sunna" mic ki command nahi. Hath se bhi `config.json` mein dono values set kar sakte hain. Local model sahi load hona zaroori hai. Tab naam laptop par hi pehchana jata hai, beep ke baad command bolein, aur sirf naam ke baad wali command ki awaaz Google Speech ko jati hai (naam se pehle ki koi awaaz nahi). Haan/nahi hamesha likh kar hota hai. Contacts dastyab na hon to awaaz hamesha band rehti hai.
- **Threshold:** `"wakeword_threshold"` sirf **0.30 se 0.99** tak maana jata hai (ya `null`: model ka apna threshold). Is had se bahar, ya number ke ilawa kuch bhi ho, to local model nakaam samjha jata hai aur awaaz mode band ho jata hai (text mode).
  - Naam baar baar chhoot jaye: threshold thora kam karein (maslan 0.05 kam), lekin 0.30 se neeche nahi.
  - Bina naam ke trigger ho: threshold thora barhayein (maslan 0.05 zyada).
  - Har tabdeeli ke baad `TEST_WAKEWORD.bat` se jaanch lein ke kitne naam pakre aur kitne ghalat trigger hue. Har ghalat trigger ka matlab hai ke kuch second ki awaaz Google ko gayi, is liye ghalat triggers kam rakhna zaroori hai.
  - Model ki asal durusti aur ghalat triggers ki rate sirf `TEST_WAKEWORD.bat` jaise asal test se pata chalti hai; code ki jaanch (shapes, numbers, threshold ki had) ye saabit nahi karti.
- `"wake_engine": "google"` (har baat Google ko) wala purana tareeqa ab band hai: is par awaaz mode nahi chalta, sirf likhi command.
- Naam ke baad lamba ruk jayen to Huzaifa "Ji, boliye?" poochega, phir 8 second mein command bolein.
- Huzaifa khud koi model download nahi karta. openWakeWord ki zaroori files na hon to awaaz band rehti hai.
- Awaaz ya mic badla ho to training dobara kar lein.

## Laptop on hote hi chalna
- `AUTOSTART_ON.bat`: laptop on hone ke 20 second baad Huzaifa chhoti window mein khud chal jayega. Kisi masle se band ho jaye to khud dobara shuru ho jata hai.
- `AUTOSTART_OFF.bat`: ye band kar deta hai.

## Urdu awaaz
Huzaifa Microsoft ki free Urdu neural awaaz mein bolta hai (`edge-tts`, internet chahiye).
- Awaazein sun kar pasand karne ke liye `TEST_VOICE.bat` par double-click karein.
- `config.json` mein:
  - `"tts_voice"`: `"ur-PK-AsadNeural"` (mard), `"ur-PK-UzmaNeural"` (aurat)
  - `"tts_rate"`: tez bolwana ho to `"+15%"`, aahista ho to `"-10%"`
  - `"tts_engine"`: `"windows"` karne par purani offline English awaaz chalegi
- Internet na ho to ye khud hi Windows wali awaaz par chala jata hai.

## Coding agent (optional)
Default mein ye **Aider** chalata hai, jo free hai aur Ollama ke sath chalta hai:
```
pip install aider-install
aider-install
ollama pull qwen2.5-coder:7b
```
`config.json` mein `coding_project_folder` mein apne project ka path likhein, jaise `"C:\\Users\\Aap\\Desktop\\myproject"`.
Koi aur coding agent use karna ho to `coding_agent_command` badal dein. `{task}` ki jagah aapki boli hui hidayat aa jayegi.

## Masle aur hal
- **"Huzaifa" bolne par jawab nahi deta (awaaz mode):** naam laptop par local model pehchanta hai; naam ka Google ki likhai (`Suna: ...`) mein aana zaroori nahi. Pehle shuru ka paigham aur console dekhein ke awaaz mode on hai (rajamandi, `wake_engine: local`, model sahi load). Phir `TEST_WAKEWORD.bat` se naam pakarna jaanchein, aur zaroorat ho to `wakeword_threshold` 0.30–0.99 ke andar thora kam karein (upar wala hissa dekhein). `wake_words` sirf itna kaam karte hain ke likhai mein naam aa jaye to command se pehle hata diya jaye; naam pehchanne mein in ka koi kirdar nahi.
- **Urdu mein galat samajhta hai:** bada model lein (`qwen2.5:7b`), ya seedhe alfaaz bolein: "WhatsApp kholo", "Ali ko message karo...".
- **Sirf English mein bolna hai:** `speech_language` ko `"en-US"` kar dein.
- **PyAudio install nahi hota:** `pip install pipwin` phir `pipwin install pyaudio`, ya Python 3.11/3.12 use karein.
- **Message bhejte waqt Enter kahin aur chala gaya:** `whatsapp_wait_seconds` ko 7 ya 8 kar dein.

## Zaroori baatein
- Awaaz pehchanne ke liye Google ki free service lagti hai, is liye **internet chahiye**. AI ka dimagh (Ollama) aapke laptop par hi chalta hai.
- Shuru hote waqt Huzaifa batata hai agar `contacts.json` mein abhi tak namoona (dummy) numbers hain ya call button ki tasveer nahi hai.
- Huzaifa pichli 3 baatein yaad rakhta hai, is liye "aur usay ye bhi likh do" jaise follow-up bhi samajh sakta hai.
- Message bhejne, call aur doosre niji kaamon se pehle ye aap se **"haan ya nahi"** poochta hai, aur jawab **hamesha likh kar** diya jata hai (awaaz se kaha gaya "haan" kabhi Google ko nahi jata aur maana nahi jata):
  - Interface mein: chat ke likhne wale dabbe mein. Jawab **30 second** mein na aaye to kaam cancel.
  - Text mode / console mein: console mein likhein. **15 second** ke baad aaya jawab cancel maana jata hai.
  - Sirf saaf "haan" (jaise "haan", "haan ji", "haan bhej do", "yes") par kaam hota hai. "ji" ya "ok" akele, "nahi", koi lamba jumla, ya waqt par jawab na dena: kaam cancel.
- Message bhejne se pehle ye bhi check hota hai ke samne WhatsApp hi khula hai aur message box mein wohi message likha hai, warna Enter nahi dabata.
- `confirm_before_send: false` (abhi yahi set hai) WhatsApp message/call aur Windows search se app kholne ka sawal band karta hai, likhi aur boli dono commands par. Dhyan: awaaz ki likhai ghalat ho to message bhi ghalat ja sakta hai; sawal wapas chahiye to `true` kar dein. Awaaz se aaye halke kaam (yaad rakhna, reminder, screenshot, theme, routine, sawal) bhi seedha chalte hain; build, shutdown, push, deploy, contacts, bhulana, type karna waghaira par haan/nahi pehle jaisa lazmi hai.
- Laptop on aur unlocked hona chahiye, aur CMD wali window khuli rehni chahiye.
