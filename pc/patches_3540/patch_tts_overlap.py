# -*- coding: utf-8 -*-
"""겹침 축소: 취소를 청크 전송 '전'에 확인 + CHUNK_SIZE 8 → 4(0.66s → 0.33s)."""
import py_compile
import shutil
import time

P = r"D:/TTS_STT_Server/source/tts_http_server.py"
raw = open(P, "rb").read()
CRLF = b"\r\n" in raw
t = raw.decode("utf-8", "replace")
if CRLF:
    t = t.replace("\r\n", "\n")


def rep(old, new, label):
    global t
    c = t.count(old)
    assert c == 1, "앵커 %s 개수=%d" % (label, c)
    t = t.replace(old, new, 1)


# 1) 스트리밍: yield 전에 취소/epoch 확인 (지금은 yield 뒤라 1청크가 더 나간다)
rep("""                for item in gen:
                    chunk, sr = _chunk_bytes(item, sr)
                    if chunk:
                        yield chunk
                    if cancel is not None and cancel.is_set():
                        print("[tts] stream break (superseded mid-generation)", flush=True)
                        break
                    if epoch is not None and epoch != _current_epoch():
                        print("[tts] stream break (stale epoch mid-generation)", flush=True)
                        break""",
    """                for item in gen:
                    if cancel is not None and cancel.is_set():
                        print("[tts] stream break (superseded before send)", flush=True)
                        break
                    if epoch is not None and epoch != _current_epoch():
                        print("[tts] stream break (stale epoch before send)", flush=True)
                        break
                    chunk, sr = _chunk_bytes(item, sr)
                    if chunk:
                        yield chunk
                    if cancel is not None and cancel.is_set():
                        print("[tts] stream break (superseded mid-generation)", flush=True)
                        break
                    if epoch is not None and epoch != _current_epoch():
                        print("[tts] stream break (stale epoch mid-generation)", flush=True)
                        break""",
    "1-stream-precheck")

# 2) CHUNK_SIZE 확인/축소
import re
m = re.search(r"^CHUNK_SIZE\s*=\s*(\d+)", t, re.M)
if not m:
    m = re.search(r"^_CHUNK\w*\s*=\s*(\d+)", t, re.M)
print("chunk 현재:", m.group(0) if m else "못 찾음")
if m and m.group(1) != "4":
    t = t.replace(m.group(0), m.group(0).split("=")[0] + "= 4", 1)

stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_overlap_" + stamp)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
