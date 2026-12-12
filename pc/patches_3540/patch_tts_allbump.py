# -*- coding: utf-8 -*-
"""모든 TTS 요청이 '최신 우선' — 텍스트(plain) 요청도 엔진 스트림을 끊게.

실측 로그(2026-12-05 08:27)
  epoch=3 stream 187chars → 36.32s audio (25.05s 완주)
  epoch=4 stream 224chars → 37.52s audio (25.75s 완주)
  plain epoch=4 len=14   ← 오버레이(텍스트) 답변은 plain 으로 온다
  → epoch 는 stream 에서만 올라가므로 텍스트 입력은 엔진 발화를 못 끊었다(락 뒤에서 대기).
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


def rep(old, new, label):
    global t
    c = t.count(old)
    assert c == 1, "앵커 %s 개수=%d" % (label, c)
    t = t.replace(old, new, 1)


# 1) 모든 요청이 epoch 를 올리고 자기 취소 이벤트를 받는다
rep("""        if _want_stream:
            _epoch_id, _cancel = _new_stream_request()      # 새 발화 → 옛 발화 무효화
        else:
            _epoch_id, _cancel = _current_epoch(), None""",
    """        # 스트림이든 아니든 '가장 최근 요청'이 이긴다.
        # (오버레이 타이핑 답변은 plain 으로 오므로 stream 만 올리면 엔진 발화를 못 끊는다)
        _epoch_id, _cancel = _new_stream_request()""",
    "1-all-bump")

# 2) plain 경로도 cancel 을 넘긴다
rep("""            pcm, sr = synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct"), epoch=_epoch_id)""",
    """            pcm, sr = synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct"), epoch=_epoch_id, cancel=_cancel)""",
    "2-plain-cancel")

# 3) 로그 라벨/설명 갱신
rep("""def _new_stream_request():
    \"\"\"새 스트리밍 요청 = 새 발화. 이전 생성과 대기 중인 옛 요청을 모두 무효화.\"\"\"""",
    """def _new_stream_request():
    \"\"\"새 요청 = 새 발화. 이전 생성과 대기 중인 옛 요청을 모두 무효화(최신 우선).\"\"\"""",
    "3-doc")

stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_allbump_" + stamp)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
