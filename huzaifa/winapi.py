"""Windows API ke chhote helpers: samne wali window, window ki jagah, aur clipboard ka poora snapshot/restore.

Import par: sirf apni alag user32/kernel32 copies (ctypes.WinDLL) banti hain aur un ki restype/argtypes set
hoti hain, bilkul usi tarteeb mein jaise pehle jarvis.py mein thin. Ye ctypes.windll (pyautogui wali) se ALAG
copies hain, taake pyautogui ki ctypes settings na badlein. Koi file, network ya clipboard import par nahi
chhua jata. jarvis.py ise usi jagah import karta hai jahan pehle ye definitions shuru hoti thin.
"""

import ctypes
import os
import time

# --- Enter dabane se pehle pakki jaanch: sahi window, sahi message ---
_user32 = ctypes.WinDLL("user32")      # alag copy, taake pyautogui ki ctypes settings na badlein
_kernel32 = ctypes.WinDLL("kernel32")
_user32.GetForegroundWindow.restype = ctypes.c_void_p
_kernel32.OpenProcess.restype = ctypes.c_void_p


def foreground_window():
    """Samne wali window: (handle, title, program ka naam jaise 'whatsapp.exe')."""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None, "", ""
    hwnd_arg = ctypes.c_void_p(hwnd)
    length = _user32.GetWindowTextLengthW(hwnd_arg)
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd_arg, buf, length + 1)
    pid = ctypes.c_ulong()
    _user32.GetWindowThreadProcessId(hwnd_arg, ctypes.byref(pid))
    exe = ""
    handle = _kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        size = ctypes.c_ulong(1024)
        path = ctypes.create_unicode_buffer(1024)
        if _kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, path, ctypes.byref(size)):
            exe = os.path.basename(path.value).lower()
        _kernel32.CloseHandle(ctypes.c_void_p(handle))
    return hwnd, buf.value, exe


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def window_rect(hwnd):
    """Window ki jagah screen par (left, top, right, bottom), ya None."""
    r = _RECT()
    if hwnd and _user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
        return r.left, r.top, r.right, r.bottom
    return None


# --- Clipboard ka POORA purana data bachana (text, tasveer, files ki list, HTML...) ---
_user32.OpenClipboard.argtypes = [ctypes.c_void_p]
_user32.EnumClipboardFormats.argtypes = [ctypes.c_uint]
_user32.EnumClipboardFormats.restype = ctypes.c_uint
_user32.GetClipboardData.argtypes = [ctypes.c_uint]
_user32.GetClipboardData.restype = ctypes.c_void_p
_user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
_user32.SetClipboardData.restype = ctypes.c_void_p
_kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
_kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
_kernel32.GlobalSize.restype = ctypes.c_size_t
_kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = ctypes.c_void_p
_kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
_kernel32.GlobalFree.restype = ctypes.c_void_p
# GDI/handle wale formats memory ki tarah copy nahi ho sakte. Tasveer DIB format se wapas aati hai,
# aur Windows BITMAP khud usi se bana leta hai.
_CLIP_SKIP = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}


def _open_clipboard() -> bool:
    for _ in range(10):  # koi aur program thori der ke liye pakde ho sakta hai
        if _user32.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def _clipboard_snapshot():
    """Clipboard ke saare (memory wale) formats ki copy. Na ho sake to None (phir clipboard chhedna nahi)."""
    if not _open_clipboard():
        return None
    try:
        saved, fmt = [], 0
        while True:
            fmt = _user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            if fmt in _CLIP_SKIP or 0x200 <= fmt <= 0x3FF:  # private/GDI handles
                continue
            handle = _user32.GetClipboardData(fmt)
            if not handle:
                continue
            size = _kernel32.GlobalSize(handle)
            ptr = _kernel32.GlobalLock(handle)
            if not ptr:
                continue
            try:
                saved.append((fmt, ctypes.string_at(ptr, size)))
            finally:
                _kernel32.GlobalUnlock(handle)
        return saved
    except Exception as e:
        print(f"(Clipboard ki copy nahi ban saki: {e})")
        return None
    finally:
        _user32.CloseClipboard()


def _clipboard_restore(saved) -> bool:
    """_clipboard_snapshot wala data wapas rakho. Sab wapas aa gaya to True."""
    if not _open_clipboard():
        return False
    try:
        _user32.EmptyClipboard()
        ok = True
        for fmt, raw in saved:
            mem = _kernel32.GlobalAlloc(0x0002, max(len(raw), 1))  # GMEM_MOVEABLE
            ptr = _kernel32.GlobalLock(mem) if mem else None
            if not ptr:
                if mem:
                    _kernel32.GlobalFree(mem)
                ok = False
                continue
            ctypes.memmove(ptr, raw, len(raw))
            _kernel32.GlobalUnlock(mem)
            if not _user32.SetClipboardData(fmt, mem):  # kamyab ho to memory ab Windows ki
                _kernel32.GlobalFree(mem)
                ok = False
        return ok
    except Exception as e:
        print(f"(Clipboard wapas rakhne mein masla: {e})")
        return False
    finally:
        _user32.CloseClipboard()


# type_text: Huzaifa ki apni console window pehchanne ke liye (pehle jarvis.py mein sab se baad set hota tha)
_kernel32.GetConsoleWindow.restype = ctypes.c_void_p


def is_same_window(hwnd) -> bool:
    """Samne abhi bhi wohi window (wohi handle) hai? Kisi bhi app ke liye (WhatsApp wala alag hai)."""
    now_hwnd, _, _ = foreground_window()
    return bool(hwnd) and now_hwnd == hwnd
