# -*- coding: utf-8 -*-
"""빌드 산출물 안에 패치 코드가 실제로 들어갔는지 확인(실행 없이)."""
import sys
import types

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PYZ = r"D:\TTS_STT_Server\build\work\VoiceServer\PYZ-00.pyz"
EXE = r"D:\TTS_STT_Server\build\dist\VoiceServer\VoiceServer.exe"

from PyInstaller.archive.readers import ZlibArchiveReader, CArchiveReader


def strings(code, out, depth=0):
    if depth > 6 or not isinstance(code, types.CodeType):
        return
    for c in code.co_consts:
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, types.CodeType):
            strings(c, out, depth + 1)


def check(label, code, markers):
    got = []
    strings(code, got)
    blob = "\n".join(got)
    print("==", label, "strings:", len(got))
    for m in markers:
        print("   ", m, "->", m in blob)


z = ZlibArchiveReader(PYZ)
code_tts = z.extract("tts_http_server")
check("tts_http_server", code_tts, ["[aborted]", "set_fatal_hook", "_cuda_sync", "_fatal_cuda"])

try:
    c = CArchiveReader(EXE)
    names = [n for n in c.toc if "voice_server" in str(n)]
    print("carchive entries matching voice_server:", names[:5])
    obj = c.extract("voice_server")
    check("voice_server", obj, ["_fatal_restart", "set_fatal_hook"])
except Exception as exc:
    print("carchive check skipped:", type(exc).__name__, exc)
