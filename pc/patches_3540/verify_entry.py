# -*- coding: utf-8 -*-
"""CArchive 안의 진입 스크립트(voice_server)에 _fatal_restart 가 있는지."""
import marshal
import sys
import types

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EXE = r"D:\TTS_STT_Server\build\dist\VoiceServer\VoiceServer.exe"
from PyInstaller.archive.readers import CArchiveReader

c = CArchiveReader(EXE)
raw = c.extract("voice_server")
print("type:", type(raw).__name__, "bytes:", len(raw) if hasattr(raw, "__len__") else "?")

code = raw
if isinstance(raw, (bytes, bytearray)):
    code = marshal.loads(bytes(raw))
print("is code:", isinstance(code, types.CodeType))

names, consts = set(), set()


def walk(co, depth=0):
    if depth > 8 or not isinstance(co, types.CodeType):
        return
    names.update(co.co_names)
    for k in co.co_consts:
        if isinstance(k, str):
            consts.add(k)
        elif isinstance(k, types.CodeType):
            walk(k, depth + 1)


walk(code)
for m in ("_fatal_restart", "set_fatal_hook", "_gpu_arg", "_restart"):
    print("  name", m, "->", m in names)
for m in ("CUDA 치명 오류 — 프로세스 재시작",):
    print("  const", m[:20], "->", m in consts)
