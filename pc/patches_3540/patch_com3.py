# -*- coding: utf-8 -*-
"""comtypes __del__ 무력화 v2 — sys.modules 스캔 + 오류 로깅 + 주기 재적용."""
import py_compile
import re
import time

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

NEW_FUNC = '''def _com_noop_del(self):          # noqa: D401 - 의도적 no-op
    return None


_COM_PATCH_STATE = {"n": 0, "err": ""}


def _patch_com_del():
    """comtypes 의 모든 COM 포인터 클래스 __del__ 을 무력화한다.

    파이썬 GC 는 임의 스레드에서 돌기 때문에, comtypes 객체가 __del__ 에서
    Release() 를 부르면 STA(Qt 메인)↔MTA(워커) 아파트가 섞여
    _ctypes access violation 으로 프로세스가 즉사한다
    (실측: _fault.log → comtypes/_post_coinit/unknwn.py __del__/Release ← GC).

    import 로 직접 찾지 않고 **이미 적재된 sys.modules** 를 훑는다
    (동결 exe 에서 서브모듈 import 가 실패해 패치가 조용히 빠지는 사고 방지).
    """
    import sys as _sys
    n = 0
    err = ""
    try:
        import comtypes  # noqa: F401
    except Exception as exc:
        err = "%s: %s" % (type(exc).__name__, exc)
    for _name, _mod in list(_sys.modules.items()):
        if _mod is None or "comtypes" not in _name:
            continue
        try:
            _items = list(vars(_mod).items())
        except Exception:
            continue
        for _attr, _cls in _items:
            if not isinstance(_cls, type):
                continue
            if "__del__" in getattr(_cls, "__dict__", {}):
                try:
                    _cls.__del__ = _com_noop_del
                    n += 1
                except Exception:
                    pass
    _COM_PATCH_STATE["n"] = n
    _COM_PATCH_STATE["err"] = err
    return n


_patch_com_del()

'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if "_COM_PATCH_STATE" in t:
        print("이미 적용:", p)
        continue
    import shutil
    shutil.copy2(p, p + ".bak_com3_" + time.strftime("%Y%m%d_%H%M%S"))

    # 기존 _patch_com_del 정의 블록(첫 def ~ '_PATCHED_COM = _patch_com_del()' 끝) 교체
    m0 = t.find("def _com_noop_del(self):")
    m1 = t.find("_PATCHED_COM = _patch_com_del()")
    if m0 >= 0 and m1 > m0:
        end = m1 + len("_PATCHED_COM = _patch_com_del()")
        t = t[:m0] + NEW_FUNC.rstrip() + t[end:]
    else:
        anchor = 'if getattr(sys, "frozen", False):'
        t = t.replace(anchor, NEW_FUNC + anchor, 1)

    # main() 로그 줄 갱신
    t = re.sub(r'            _f\.write\("  com_del_patched=%d\\n" % _n\)',
               '            _f.write("  com_del_patched=%d err=%s\\n"\n'
               '                     % (_n, _COM_PATCH_STATE.get("err") or "-"))',
               t)
    # main() 재적용 호출 유지 + QTimer 주기 재적용 추가
    if "QTimer.singleShot(0, _patch_com_del)" not in t:
        t = t.replace('''    try:
        _n = _patch_com_del()''',
                      '''    try:
        QTimer.singleShot(0, _patch_com_del)
        QTimer.singleShot(3000, _patch_com_del)   # 늦게 로드되는 comtypes 대비

        _n = _patch_com_del()''', 1)

    open(p, "w", encoding="utf-8", newline="").write(t)
    py_compile.compile(p, doraise=True)
    print("적용 OK:", p.split("/")[-3], "| 상태변수:", t.count("_COM_PATCH_STATE"))
