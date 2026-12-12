# -*- coding: utf-8 -*-
"""입력창에 글자가 들어가는지 화면으로 확인."""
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


def key(ch, up=False):
    i = INPUT()
    i.type = INPUT_KEYBOARD
    i.u.ki = KEYBDINPUT(0, ch, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, None)
    u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))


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
for ch in "abc테스트":
    key(ord(ch), False)
    key(ord(ch), True)
    time.sleep(0.03)
time.sleep(0.5)

# 캡처 (입력창 영역)
cap = '''
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QGuiApplication
app = QApplication([])
pm = QGuiApplication.primaryScreen().grabWindow(0)
pm.copy(%d, %d, 420, 120).scaledToWidth(700).save("D:/Ai_Model/MichelVoice_Portable/logs/_entry.jpg", "JPG", 90)
print("CAP_OK")
''' % (r.left - 10, r.top + 560)
import subprocess
open("D:/Ai_Model/MichelVoice_Portable/logs/_cap5.py", "w", encoding="utf-8").write(cap)
py = "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/.venv/Scripts/python.exe"
subprocess.run([py, "D:/Ai_Model/MichelVoice_Portable/logs/_cap5.py"],
               capture_output=True, creationflags=0x08000000)
print("ENTRY_TEXT_SENT")
