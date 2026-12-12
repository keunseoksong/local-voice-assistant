# -*- coding: utf-8 -*-
"""깨진 줄 복구: com_del_patched 로그 라인을 정상 문자열로 되돌린다."""
import py_compile

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

BROKEN = '''            _f.write("  com_del_patched=%d err=%s
"
                     % (_n, _COM_PATCH_STATE.get("err") or "-"))'''

FIXED = '''            _f.write("  com_del_patched=%d err=%s\\n"
                     % (_n, _COM_PATCH_STATE.get("err") or "-"))'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if BROKEN in t:
        t = t.replace(BROKEN, FIXED, 1)
        open(p, "w", encoding="utf-8", newline="").write(t)
        py_compile.compile(p, doraise=True)
        print("복구 OK:", p.split("/")[-3])
    else:
        try:
            py_compile.compile(p, doraise=True)
            print("이상없음:", p.split("/")[-3])
        except Exception as e:
            print("여전히 오류:", p.split("/")[-3], str(e)[:120])
