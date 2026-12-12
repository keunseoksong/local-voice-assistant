# -*- coding: utf-8 -*-
"""MichelVoice — 단일 실행 진입점 (exe 하나 + 엔진은 별도 .venv 폴더).

모드
  (기본)                 : 오버레이 UI (설정·회의록·낭독·번역·음악)
  --engine-launcher      : core\\run_voice.py 를 실행해 실제 엔진(.venv, py3.12)을 띄운다
  local <s2s 인자...>    : HF speech-to-speech 엔진 본체(자식 프로세스)

설계
  * 이 exe는 **얇은 런처**다. 무거운 PySide6 UI 코드와 앱 소스는 exe 옆 폴더
    (core\\, overlay\\source\\, src\\)에서 읽고, 엔진은 .venv\\Scripts\\speech-to-speech.exe
    로 따로 뜬다 → 2080ti VoiceServer.exe 와 같은 onedir 패턴.
  * windowed 빌드에서는 sys.stdout/stderr 가 None 이라 print() 가 죽는다 → 파일로 대체.
"""
import io
import os
import sys
import runpy


def _root() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = _root()


def _fix_streams() -> None:
    """PyInstaller --windowed 는 stdout/stderr 를 None 으로 만든다."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    target = None
    try:
        logdir = os.path.join(ROOT, "logs")
        os.makedirs(logdir, exist_ok=True)
        target = os.path.join(logdir, "michelvoice-stdout.log")
        fh = open(target, "a", encoding="utf-8", errors="replace")
    except Exception:
        fh = io.StringIO()
    if sys.stdout is None:
        sys.stdout = fh
    if sys.stderr is None:
        sys.stderr = fh


_fix_streams()

for _sub in ("", "src", "core", os.path.join("overlay", "source")):
    _p = os.path.join(ROOT, _sub) if _sub else ROOT
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)


def _trace_imports() -> None:
    """PyInstaller 가 의존성을 추적하도록 무거운 모듈을 정적으로 import 한다."""
    try:
        import PySide6.QtWidgets  # noqa: F401
        import PySide6.QtGui  # noqa: F401
        import PySide6.QtCore  # noqa: F401
    except Exception:
        pass
    for mod in ("numpy", "soundcard", "sounddevice", "soundfile",
                "comtypes", "pycaw.pycaw"):
        try:
            __import__(mod)
        except Exception:
            pass


def _start_music_client() -> None:
    """오버레이와 함께 음악 재생기를 띄운다.

    예전 Start-VoiceAssistant.bat 이 하던 일 그대로 — music_client 가 없으면
    브리지가 곡을 내려줘도 재생할 프로세스가 없어 '음악이 안 나온다'.
    중복 실행은 music_client 자체 락(47771)이 처리한다.
    """
    if not getattr(sys, "frozen", False):
        return                                   # 소스 실행 시엔 bat 이 띄운다
    mc = os.path.join(ROOT, "music_client.py")
    if os.path.isfile(mc):
        try:
            import subprocess
            DETACHED = 0x00000008
            subprocess.Popen([sys.executable, "--music-client"], cwd=ROOT,
                             creationflags=DETACHED, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True)
            return
        except OSError:
            pass
    pyw = os.path.join(ROOT, "overlay", ".venv", "Scripts", "pythonw.exe")
    if not (os.path.isfile(mc) and os.path.isfile(pyw)):
        return
    try:
        import subprocess
        DETACHED = 0x00000008
        subprocess.Popen([pyw, mc], cwd=ROOT, creationflags=DETACHED,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True)
    except OSError:
        pass


def main() -> int:
    args = sys.argv[1:]

    # 0) 낭독기(자식) — 오버레이와 분리된 프로세스여야 한다(COM 충돌 회피)
    if args and args[0] == "--reader":
        runpy.run_path(os.path.join(ROOT, "overlay", "source", "reader_app.py"),
                       run_name="__main__")
        return 0

    # 1) 음악 재생기(자식) — 포터블에서는 같은 exe 로 재생기를 띄운다
    if args and args[0] == "--music-client":
        os.environ["MICHEL_OVERLAY_FROZEN"] = "1"    # 오버레이 생존확인을 exe 기준으로
        runpy.run_path(os.path.join(ROOT, "music_client.py"), run_name="__main__")
        return 0

    # 1) 엔진 런처: core\run_voice.py 가 만든 argv 로 .venv 엔진을 띄운다
    if args and args[0] == "--engine-launcher":
        import run_voice  # core\run_voice.py
        return int(run_voice.main() or 0)

    # 2) 엔진 본체 (자식) — 통합 빌드에서만 쓰인다
    if args and args[0] in ("local", "realtime", "serve"):
        _trace_imports()
        sys.argv = ["speech-to-speech"] + args
        from speech_to_speech.cli import main as s2s_main
        return int(s2s_main() or 0)

    # 3) 기본: 오버레이 UI
    _start_music_client()
    ov = os.path.join(ROOT, "overlay", "source", "voice_overlay.py")
    if not os.path.isfile(ov):
        sys.stderr.write("voice_overlay.py 없음: %s\n" % ov)
        sys.stderr.flush()
        return 2
    runpy.run_path(ov, run_name="__main__")
    return 0


if __name__ == "__main__":
    # frozen exe 에서 multiprocessing(spawn) 자식이 자기 자신을 다시 띄울 수 있게 해야 한다.
    # 없으면 엔진의 오디오 자식 프로세스가 즉시 죽는다("Audio process stopped unexpectedly").
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
