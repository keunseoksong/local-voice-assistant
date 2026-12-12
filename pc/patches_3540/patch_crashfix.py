# -*- coding: utf-8 -*-
"""3540 오버레이 안정화: 크래시 계측 + 발화 중 텍스트 입력 시 안전한 정지."""
import time
import shutil
import py_compile

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

OLD_STOP = '''    def _stop_typed(self) -> None:
        for attr in ("_tt", "_speaker"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.stop()
                    w.wait(1500)
                except Exception:
                    pass
            setattr(self, attr, None)
        self._ty_open = False
'''

NEW_STOP = '''    def _stop_typed(self) -> None:
        """발화 중 새 입력이 오면 중단.

        주의: wait() 가 타임아웃되면 **참조를 버리면 안 된다**. 스레드가 아직
        soundcard(COM) 객체를 쥐고 있는데 메인 스레드에서 파괴되면
        _ctypes access violation 으로 앱이 죽는다(실측: 발화 중 타이핑).
        끝나지 않은 스레드는 _zombie_threads 에 붙잡아 두고 나중에 회수한다.
        """
        zombies = getattr(self, "_zombie_threads", None)
        if zombies is None:
            zombies = []
            self._zombie_threads = zombies
        for attr in ("_tt", "_speaker"):
            w = getattr(self, attr, None)
            if w is None:
                continue
            try:
                w.stop()
            except Exception:
                pass
            done = False
            try:
                done = bool(w.wait(400))
            except Exception:
                done = False
            if done:
                try:
                    w.deleteLater()
                except Exception:
                    pass
                setattr(self, attr, None)
            else:
                zombies.append(w)          # 살아있는 참조 유지(파괴 금지)
        # 이미 끝난 좀비 회수
        keep = []
        for z in zombies:
            try:
                if z.isFinished():
                    z.deleteLater()
                else:
                    keep.append(z)
            except Exception:
                pass
        self._zombie_threads = keep
        self._ty_open = False
'''

OLD_SUBMIT = "    def submit_text(self):\n"
NEW_SUBMIT = '''    def submit_text(self):
        """글 입력 진입점 — 어떤 예외도 앱을 죽이지 않게 감싼다."""
        try:
            self._submit_text_impl()
        except Exception:
            import traceback
            try:
                with open(os.path.join(ROOT, "logs", "_overlay_crash.log"), "a",
                          encoding="utf-8") as _f:
                    _f.write("\\n=== %s [submit_text] ===\\n"
                             % time.strftime("%Y-%m-%d %H:%M:%S"))
                    traceback.print_exc(file=_f)
            except Exception:
                pass

    def _submit_text_impl(self):
'''

OLD_SPK_EXIT = '''        try:
            _pw = self.parent()
            if _pw is not None and hasattr(_pw, '_mic_mute'):
                _pw._mic_mute(False)       # 낭독 끝 → 마이크 복원
'''
NEW_SPK_EXIT = '''        # soundcard(COM) 객체는 **이 스레드 안에서** 해제해야 한다.
        # 메인 스레드 GC 가 건드리면 _ctypes access violation.
        try:
            del spk
            import gc as _gc
            _gc.collect()
        except Exception:
            pass
        try:
            _pw = self.parent()
            if _pw is not None and hasattr(_pw, '_mic_mute'):
                _pw._mic_mute(False)       # 낭독 끝 → 마이크 복원
'''

OLD_MAIN = '''    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
'''
NEW_MAIN = '''    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    # ── 크래시 증거 수집 ──────────────────────────────────────────
    # C 레벨 크래시(access violation)는 faulthandler, 파이썬 예외는 excepthook.
    try:
        import faulthandler as _fh
        _fault = open(os.path.join(ROOT, "logs", "_fault.log"), "a", encoding="utf-8")
        _fh.enable(file=_fault, all_threads=True)
    except Exception:
        pass
    try:
        import threading as _th
        _CRASH_LOG = os.path.join(ROOT, "logs", "_overlay_crash.log")

        def _write_crash(tag, exc_type, exc, tb):
            import traceback
            try:
                with open(_CRASH_LOG, "a", encoding="utf-8") as _f:
                    _f.write("\\n=== %s [%s] ===\\n"
                             % (time.strftime("%Y-%m-%d %H:%M:%S"), tag))
                    traceback.print_exception(exc_type, exc, tb, file=_f)
            except Exception:
                pass

        def _hook(exc_type, exc, tb):
            _write_crash("main", exc_type, exc, tb)

        sys.excepthook = _hook

        def _thook(args):
            _write_crash("thread:%s" % getattr(args.thread, "name", "?"),
                         args.exc_type, args.exc_value, args.exc_traceback)

        _th.excepthook = _thook
    except Exception:
        pass
'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if "_submit_text_impl" in t:
        print("이미 적용:", p)
        continue
    shutil.copy2(p, p + ".bak_crashfix_" + time.strftime("%Y%m%d_%H%M%S"))
    n = 0
    for old, new in ((OLD_STOP, NEW_STOP), (OLD_SUBMIT, NEW_SUBMIT),
                     (OLD_SPK_EXIT, NEW_SPK_EXIT), (OLD_MAIN, NEW_MAIN)):
        c = t.count(old)
        if c != 1:
            print(f"  ! 패턴 {c}회 (예상 1): {old.splitlines()[0][:50]}")
        t = t.replace(old, new, 1)
        n += c
    open(p, "w", encoding="utf-8", newline="").write(t)
    py_compile.compile(p, doraise=True)
    print(f"적용 OK ({n}개 치환): {p.split('/')[-3]}/{p.split('/')[-1]}")
