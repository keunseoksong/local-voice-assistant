# -*- coding: utf-8 -*-
"""michel_voice.py 뮤텍스 구현 교체 — windll 대신 WinDLL(use_last_error=True).

실측: ctypes.windll.kernel32 + GetLastError() 는 ERROR_ALREADY_EXISTS(183)를
읽지 못해 두 번째 인스턴스가 그대로 통과했다. WinDLL(..., use_last_error=True) +
ctypes.get_last_error() 는 같은 조건에서 183을 정확히 반환한다(프로세스 간 검증).
"""
import shutil
import time
import py_compile

PATH = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/michel_voice.py"
src = open(PATH, "r", encoding="utf-8").read()

OLD = '''    try:
        import ctypes
        import time as _t
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
    except Exception:
        return True
    for _ in range(60):                       # 이전 인스턴스 종료 대기(최대 30초)
        try:
            h = k32.CreateMutexW(None, wintypes.BOOL(False), r"Global\\MichelVoice_3540")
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
    return False'''

NEW = '''    try:
        import ctypes
        import time as _t
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [wintypes.LPCVOID, wintypes.BOOL, wintypes.LPCWSTR]
    except Exception:
        return True
    for _ in range(60):                       # 이전 인스턴스 종료 대기(최대 30초)
        try:
            h = k32.CreateMutexW(None, wintypes.BOOL(False), r"Global\\MichelVoice_3540")
        except Exception:
            return True
        if not h:                             # 권한 등으로 판단 불가 -> 통과
            return True
        if ctypes.get_last_error() == 183:    # ERROR_ALREADY_EXISTS
            k32.CloseHandle(h)
            _t.sleep(0.5)
            continue
        _SINGLETON_HANDLE = h                 # 핸들 유지(프로세스 종료까지)
        return True
    return False'''

assert src.count(OLD) == 1, "앵커 %d" % src.count(OLD)
bak = PATH + ".bak_windll_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(PATH, bak)
new = src.replace(OLD, NEW, 1)
open(PATH, "w", encoding="utf-8", newline="").write(new)
py_compile.compile(PATH, doraise=True)
print("bak=", bak, "compile OK")
print([l for l in new.splitlines() if "WinDLL" in l or "get_last_error" in l])
