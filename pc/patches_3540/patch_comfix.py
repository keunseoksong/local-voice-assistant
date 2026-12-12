# -*- coding: utf-8 -*-
"""COM 크래시 근본 수정: GC 시 comtypes Release 금지 + gc.collect 제거."""
import time
import shutil
import py_compile

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

ANCHOR = "if getattr(sys, \"frozen\", False):"

COM_GUARD = '''# ── COM 안전장치 (크래시 근본 대책) ────────────────────────────────
# comtypes 객체는 __del__ 에서 COM Release 를 호출한다. 파이썬 GC 는 **임의의 스레드**에서
# 돌기 때문에 STA(Qt 메인)와 MTA(워커)가 섞이면 엉뚱한 아파트먼트에서 해제되어
# _ctypes access violation 으로 프로세스가 즉사한다(실측 스택: _fault.log →
# comtypes/unknwn.py Release ← GC ← TextSpeaker.run).
# 해제를 포기하고 프로세스 종료 시 OS 에 맡긴다(누수는 COM 포인터 수준으로 미미).
try:
    from comtypes._post_coinit import unknwn as _com_unknwn

    def _com_noop_del(self):      # noqa: D401 - 의도적 no-op
        return None

    for _cls in (_com_unknwn.IUnknown, getattr(_com_unknwn, "_compointer_base", None)):
        if _cls is not None:
            try:
                _cls.__del__ = _com_noop_del
            except Exception:
                pass
except Exception:
    pass

'''

OLD_RELEASE = '''        # soundcard(COM) 객체는 **이 스레드 안에서** 해제해야 한다.
        # 메인 스레드 GC 가 건드리면 _ctypes access violation.
        try:
            del spk
            import gc as _gc
            _gc.collect()
        except Exception:
            pass
'''
NEW_RELEASE = '''        # 주의: 여기서 gc.collect() 를 부르면 안 된다.
        # comtypes COM 객체가 임의 스레드에서 Release 되며 _ctypes AV 로 죽는다(실측).
'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if "_com_noop_del" in t:
        print("이미 적용:", p)
        continue
    shutil.copy2(p, p + ".bak_comfix_" + time.strftime("%Y%m%d_%H%M%S"))
    n = 0
    if t.count(ANCHOR) == 1:
        t = t.replace(ANCHOR, COM_GUARD + ANCHOR, 1)
        n += 1
    else:
        print(f"  ! ANCHOR {t.count(ANCHOR)}회")
    c = t.count(OLD_RELEASE)
    if c == 1:
        t = t.replace(OLD_RELEASE, NEW_RELEASE, 1)
        n += 1
    else:
        print(f"  ! RELEASE 패턴 {c}회")
    open(p, "w", encoding="utf-8", newline="").write(t)
    py_compile.compile(p, doraise=True)
    print(f"적용 OK ({n}곳): {p.split('/')[-3]}/{p.split('/')[-1]}")
