"""WhatsApp ke kaam: app kholna, message (haan/nahi ke baad, sirf sahi window aur sahi text par Enter), aur call
(sahi chat ki marker se tasdeeq, phir sirf usi window ke andar call button ki tasveer par click).

Import par koi kaam nahi: sirf functions banti hain. WhatsApp, clipboard, screen ya network import par nahi
chhuye jate.

Shared objects: koi nayi state nahi. CONTACTS (find_contact ke zariye) huzaifa.contacts wali wahi EK dict;
Windows API helpers huzaifa.winapi wali wahi EK copy (koi naya WinDLL/handle nahi); confirm() huzaifa.confirm
wala (wahi sakht haan/nahi aur _CONFIRMING). Call button ki tasveerein BASE / "images" (project root) se.

Dependency sirf neeche ki taraf: config, contacts, logsetup, tts, confirm, winapi. Ye module jarvis.py ko
import nahi karta.
"""

import os
import time
import traceback
import urllib.parse

import pyautogui
import pyperclip

from huzaifa import cancel as _cancel  # Batch C Completion Pass: audit ka nateeja (sirf standard library module)
from huzaifa.config import BASE, CONFIG
from huzaifa.confirm import confirm
from huzaifa.contacts import CONTACTS_UNAVAILABLE, CONTACTS_UNAVAILABLE_MESSAGE, find_contact, is_assistant_name
from huzaifa.logsetup import print_private, redact
from huzaifa.tts import speak
from huzaifa.winapi import _clipboard_restore, _clipboard_snapshot, foreground_window, window_rect


def whatsapp_open():
    os.startfile("whatsapp:")


_ASSISTANT_HINT = ("ChatGPT WhatsApp contact nahi hai, is liye kuch nahi bheja. Report ChatGPT ko bhejni ho to kahein: "
                   "report ChatGPT ko bhejo.")


@_cancel.reports("whatsapp_message")  # Enter dabaya = unknown (delivery ki tasdeeq nahi); "nahi" = cancelled
def whatsapp_message(contact: str, message: str):
    if CONTACTS_UNAVAILABLE.is_set():  # M2: contacts storage ka masla (naam ghayab hone ka ghalat taassur nahi)
        speak(CONTACTS_UNAVAILABLE_MESSAGE)
        return
    who, number = find_contact(contact)
    if not number:
        if is_assistant_name(contact):  # R-M4: "chatgpt ko bhej do" ghalti se yahan aaya (number add karne ka mat kaho)
            speak(_ASSISTANT_HINT)
            return
        # M2: plaintext contacts.json haath se badalne ka mashwara nahi (encrypted mode mein woh sirf backup hai)
        speak(f"{contact} ka number contacts mein nahi mila. Pehle kahein: {contact} ka number save karo.",
              sensitive=True)
        return
    if not message:
        speak("Message kya bhejna hai, ye samajh nahi aaya.")
        return
    os.startfile(f"whatsapp://send?phone={number}&text={urllib.parse.quote(message)}")
    time.sleep(CONFIG.get("whatsapp_wait_seconds", 5))
    hwnd, title, exe = foreground_window()
    if not is_whatsapp_window(title, exe):
        speak("WhatsApp ki window samne nahi aayi, is liye message nahi bheja.")
        print_private(f"(Samne ye window thi: '{title}' / {exe})", f"(Samne ye window thi: {redact(title)} / {exe})")
        return
    if not confirm(f"{who} ko ye message bhejun: {message}?", setting_applies=True, sensitive=True):
        speak("Theek hai, nahi bheja. Message box mein likha hua hai.")
        return
    if send_if_whatsapp_ready(hwnd, message):
        speak("Message bhej diya.")
        # Audit: sahi window + sahi text par Enter dabaya, lekin message pahuncha ya nahi ye code pakka nahi karta
        return _cancel.UNKNOWN
    else:
        speak("WhatsApp ki window ya message wesa nahi tha jesa hona chahiye, is liye nahi bheja. "
              "Message box check karke khud bhej dein.")


def is_whatsapp_window(title: str, exe: str) -> bool:
    """Sirf WhatsApp Desktop app (browser wala WhatsApp Web nahi)."""
    return "whatsapp" in exe or (exe == "applicationframehost.exe" and "whatsapp" in title.lower())


def is_same_whatsapp(hwnd) -> bool:
    """Samne abhi bhi wohi WhatsApp Desktop window hai?"""
    now_hwnd, title, exe = foreground_window()
    return bool(hwnd) and now_hwnd == hwnd and is_whatsapp_window(title, exe)


