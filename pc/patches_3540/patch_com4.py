# -*- coding: utf-8 -*-
"""comtypes 패치 v3: import 시도 제거 + 주기 재적용(5초)."""
import py_compile

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

OLD_IMPORT = '''    import sys as _sys
    n = 0
    err = ""
    try:
        import comtypes  # noqa: F401
    except Exception as exc:
        err = "%s: %s" % (type(exc).__name__, exc)
'''
NEW_IMPORT = '''    import sys as _sys
    n = 0
    err = ""
    # 주의: 여기서 'import comtypes' 를 하면 Qt(STA) 스레드에서
    # CoInitialize 모드 충돌로 OSError 가 나 패치가 통째로 빠진다(실측).
    # 그래서 import 없이 **이미 적재된 모듈만** 훑는다.
'''

OLD_TIMERS = '''        QTimer.singleShot(0, _patch_com_del)
        QTimer.singleShot(3000, _patch_com_del)   # 늦게 로드되는 comtypes 대비
'''
NEW_TIMERS = '''        # comtypes/pycaw 는 워커 스레드에서 늦게 로드된다 → 주기적으로 재적용
        _com_timer = QTimer()
        _com_timer.timeout.connect(_patch_com_del)
        _com_timer.start(5000)
        globals()["_COM_TIMER"] = _com_timer
'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    changed = False
    if OLD_IMPORT in t:
        t = t.replace(OLD_IMPORT, NEW_IMPORT, 1)
        changed = True
    if OLD_TIMERS in t:
        t = t.replace(OLD_TIMERS, NEW_TIMERS, 1)
        changed = True
    if changed:
        open(p, "w", encoding="utf-8", newline="").write(t)
    try:
        py_compile.compile(p, doraise=True)
        print(("패치+컴파일 OK: " if changed else "변경없음/컴파일 OK: ") + p.split("/")[-3])
    except Exception as e:
        print("컴파일 오류:", p.split("/")[-3], str(e)[:150])
