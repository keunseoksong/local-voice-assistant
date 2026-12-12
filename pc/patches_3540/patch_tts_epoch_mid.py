# -*- coding: utf-8 -*-
"""생성 중에도 epoch 가 바뀌면 청크 경계에서 즉시 중단(스트림·비스트림 모두)."""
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


# 1) 스트리밍: 청크마다 epoch 확인
rep("""                    if chunk:
                        yield chunk
                    if cancel is not None and cancel.is_set():
                        break""",
    """                    if chunk:
                        yield chunk
                    if cancel is not None and cancel.is_set():
                        print("[tts] stream break (superseded mid-generation)", flush=True)
                        break
                    if epoch is not None and epoch != _current_epoch():
                        print("[tts] stream break (stale epoch mid-generation)", flush=True)
                        break""",
    "1-stream-mid")

# 2) 비스트림: 청크마다 epoch 확인
rep("""                if chunk:
                    parts.append(chunk)
                if cancel is not None and cancel.is_set():
                    break""",
    """                if chunk:
                    parts.append(chunk)
                if cancel is not None and cancel.is_set():
                    print("[tts] break (superseded mid-generation)", flush=True)
                    break
                if epoch is not None and epoch != _current_epoch():
                    print("[tts] break (stale epoch mid-generation)", flush=True)
                    break""",
    "2-plain-mid")

stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_epochmid_" + stamp)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
