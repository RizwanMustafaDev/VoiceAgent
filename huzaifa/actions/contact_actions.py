"""Contacts ke kaam (Batch A, 2026-11-30: jarvis.py se yahan): number save karna (haan/nahi ke baad), contact hatana,
aur number ko ek ek digit bolne ki shakal.

Data ka maalik huzaifa/contacts.py hi hai (CONTACTS dict, load/save, number nikalna, find_contact): yahan wahi EK
CONTACTS dict import hoti hai (nayi copy nahi). Pehle file mein likha jata hai, kamyab ho tabhi memory badalti hai
(pehle jaisa). Privacy: naam/number wale jumle aur haan/nahi ka sawal sirf offline awaaz (sensitive=True).
Import par koi kaam nahi. Dependency sirf neeche ki taraf: confirm, contacts, tts. Ye module jarvis.py ko import nahi
karta.
"""

from huzaifa import cancel as _cancel  # Batch C Completion Pass: audit ka nateeja (sirf standard library module)
from huzaifa.confirm import confirm
from huzaifa.contacts import (CONTACTS, CONTACTS_UNAVAILABLE, CONTACTS_UNAVAILABLE_MESSAGE, extract_phone_numbers,
                              find_contact, save_contacts)
from huzaifa.tts import speak


def spoken_number(number: str) -> str:
    """Number ko ek ek digit bolwao: '923001234567' -> '0 3 0 0, 1 2 3, 4 5 6 7'."""
    local = "0" + number[2:] if number.startswith("92") and len(number) == 12 else number
    groups = [local[:4], local[4:7], local[7:]] if len(local) == 11 else [local]
    return ", ".join(" ".join(g) for g in groups if g)


@_cancel.reports("save_contact")  # file mein save = success; "nahi" = cancelled; baaqi failed
def save_contact(name: str, number: str, command: str = ""):
    if CONTACTS_UNAVAILABLE.is_set():  # M2: asal list maloom nahi: nayi list se purani file kabhi overwrite nahi
        speak(CONTACTS_UNAVAILABLE_MESSAGE)
        return
    name = (name or "").lower().strip()
    # Number jumle se khud nikalo (AI lambe numbers mein ghalti kar sakta hai), na mile to AI wala
    # Pehle jumle mein se SIRF ek saaf phone number; na mile to AI wala (wohi sakht jaanch). Saare digits
    # jor kar nahi (waqt jaise "2 baje" ya doosre number number mein na milein).
    found = extract_phone_numbers(command)
    if len(found) > 1:
        speak("Jumle mein ek se zyada number mile, is liye save nahi kiya. Sirf ek number dobara boliye.")
        return
    if not found:
        found = extract_phone_numbers(number)
    number = next(iter(found)) if len(found) == 1 else None
    if not name:
        speak("Kis naam se save karun, ye samajh nahi aaya.")
        return
    if not number:
        speak(f"{name} ka number samajh nahi aaya. Poora number boliye, jaise zero teen sau, phir baaqi digits.",
              sensitive=True)
        return
    note = f"{name} pehle se save hai, us ka number badal kar " if name in CONTACTS else f"{name} ka number "
    if not confirm(f"{note}{spoken_number(number)} save karun?", sensitive=True):
        speak("Theek hai, save nahi kiya.")
        return
    updated = dict(CONTACTS)
    updated[name] = number
    try:  # pehle file mein; kamyab ho tabhi memory badlo
        save_contacts(updated)
    except Exception as e:
        print(f"(Contact save nahi ho saka: {e})")
        speak("Contact save nahi ho saka. Purani contacts file waisi hi hai.")
        return
    CONTACTS[name] = number
    speak(f"{name} ka number save ho gaya. Ab aap {name} ko message ya call kar sakte hain.", sensitive=True)
    return True  # audit: save_contacts() kamyab


@_cancel.reports("delete_contact")  # file se hata = success; "nahi" = cancelled; baaqi failed
def delete_contact(name: str):
    if CONTACTS_UNAVAILABLE.is_set():  # M2: "contacts mein nahi mila" ka ghalat taassur nahi
        speak(CONTACTS_UNAVAILABLE_MESSAGE)
        return
    who, _ = find_contact(name)
    if not who:
        speak(f"{name} contacts mein nahi mila.", sensitive=True)
        return
    if not confirm(f"{who} ka number contacts se hata dun?", sensitive=True):
        speak("Theek hai, nahi hataya.")
        return
    updated = dict(CONTACTS)
    del updated[who]
    try:  # pehle file mein; kamyab ho tabhi memory badlo
        save_contacts(updated)
    except Exception as e:
        print(f"(Contact hata nahi saka: {e})")
        speak("Contact hata nahi saka. Purani contacts file waisi hi hai.")
        return
    del CONTACTS[who]
    speak(f"{who} ka number hata diya.", sensitive=True)
    return True  # audit: save_contacts() kamyab
