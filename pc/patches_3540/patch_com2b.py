# -*- coding: utf-8 -*-
"""comtypes 모든 COM 포인터 클래스의 __del__ 무력화 (GC 크래시 근본 차단)."""
import py_compile
import shutil
import time

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

OLD_START = "try:\n    from comtypes._post_coinit import unknwn as _com_unknwn"

NEW_BLOCK = '''def _com_noop_del(self):          # noqa: D401 - 의도적 no-op
    return None


def _patch_com_del():
    """comtypes 의 **모든** COM 포인터 클래스 __del__ 을 무력화한다.

    파이썬 GC 는 임의 스레드에서 돌기 때문에, comtypes 객체가 __del__ 에서
    Release() 를 부르면 STA(Qt 메인)↔MTA(워커) 아파트가 섞여
    _ctypes access violation 으로 프로세스가 즉사한다.
    (실측: _fault.log → comtypes/_post_coinit/unknwn.py __del__/Release ← GC)
    해제는 프로세스 종료 시 OS 에 맡긴다.
    """
    n = 0
    try:
        import comtypes  # noqa: F401
        import comtypes._post_coinit.unknwn as _u
        for _name in dir(_u):
            _cls = getattr(_u, _name)
            if isinstance(_cls, type) and "__del__" in getattr(_cls, "__dict__", {}):
                try:
                    _cls.__del__ = _com_noop_del
                    n += 1
                except Exception:
                    pass
    except Exception:
        pass
    return n


_PATCHED_COM = _patch_com_del()

'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if "_patch_com_del" in t:
        print("이미 적용:", p)
        continue
    shutil.copy2(p, p + ".bak_com2_" + time.strftime("%Y%m%d_%H%M%S"))

    if OLD_START in t:
        i0 = t.index(OLD_START)
        # 기존 가드 블록 끝(마지막 'except Exception:\n    pass\n')까지 교체
        i1 = t.index("except Exception:\n    pass\n", i0) + len("except Exception:\n    pass\n")
        t = t[:i0] + NEW_BLOCK + t[i1:]
    else:
        anchor = 'if getattr(sys, "frozen", False):'
        t = t.replace(anchor, NEW_BLOCK + anchor, 1)

    old_main = '''    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
'''
    new_main = old_main + '''    try:
        _n = _patch_com_del()      # 이 시점엔 comtypes 임포트 가능 → 재적용
        with open(os.path.join(ROOT, "logs", "_overlay_start.log"), "a", encoding="utf-8") as _f:
            _f.write("  com_del_patched=%d\\n" % _n)
    except Exception:
        pass
'''
    if old_main in t:
        t = t.replace(old_main, new_main, 1)

    open(p, "w", encoding="utf-8", newline="").write(t)
    py_compile.compile(p, doraise=True)
    print("적용 OK:", p.split("/")[-3], "| _patch_com_del:", t.count("_patch_com_del"))
