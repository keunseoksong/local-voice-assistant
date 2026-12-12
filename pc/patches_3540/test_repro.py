# -*- coding: utf-8 -*-
"""발화 중 타이핑 재현(수정 INPUT 구조체). Enter로 전송."""
import ctypes
import time
from ctypes import wintypes

u32 = ctypes.windll.user32
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_KEYBOARD = 1


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_void_p)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def key(scan, up=False):
    i = INPUT()
    i.type = INPUT_KEYBOARD
    i.u.ki = KEYBDINPUT(0, scan, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, None)
    u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))


def type_text(s):
    for ch in s:
        key(ord(ch), False)
        key(ord(ch), True)
        time.sleep(0.02)


def enter():
    u32.keybd_event(0x0D, 0, 0, 0)
    time.sleep(0.02)
    u32.keybd_event(0x0D, 0, KEYEVENTF_KEYUP, 0)


hwnd = u32.FindWindowW(None, "음성비서")
r = wintypes.RECT()
u32.GetWindowRect(hwnd, ctypes.byref(r))
u32.SetCursorPos(r.left + 150, r.top + 591)
u32.mouse_event(0x0002, 0, 0, 0, 0)
u32.mouse_event(0x0004, 0, 0, 0, 0)
time.sleep(0.3)

# 1) 이미 들어있는 'abc테스트' 전송 → 발화 유도
enter()
print("SENT1", time.strftime("%H:%M:%S"))
time.sleep(5.0)

# 2) 발화 중에 두 번째 입력
type_text("지금 말하는 중에 입력")
time.sleep(0.2)
enter()
print("SENT2", time.strftime("%H:%M:%S"))
time.sleep(4.0)

print("ALIVE", bool(u32.IsWindow(hwnd)), "VISIBLE", bool(u32.IsWindowVisible(hwnd)))