def read_whatsapp_box(hwnd):
    """Wohi WhatsApp window samne ho to message box ka text parho (Ctrl+A, Ctrl+C).
    Clipboard ka poora purana data pehle bachaya aur baad mein wapas rakha jata hai.
    Wapas: text, ya "" (box khaali / kuch copy nahi hua), ya None (window badli, clipboard bacha nahi
    sake, ya koi ghalti — yani pakka kuch nahi kaha ja sakta)."""
    if not is_same_whatsapp(hwnd):
        return None
    saved = _clipboard_snapshot()
    if saved is None:
        print("(Clipboard abhi kisi aur program ke paas hai, is liye jaanch nahi ki)")
        return None
    marker = f"__huzaifa_clip_{time.time()}__"
    text = None
    try:
        pyperclip.copy(marker)
        if is_same_whatsapp(hwnd):
            pyautogui.hotkey("ctrl", "a")
            time.sleep(0.15)
            pyautogui.hotkey("ctrl", "c")
            time.sleep(0.35)
            got = pyperclip.paste()
            text = "" if got == marker else got
    except Exception as e:
        print(f"(Message box parh nahi saka: {e})")
        text = None
    finally:
        if not _clipboard_restore(saved):
            print("(Purana clipboard poori tarah wapas nahi rakh saka)")
    return text


def send_if_whatsapp_ready(hwnd, message: str) -> bool:
    """Enter tabhi dabao jab (1) samne wohi WhatsApp window ho jo message kholne par thi, aur
    (2) message box mein bilkul wohi message likha ho. Warna kuch na dabao, False."""
    box_text = read_whatsapp_box(hwnd)
    if box_text is None:
        print("(WhatsApp ki wohi window ya message box pakka nahi parh saka)")
        return False
    if " ".join(box_text.split()) != " ".join(message.split()):
        print("(Message box mein wohi message nahi mila)")
        return False
    # Jaanch aur Enter ke beech window na badli ho
    if not is_same_whatsapp(hwnd):
        print("(Jaanch ke baad window badal gayi)")
        return False
    pyautogui.press("enter")
    return True


def click_image(image_name: str, wait: float = 10, hwnd=None) -> bool:
    """Tasveer dhoond kar click karo. hwnd diya ho to sirf USI window ke andar dhoondo, aur click se
    foran pehle check karo ke samne wohi WhatsApp window hai aur jagah window ke andar hai."""
    path = BASE / "images" / image_name
    if not path.exists():
        speak(f"images folder mein {image_name} nahi mili. README dekh kar call button ki tasveer save karein.")
        return False
    end = time.time() + wait
    while time.time() < end:
        region = None
        if hwnd is not None:
            if not is_same_whatsapp(hwnd):
                print("(WhatsApp ki wohi window samne nahi, click nahi kiya)")
                return False
            rect = window_rect(hwnd)
            screen_w, screen_h = pyautogui.size()
            if not rect:
                return False
            left, top = max(0, rect[0]), max(0, rect[1])
            right, bottom = min(screen_w, rect[2]), min(screen_h, rect[3])
            if right - left < 50 or bottom - top < 50:
                print("(WhatsApp ki window screen par theek se nazar nahi aa rahi)")
                return False
            region = (left, top, right - left, bottom - top)
        try:
            spot = pyautogui.locateCenterOnScreen(str(path), confidence=0.8, region=region)
        except Exception:
            spot = None
        if spot:
            if hwnd is not None:  # dhoondne aur click ke beech kuch na badla ho
                rect = window_rect(hwnd)
                inside = rect and rect[0] <= spot[0] < rect[2] and rect[1] <= spot[1] < rect[3]
                if not is_same_whatsapp(hwnd) or not inside:
                    print("(Click se pehle window badal gayi, click nahi kiya)")
                    return False
            pyautogui.click(spot)
            return True
        time.sleep(0.7)
    return False


