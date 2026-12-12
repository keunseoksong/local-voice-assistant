# -*- coding: utf-8 -*-
"""이번 빌드(exe/Work)의 tts_http_server 에 epoch 로직이 들어갔는지."""
import sys
import types

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PYZ = r"D:\TTS_STT_Server\build\work\VoiceServer\PYZ-00.pyz"
from PyInstaller.archive.readers import ZlibArchiveReader

z = ZlibArchiveReader(PYZ)
code = z.extract("tts_http_server")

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
for n in ("_new_stream_request", "_current_epoch", "_synth_one"):
    print("name", n, "->", n in names)
for c in ("[tts] req kind=%s epoch=%d len=%d %r", "stale epoch"):
    hit = any(c in x for x in consts)
    print("const", c[:28], "->", hit)
