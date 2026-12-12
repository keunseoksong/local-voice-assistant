# -*- coding: utf-8 -*-
"""TTS 스트리밍 페이싱 — 재생 속도보다 앞서 보내지 않는다(lead ≤ 0.5초).

문제(2026-12-05 실측)
  TTS 는 RTF 0.69 로 생성 → 36초 답변을 25초에 전부 전송.
  클라이언트(3540 엔진)는 그걸 재생 큐에 쌓아두므로, 서버가 스트림을 끊어도
  이미 받은 ~11초(두 문장)가 계속 재생된다(중단이 안 들리는 진짜 이유).

처방
  청크를 보낸 뒤 "보낸 오디오 길이 - 경과 시간"이 TTS_PACE_LEAD(기본 0.5초)를
  넘으면 그만큼 쉰다. 엔진 큐가 1초 미만으로 유지되어 중단이 즉시 들린다.
  생성 속도에는 영향이 없다(이미 생성된 것을 천천히 보낼 뿐).
"""
import os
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


# 1) 상수 추가
rep("""CHUNK_SIZE = int(os.environ.get("TTS_CHUNK_SIZE", "4"))""",
    """CHUNK_SIZE = int(os.environ.get("TTS_CHUNK_SIZE", "4"))
# 스트리밍 페이싱: 보낸 오디오가 재생보다 이만큼(초) 앞서면 쉰다.
PACE_LEAD = float(os.environ.get("TTS_PACE_LEAD", "0.5"))""",
    "1-const")

# 2) stream_synth 에 페이싱 삽입
rep("""            gen = _gen(piece, speaker, language, instruct)
            sr = _sr
            try:""",
    """            gen = _gen(piece, speaker, language, instruct)
            sr = _sr
            _sent_s = 0.0                 # 보낸 오디오 길이(초)
            _t_send = time.time()
            try:""",
    "2-init")

rep("""                    chunk, sr = _chunk_bytes(item, sr)
                    if chunk:
                        yield chunk""",
    """                    chunk, sr = _chunk_bytes(item, sr)
                    if chunk:
                        yield chunk
                        # 재생 속도에 맞춰 흘려보낸다(클라이언트 큐가 쌓이지 않게)
                        _sent_s += len(chunk) / 2.0 / float(sr or 24000)
                        _lead = _sent_s - (time.time() - _t_send)
                        if _lead > PACE_LEAD:
                            time.sleep(min(0.25, _lead - PACE_LEAD + 0.05))""",
    "3-pace")

stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_pace_" + stamp)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
