# -*- coding: utf-8 -*-
"""발화 중 텍스트 입력 재현 테스트 (클릭 → 유니코드 타이핑 → Enter)."""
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


class _INPUTunion(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTunion)]


def _send(ch, up=False):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, None)
    u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def type_text(text):
    for ch in text:
        _send(ch, False)
        _send(ch, True)
        time.sleep(0.02)


def press_enter():
    u32.keybd_event(0x0D, 0, 0, 0)
    u32.keybd_event(0x0D, 0, KEYEVENTF_KEYUP, 0)


hwnd = u32.FindWindowW(None, "음성비서")
if not hwnd:
    raise SystemExit("창 없음")
r = wintypes.RECT()
u32.GetWindowRect(hwnd, ctypes.byref(r))
print("WINDOW", r.left, r.top, r.right - r.left, r.bottom - r.top)

ex, ey = r.left + 190, r.top + 591      # 입력창(로컬 16,576~606) 중앙
u32.SetForegroundWindow(hwnd)
time.sleep(0.4)


def click_entry():
    u32.SetCursorPos(ex, ey)
    time.sleep(0.15)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    u32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.3)


# 1) 첫 메시지 → 발화 시작
click_entry()
type_text("안녕 짧게 인사해줘")
press_enter()
print("SENT#1", time.strftime("%H:%M:%S"))
time.sleep(4.0)                          # LLM 응답 + 첫 TTS 시작 대기

# 2) 발화 중에 두 번째 입력 (원래 크래시 경로)
click_entry()
type_text("지금 말하는 중이지")
press_enter()
print("SENT#2 (발화 중)", time.strftime("%H:%M:%S"))
time.sleep(3.0)

alive = u32.IsWindow(hwnd) != 0
print("WINDOW_ALIVE", bool(alive))
if alive:
    print("VISIBLE", bool(u32.IsWindowVisible(hwnd)))