@_cancel.reports("whatsapp_call")  # button daba = unknown (call lagi ya nahi pata nahi); "nahi" = cancelled
def whatsapp_call(contact: str, video: bool = False):
    if CONTACTS_UNAVAILABLE.is_set():  # M2: contacts storage ka masla
        speak(CONTACTS_UNAVAILABLE_MESSAGE)
        return
    who, number = find_contact(contact)
    if not number:
        if is_assistant_name(contact):  # R-M4
            speak(_ASSISTANT_HINT)
            return
        speak(f"{contact} ka number contacts mein nahi mila.", sensitive=True)  # M2: contacts.json ka zikr nahi
        return
    kind = "video call" if video else "call"
    if not confirm(f"{who} ko {kind} karun?", setting_applies=True, sensitive=True):
        speak("Theek hai, call nahi ki.")
        return
    clicked = False
    marker_may_remain = False
    try:
        # 1) Chat ko ek nishan (marker) ke sath kholo. Ye nishan sirf usi chat ke message box mein aata hai
        #    jo isi link ne kholi, is liye is se pakka hota hai ke sahi shakhs ki chat samne hai.
        #    Nishan kabhi bheja nahi jata (Enter nahi dabta), aur call se pehle mita diya jata hai.
        marker = f"huzaifa-call-check-{int(time.time() * 1000)}"
        os.startfile(f"whatsapp://send?phone={number}&text={urllib.parse.quote(marker)}")
        marker_may_remain = True
        time.sleep(CONFIG.get("whatsapp_wait_seconds", 5))

        # 2) Samne WhatsApp Desktop hi ho
        hwnd, title, exe = foreground_window()
        if not is_whatsapp_window(title, exe):
            print_private(f"(Samne ye window thi: '{title}' / {exe})", f"(Samne ye window thi: {redact(title)} / {exe})")
            speak(f"WhatsApp ki window samne nahi aayi, is liye {kind} nahi ki.")
            return

        # 3) Message box mein bilkul wohi nishan ho = sahi chat
        box = read_whatsapp_box(hwnd)
        if box is None or box.strip() != marker:
            print_private(f"(Message box mein nishan nahi mila: {box!r})",
                          f"(Message box mein nishan nahi mila: {redact(box)})")
            speak(f"Ye pakka nahi ho saka ke {who} ki chat khuli hai, is liye {kind} nahi ki.", sensitive=True)
            return

        # 4) Nishan mitao, aur pakka karo ke mit gaya (box khaali)
        if not is_same_whatsapp(hwnd):
            speak(f"WhatsApp ki window badal gayi, is liye {kind} nahi ki.")
            return
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.15)
        pyautogui.press("delete")
        time.sleep(0.3)
        if read_whatsapp_box(hwnd) != "":
            speak(f"Chat ki jaanch wala lafz mit nahi saka, is liye {kind} nahi ki.")
            return
        marker_may_remain = False

        # 5) Call ka button sirf isi WhatsApp window ke andar dhoondo, har click se pehle window check
        steps = CONFIG.get("video_call_steps" if video else "call_steps", [])
        if not steps:
            speak(f"Config mein {kind} ke button ki tasveer set nahi. {who} ki chat khol di hai, button khud daba dein.",
                  sensitive=True)
            return
        for img in steps:
            if not click_image(img, hwnd=hwnd):
                if clicked:
                    speak(f"{kind} ka pehla button daba diya tha, lekin agla qadam nahi ho saka. Screen check kar lein.")
                    return _cancel.UNKNOWN  # audit: ek button dab chuka tha, call shuru hui ho sakti hai
                else:
                    speak(f"{kind} ka button WhatsApp mein nahi mila ya window badal gayi, is liye {kind} nahi ki. "
                          f"{who} ki chat khuli hai, chahen to button khud daba dein.", sensitive=True)
                return
            clicked = True
            time.sleep(1.5)
        # Click hua, lekin call waqai lagi ya nahi ye check nahi ho sakta: sach batao
        speak(f"{who} ki chat mein {kind} ka button daba diya hai. Call lagi ya nahi, screen par dekh lein.",
              sensitive=True)
        return _cancel.UNKNOWN  # audit: wahi sach (call lagi ya nahi pakka nahi)
    except Exception as e:
        print(f"(WhatsApp call mein masla: {e})")
        traceback.print_exc()
        if clicked:
            speak(f"{kind} ka button dabne ke baad masla aaya. Screen check kar lein.")
            return _cancel.UNKNOWN  # audit: button dab chuka tha (failed kehna call ko chhupa sakta tha)
        else:
            speak(f"Masla aa gaya, is liye {kind} nahi ki.")
    finally:
        if marker_may_remain:
            speak("WhatsApp ke message box mein ek jaanch wala lafz reh gaya ho sakta hai. Wo bheja nahi gaya, use mita dein.")
