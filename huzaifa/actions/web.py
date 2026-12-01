"""Web ke kaam (Batch A, 2026-11-30: jarvis.py se yahan): website kholna (haan/nahi ke baad) aur Google search
browser mein.

- open_website: URL mein niji baat ho sakti hai, is liye sawal offline awaaz mein (sensitive=True). Haan na ho (nahi,
  timeout, ghair wazeh, error) to website nahi khulti. Khulne ke baad tay shuda paigham OPEN_WEBSITE_REPLY (jarvis.py
  ka FIXED_REPLIES bhi yahi naam istemal karta hai; ek hi jagah).
- google_search: pehle jaisa, bina haan/nahi (run() pehle FIXED_REPLIES ka "Google par search khol raha hoon" bolta
  hai). Query wahi jo plan mein thi, sirf URL-encode.
Import par koi kaam nahi. Dependency sirf neeche ki taraf: confirm, tts. Ye module jarvis.py ko import nahi karta.
"""

import urllib.parse
import webbrowser

from huzaifa import cancel as _cancel  # Batch C Completion Pass: audit ka nateeja (sirf standard library module)
from huzaifa.confirm import confirm
from huzaifa.tts import speak

OPEN_WEBSITE_REPLY = "Theek hai, website khol raha hoon."


@_cancel.reports("open_website")  # browser ne qubool kiya = success; "nahi" = cancelled; baaqi failed
def open_website(url):
    """Website kholne se pehle haan/nahi. URL mein niji baat ho sakti hai, is liye sawal offline awaaz mein
    (sensitive=True). Haan na ho (nahi, timeout, ghair wazeh, error) to website nahi khulti."""
    url = url.strip() if isinstance(url, str) else ""
    if not url:
        speak("Kaunsi website kholni hai, ye samajh nahi aaya.")
        return
    full = url if url.startswith("http") else "https://" + url  # pehle jaisa
    if not confirm(f"Ye website kholun: {full}?", sensitive=True):
        speak("Theek hai, website nahi kholi.")
        return
    opened = webbrowser.open(full)
    speak(OPEN_WEBSITE_REPLY)
    return opened or None  # audit: webbrowser.open ka apna True/False


def google_search(query):
    """Google search browser mein (pehle jarvis.py mein inline: bilkul wohi URL)."""
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(query))
