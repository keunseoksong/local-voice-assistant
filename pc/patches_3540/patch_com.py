import json
import pathlib
import re
import shutil
import time

STAMP = time.strftime("%H%M%S")
OUT = {}

# 1) STA -> MTA (다른 스레드와 COM 인터페이스 공유 가능)
# 2) CoUninitialize() 제거 (다른 스레드 포인터 무효화 -> _ctypes 접근위반)
OLD_UNINIT = """            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass
"""

NEW_UNINIT = """            # CoUninitialize() 는 부르지 않는다.
            # 다른 스레드(레벨미터)가 물고 있는 COM 포인터가 무효화되어
            # _ctypes.pyd 접근 위반(0xc0000005)으로 앱이 죽는다.
"""

for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    p = pathlib.Path(tree) / "overlay" / "source" / "voice_overlay.py"
    if not p.exists():
        OUT[tree] = "missing"
        continue
    t = p.read_text(encoding="utf-8", errors="replace")
    before = t

    # STA -> MTA
    t = t.replace("comtypes.CoInitialize()",
                  "comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)")
    t = t.replace("co.CoInitialize()",
                  "co.CoInitializeEx(co.COINIT_MULTITHREADED)")
    # 해제 호출 제거
    t = t.replace(OLD_UNINIT, NEW_UNINIT)

    key = pathlib.Path(tree).name
    if t == before:
        OUT[key] = "no_change(already?)"
        continue
    shutil.copy2(p, p.with_suffix(p.suffix + ".bak_com_" + STAMP))
    p.write_text(t, encoding="utf-8")
    try:
        compile(t, str(p), "exec")
        n_mta = t.count("CoInitializeEx")
        n_uninit = t.count("CoUninitialize()")
        OUT[key] = f"patched MTA={n_mta} uninit_left={n_uninit}"
    except SyntaxError as exc:
        OUT[key] = f"SYNTAX {exc.lineno}"

print(json.dumps(OUT, ensure_ascii=False, indent=1))
