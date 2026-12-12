# -*- coding: utf-8 -*-
"""2080ti TTS — 의미 글자가 없는 입력(문장부호·공백만)은 합성하지 않는다.

실측: len=1 '' -> 10.88s audio, len=1 '' -> 8.64s audio (모델 헛소리)
"""
import py_compile
import shutil
import time

P = r"D:/TTS_STT_Server/source/tts_http_server.py"
raw = open(P, "rb").read()
CRLF = b"\r\n" in raw
t = raw.decode("utf-8", "replace")
if CRLF:
    t = t.replace("\r\n", "\n")

OLD = """        if not str(text).strip():
            return self._send(400, b'{"error":"no input"}', "application/json")"""

NEW = """        if not str(text).strip():
            return self._send(400, b'{"error":"no input"}', "application/json")
        # 문장부호·공백만 있는 입력은 합성하지 않는다.
        # (1글자짜리 파편이 8~10초 헛소리 오디오로 나오는 것을 실측)
        if not re.sub(r"[^0-9A-Za-z가-힣]", "", str(text)):
            print("[tts] skip (no meaningful chars) %r" % str(text)[:12], flush=True)
            return self._send(204, b"", "audio/pcm")"""

assert t.count(OLD) == 1, "앵커 개수=%d" % t.count(OLD)
stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_nofrag_" + stamp)
t = t.replace(OLD, NEW, 1)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
