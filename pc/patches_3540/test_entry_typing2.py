# -*- coding: utf-8 -*-
"""x64 올바른 INPUT 구조체로 입력창 타이핑 테스트."""
import ctypes
import subprocess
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


print("sizeof(INPUT) =", ctypes.sizeof(INPUT), "(x64 정상 40)")


def key(scan, up=False):
    i = INPUT()
    i.type = INPUT_KEYBOARD
    i.u.ki = KEYBDINPUT(0, scan, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, None)
    return u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))


hwnd = u32.FindWindowW(None, "음성비서")
r = wintypes.RECT()
u32.GetWindowRect(hwnd, ctypes.byref(r))
u32.keybd_event(0x12, 0, 0, 0)
u32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
u32.SetForegroundWindow(hwnd)
time.sleep(0.4)
u32.SetCursorPos(r.left + 150, r.top + 591)
u32.mouse_event(0x0002, 0, 0, 0, 0)
u32.mouse_event(0x0004, 0, 0, 0, 0)
time.sleep(0.4)

ok = 0
for ch in "abc테스트":
    ok += key(ord(ch), False)
    ok += key(ord(ch), True)
    time.sleep(0.03)
print("SENDINPUT_OK", ok, "/ 12")

# 확인용 캡처
cap = ('from PySide6.QtWidgets import QApplication\n'
       'from PySide6.QtGui import QGuiApplication\n'
       'app = QApplication([])\n'
       'pm = QGuiApplication.primaryScreen().grabWindow(0)\n'
       'pm.copy(%d, %d, 420, 120).scaledToWidth(700).save('
       '"D:/Ai_Model/MichelVoice_Portable/logs/_entry2.jpg", "JPG", 90)\n'
       'print("CAP_OK")\n') % (r.left - 10, r.top + 560)
open("D:/Ai_Model/MichelVoice_Portable/logs/_cap6.py", "w", encoding="utf-8").write(cap)
py = "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/.venv/Scripts/python.exe"
subprocess.run([py, "D:/Ai_Model/MichelVoice_Portable/logs/_cap6.py"],
               capture_output=True, creationflags=0x08000000)
print("CAPTURED")
