# -*- coding: utf-8 -*-
"""발화 중 타이핑 재현 — 포그라운드 강제 후 입력."""
import ctypes
import time
from ctypes import wintypes

u32 = ctypes.windll.user32
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_KEYBOARD = 1


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_void_p)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def send_char(ch, up=False):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, None)
    u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def type_text(text):
    for ch in text:
        send_char(ch, False)
        send_char(ch, True)
        time.sleep(0.02)


def press(vk):
    u32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.03)
    u32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


hwnd = u32.FindWindowW(None, "음성비서")
if not hwnd:
    raise SystemExit("창 없음")
r = wintypes.RECT()
u32.GetWindowRect(hwnd, ctypes.byref(r))
print("WIN", r.left, r.top)

# ALT 트릭: 포그라운드 전환 잠금 해제
press(0x12)                     # ALT
u32.SetForegroundWindow(hwnd)
u32.BringWindowToTop(hwnd)
time.sleep(0.5)

ex, ey = r.left + 150, r.top + 591
u32.SetCursorPos(ex, ey)
u32.mouse_event(0x0002, 0, 0, 0, 0)
u32.mouse_event(0x0004, 0, 0, 0, 0)
time.sleep(0.4)

fg = u32.GetForegroundWindow()
print("FOREGROUND_MATCH", fg == hwnd)

type_text("테스트 발화중 입력")
press(0x0D)                     # Enter
print("SENT1", time.strftime("%H:%M:%S"))
time.sleep(5.0)
type_text("두번째 발화 중 입력")
press(0x0D)
print("SENT2", time.strftime("%H:%M:%S"))
time.sleep(2.0)
print("ALIVE", bool(u32.IsWindow(hwnd)))
