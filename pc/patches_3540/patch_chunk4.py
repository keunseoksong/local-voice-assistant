# -*- coding: utf-8 -*-
"""CHUNK_SIZE 기본값 8 → 4 (0.64초 → 0.32초 오디오 단위)."""
import shutil
import time

P = r"D:/TTS_STT_Server/source/tts_http_server.py"
raw = open(P, "rb").read()
CRLF = b"\r\n" in raw
t = raw.decode("utf-8", "replace")
if CRLF:
    t = t.replace("\r\n", "\n")

OLD = 'CHUNK_SIZE = int(os.environ.get("TTS_CHUNK_SIZE", "8"))'
NEW = 'CHUNK_SIZE = int(os.environ.get("TTS_CHUNK_SIZE", "4"))'
print("발견:", t.count(OLD))
if t.count(OLD) == 1:
    shutil.copy2(P, P + ".bak_chunk4_" + time.strftime("%Y%m%d_%H%M%S"))
    t = t.replace(OLD, NEW, 1)
    out = t.replace("\n", "\r\n") if CRLF else t
    open(P, "wb").write(out.encode("utf-8"))

import py_compile
py_compile.compile(P, doraise=True)
line = [l for l in open(P, encoding="utf-8").read().splitlines() if "TTS_CHUNK_SIZE" in l][0]
print("현재:", line.strip(), "| compile OK")
