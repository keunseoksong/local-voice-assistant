# -*- coding: utf-8 -*-
"""michel_voice.py — 지워진 단일 인스턴스 가드 함수 재삽입(main() 앞)."""
import shutil
import time
import py_compile
import os

PATH = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/michel_voice.py"

GUARD = '''_SINGLETON_HANDLE = None


def _single_instance() -> bool:
    """오버레이 중복 실행 방지 — Global 뮤텍스(프로세스 종료까지 핸들 유지).

    Local 폴백은 두지 않는다(Global 이 이미 있어도 Local 은 새로 만들어져 둘 다 통과).
    중복이면 로그 한 줄만 남기고 조용히 종료한다(MessageBox 금지).
    """
    global _SINGLETON_HANDLE
    try:
        import ctypes
        import time as _t
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
    except Exception:
        return True
    for _ in range(60):                       # 이전 인스턴스 종료 대기(최대 30초)
        try:
            h = k32.CreateMutexW(None, wintypes.BOOL(False), r"Global\\\\MichelVoice_3540")
        except Exception:
            return True
        if not h:                             # 권한 등으로 판단 불가 -> 통과
            return True
        if k32.GetLastError() == 183:         # ERROR_ALREADY_EXISTS
            k32.CloseHandle(h)
            _t.sleep(0.5)
            continue
        _SINGLETON_HANDLE = h
        return True
    return False


'''

A = "def main() -> int:\n    args = sys.argv[1:]\n"
src = open(PATH, "r", encoding="utf-8").read()
assert src.count("_SINGLETON_HANDLE") == 0, "이미 있음"
assert src.count("_single_instance") == 1, "호출만 있어야 함: %d" % src.count("_single_instance")
assert src.count(A) == 1, "main 앵커 %d" % src.count(A)

bak = PATH + ".bak_guardfix_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(PATH, bak)
new = src.replace(A, GUARD + A, 1)
open(PATH, "w", encoding="utf-8", newline="").write(new)
py_compile.compile(PATH, doraise=True)
print("bak=", bak)
print("_single_instance:", new.count("_single_instance"), "_SINGLETON_HANDLE:", new.count("_SINGLETON_HANDLE"),
      "CreateMutexW:", new.count("CreateMutexW"), "compile OK")
