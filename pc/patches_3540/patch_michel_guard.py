# -*- coding: utf-8 -*-
"""3540 michel_voice.py — 단일 인스턴스(뮤텍스) 가드 삽입.

2080 VoiceServer.exe 에서 검증된 패턴(Global 뮤텍스 / Local 폴백 없음 / 조용히 종료 /
30초 재시도)을 그대로 옮긴다.

이 exe 는 thin launcher 라서 **자기 자신을 여러 모드로 재실행**한다:
  --reader / --music-client / --engine-launcher / local|realtime|serve / --multiprocessing-fork
따라서 가드는 **기본 오버레이 모드에서만** 건다(자식 모드는 이 함수를 부르지 않는다).
"""
import os
import py_compile
import shutil
import time

PATH = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/michel_voice.py"

GUARD = '''_SINGLETON_HANDLE = None


def _single_instance() -> bool:
    """오버레이 중복 실행 방지 — Global 뮤텍스(프로세스 종료까지 핸들 유지).

    Local\\\\ 폴백은 두지 않는다(Global 이 이미 있어도 Local 은 새로 만들어져 둘 다 통과).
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

A1 = "def main() -> int:\n    args = sys.argv[1:]\n"
A2 = "    # 3) 기본: 오버레이 UI\n    _start_music_client()\n"
R2 = ("    # 3) 기본: 오버레이 UI\n"
      "    if not _single_instance():        # 중복 실행 가드(자식 모드는 여기 오지 않는다)\n"
      "        sys.stderr.write(\"already running - exit\\n\")\n"
      "        try:\n"
      "            sys.stderr.flush()\n"
      "        except Exception:\n"
      "            pass\n"
      "        return 0\n"
      "    _start_music_client()\n")

src = open(PATH, "r", encoding="utf-8").read()
assert src.count("_single_instance") == 0, "이미 가드가 있음"
assert src.count(A1) == 1, "앵커1 불일치 %d" % src.count(A1)
assert src.count(A2) == 1, "앵커2 불일치 %d" % src.count(A2)

bak = PATH + ".bak_dedupe_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(PATH, bak)

new = src.replace(A1, GUARD + A1).replace(A2, R2)
open(PATH, "w", encoding="utf-8", newline="").write(new)

try:
    py_compile.compile(PATH, doraise=True)
    ok = "compile OK"
except Exception as exc:
    shutil.copy2(bak, PATH)
    ok = "compile FAIL, rolled back: %r" % (exc,)

print("bak=", bak)
print("bytes:", len(src), "->", len(new))
print(ok)
print("guard_at:", new.count("_single_instance"), "call_at:", new.find("if not _single_instance"))
