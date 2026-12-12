# -*- coding: utf-8 -*-
"""VoiceServer 단일 인스턴스 가드 추가 (중복 실행 → 포트 동시 점유 사고 방지)."""
import io
import shutil
import time

P = r"D:\TTS_STT_Server\source\voice_server.py"
src = io.open(P, encoding="utf-8").read()
if "_single_instance" in src:
    print("이미 적용됨")
    raise SystemExit

bak = P + ".bak_mutex_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, bak)
print("백업:", bak)

GUARD = '''_SINGLETON_HANDLE = None


def _single_instance() -> bool:
    """중복 실행 방지 — 이미 실행 중이면 False.

    RDP/원격 로그온으로 세션이 여러 개면 시작프로그램이 세션마다 실행돼
    두 인스턴스가 같은 포트(8791/8792)를 동시에 잡는 사고가 난다(실측).
    그때 요청이 두 프로세스로 갈라져 200/500 이 섞여 나온다.
    """
    global _SINGLETON_HANDLE
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return True
    k32 = ctypes.windll.kernel32
    ERROR_ALREADY_EXISTS = 183
    for _ in range(20):            # 종료 중인 이전 인스턴스 배려(최대 10초)
        for name in (r"Global\\MichelVoiceServer_8791",
                     r"Local\\MichelVoiceServer_8791"):
            try:
                h = k32.CreateMutexW(None, wintypes.BOOL(False), name)
            except Exception:
                h = None
            if not h:
                continue
            if k32.GetLastError() == ERROR_ALREADY_EXISTS:
                k32.CloseHandle(h)
                continue
            _SINGLETON_HANDLE = h      # 핸들 유지(프로세스 종료까지)
            return True
        time.sleep(0.5)
    return False


'''

anchor = "def main():"
assert anchor in src
src = src.replace(anchor, GUARD + anchor, 1)

OLD_MAIN = '''def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    _install_streams()
'''
NEW_MAIN = '''def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    _install_streams()

    # ── 단일 인스턴스 가드 ─────────────────────────────────────
    if not _single_instance():
        print("[srv] already running - exit", flush=True)
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0, "VoiceServer 가 이미 실행 중입니다.\\n(트레이 아이콘을 확인하세요)",
                "VoiceServer", 0x40)
        except Exception:
            pass
        return
'''
assert OLD_MAIN in src
src = src.replace(OLD_MAIN, NEW_MAIN, 1)

io.open(P, "w", encoding="utf-8", newline="").write(src)
import py_compile
py_compile.compile(P, doraise=True)
print("패치 OK (컴파일 통과)")
