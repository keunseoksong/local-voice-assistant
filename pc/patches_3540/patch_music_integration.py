# -*- coding: utf-8 -*-
"""music_client.py 를 MichelVoice.exe 안(모듈)으로 통합.

1) music_client.py : ROOT 를 환경변수(MICHEL_ROOT)로 덮을 수 있게 한다
   (모듈로 import 되면 __file__ 이 _internal 을 가리켜 logs/ 위치가 틀어진다)
2) michel_voice.py : --music-client 모드가 모듈 import 로 돈다(외부 .py 불필요)
   _start_music_client() 는 같은 exe 재실행만 한다
3) build_light5.bat: --hidden-import music_client 추가
4) _assemble_portable.py: 루트로 music_client.py 복사하던 줄 제거
"""
import os
import py_compile
import shutil
import time

BASE = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech"
MC = os.path.join(BASE, "music_client.py")
MV = os.path.join(BASE, "michel_voice.py")
BAT = os.path.join(BASE, "build_light5.bat")
ASM = os.path.join(BASE, "_assemble_portable.py")

stamp = time.strftime("%Y%m%d_%H%M%S")


def read(p):
    raw = open(p, "rb").read()
    crlf = b"\r\n" in raw
    t = raw.decode("utf-8", "replace")
    if crlf:
        t = t.replace("\r\n", "\n")
    return t, crlf


def write(p, text, crlf):
    out = text.replace("\n", "\r\n") if crlf else text
    open(p, "wb").write(out.encode("utf-8"))


# ---------- 1) music_client.py : ROOT override ----------
t, crlf = read(MC)
A_ROOT = "ROOT = os.path.dirname(os.path.abspath(__file__))"
R_ROOT = ('ROOT = (os.environ.get("MICHEL_ROOT")\n'
          '        or os.path.dirname(os.path.abspath(__file__)))')
assert t.count(A_ROOT) == 1, "music_client ROOT 앵커 %d" % t.count(A_ROOT)
shutil.copy2(MC, MC + ".bak_musicmod_" + stamp)
write(MC, t.replace(A_ROOT, R_ROOT), crlf)
py_compile.compile(MC, doraise=True)
print("music_client.py OK")

# ---------- 2) michel_voice.py ----------
t, crlf = read(MV)

# 2a) _start_music_client 함수 전체 교체
i0 = t.index("def _start_music_client() -> None:")
i1 = t.index("\ndef main() -> int:")
NEW_FN = '''def _start_music_client() -> None:
    """오버레이와 함께 음악 재생기를 띄운다 — 같은 exe 를 --music-client 로 재실행.

    재생기 코드는 exe 안에 모듈로 들어 있어 외부 music_client.py 가 필요 없다.
    중복 실행은 music_client 자체 락(47771)이 처리한다.
    """
    if not getattr(sys, "frozen", False):
        return                                   # 소스 실행 시엔 bat 이 띄운다
    try:
        import subprocess
        DETACHED = 0x00000008
        subprocess.Popen([sys.executable, "--music-client"], cwd=ROOT,
                         creationflags=DETACHED, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    except OSError:
        pass

'''
t = t[:i0] + NEW_FN + t[i1:]

# 2b) --music-client 분기 교체
A_BR = ('    if args and args[0] == "--music-client":\n'
        '        os.environ["MICHEL_OVERLAY_FROZEN"] = "1"    '
        '# 오버레이 생존확인을 exe 기준으로\n'
        '        runpy.run_path(os.path.join(ROOT, "music_client.py"), run_name="__main__")\n'
        '        return 0\n')
assert t.count(A_BR) == 1, "--music-client 앵커 %d" % t.count(A_BR)
R_BR = '''    if args and args[0] == "--music-client":
        os.environ["MICHEL_OVERLAY_FROZEN"] = "1"    # 오버레이 생존확인을 exe 기준으로
        os.environ["MICHEL_ROOT"] = ROOT             # logs/·pid 위치는 exe 폴더
        try:
            import music_client                      # exe 안에 포함된 모듈
        except Exception as _exc:
            sys.stderr.write("music_client 모듈 없음: %r\\n" % (_exc,))
            _ext = os.path.join(ROOT, "music_client.py")
            if os.path.isfile(_ext):                 # 소스 실행 폴백
                runpy.run_path(_ext, run_name="__main__")
                return 0
            return 3
        try:
            music_client.main()
        except KeyboardInterrupt:
            pass
        return 0
'''
t = t.replace(A_BR, R_BR, 1)

shutil.copy2(MV, MV + ".bak_musicmod_" + stamp)
write(MV, t, crlf)
py_compile.compile(MV, doraise=True)
print("michel_voice.py OK")

# ---------- 3) build bat ----------
t, crlf = read(BAT)
A_B = " --hidden-import speech_to_speech._torch_shim ^\n"
assert t.count(A_B) == 1, "bat 앵커 %d" % t.count(A_B)
shutil.copy2(BAT, BAT + ".bak_musicmod_" + stamp)
write(BAT, t.replace(A_B, A_B + " --hidden-import music_client ^\n", 1), crlf)
print("build_light5.bat OK")

# ---------- 4) assemble ----------
t, crlf = read(ASM)
A_A1 = 'for f in ("music_client.py",):\n    if (SRC / f).exists():\n        shutil.copy2(SRC / f, DST / f)\n'
c = t.count(A_A1)
assert c == 1, "assemble 앵커1 %d" % c
t = t.replace(A_A1, "", 1)
A_A2 = '"overlay", "music_client.py")}'
assert t.count(A_A2) == 1, "assemble 앵커2 %d" % t.count(A_A2)
t = t.replace(A_A2, '"overlay")}', 1)
shutil.copy2(ASM, ASM + ".bak_musicmod_" + stamp)
write(ASM, t, crlf)
py_compile.compile(ASM, doraise=True)
print("_assemble_portable.py OK")
print("stamp", stamp)
