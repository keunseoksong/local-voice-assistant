# -*- coding: utf-8 -*-
"""VoiceServer(2080ti) TTS — '새 발화가 오면 옛 발화 무효화'(최신 우선) 이식.

배경(2026-12-05 실측)
  · 3540 음성비서는 barge-in 때 TTS 연결을 닫지 않는다 → 서버 [aborted] 0건
  · 한 답변은 stream(첫 문장) + 비스트림(이어지는 문장) 여러 요청으로 나뉘어 오고,
    앞 생성이 끝날 때까지 13~24초 대기한다
  · 그래서 barge-in 해도 옛 대기열이 살아남아 새 발화 사이로 섞여 나온다

처방
  · 스트리밍 요청이 오면 epoch 를 올리고 이전 생성에 취소 신호
  · 대기 중이던 옛 epoch 요청은 생성 전에 조용히 종료(문장 오염 방지)
  · 생성은 항상 청크 경계에서 끊고 close + cuda.synchronize (그래프 버퍼 오염 방지)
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


# 1) epoch/cancel 기반 구조 추가
rep("""_fatal_hook = None
""", """_fatal_hook = None

# --- 최신 우선(새 발화가 오면 옛 발화 폐기) ---
_epoch = 0
_epoch_guard = threading.Lock()
_cancel_evt = None


def _new_stream_request():
    \"\"\"새 스트리밍 요청 = 새 발화. 이전 생성과 대기 중인 옛 요청을 모두 무효화.\"\"\"
    global _epoch, _cancel_evt
    with _epoch_guard:
        prev = _cancel_evt
        _epoch += 1
        _cancel_evt = threading.Event()
        mine_epoch, mine_evt = _epoch, _cancel_evt
    if prev is not None:
        prev.set()
    return mine_epoch, mine_evt


def _current_epoch():
    with _epoch_guard:
        return _epoch
""", "1-epoch")

# 2) stream_synth 시그니처 + 루프 가드
rep("""def stream_synth(text, speaker=None, language=None, instruct=None):
    for piece in _split_text(text):
        with _lock:
            gen = _gen(piece, speaker, language, instruct)
            sr = _sr
            try:
                for item in gen:
                    chunk, sr = _chunk_bytes(item, sr)
                    if chunk:
                        yield chunk
            finally:""",
    """def stream_synth(text, speaker=None, language=None, instruct=None, epoch=None, cancel=None):
    for piece in _split_text(text):
        if cancel is not None and cancel.is_set():
            print("[tts] stream dropped (superseded before piece)", flush=True)
            return
        if epoch is not None and epoch != _current_epoch():
            print("[tts] stream dropped (stale epoch %d<%d)" % (epoch, _current_epoch()), flush=True)
            return
        with _lock:
            if cancel is not None and cancel.is_set():
                print("[tts] stream dropped (superseded at lock)", flush=True)
                return
            if epoch is not None and epoch != _current_epoch():
                print("[tts] stream dropped (stale epoch at lock)", flush=True)
                return
            gen = _gen(piece, speaker, language, instruct)
            sr = _sr
            try:
                for item in gen:
                    chunk, sr = _chunk_bytes(item, sr)
                    if chunk:
                        yield chunk
                    if cancel is not None and cancel.is_set():
                        break
            finally:""", "2-stream_synth")

# 3) synth / _synth_one 도 epoch 를 받아 옛 요청을 건너뛴다
rep("""def synth(text, speaker=None, language=None, instruct=None):
    parts = []
    sr = _sr
    pieces = _split_text(text)
    if not pieces:
        raise ValueError("empty text")
    for _piece in pieces:
        _parts_chunk, sr = _synth_one(_piece, speaker, language, instruct)
        parts.extend(_parts_chunk)""",
    """def synth(text, speaker=None, language=None, instruct=None, epoch=None, cancel=None):
    parts = []
    sr = _sr
    pieces = _split_text(text)
    if not pieces:
        raise ValueError("empty text")
    for _piece in pieces:
        if epoch is not None and epoch != _current_epoch():
            print("[tts] dropped (stale epoch)", flush=True)
            break
        if cancel is not None and cancel.is_set():
            print("[tts] dropped (superseded)", flush=True)
            break
        _parts_chunk, sr = _synth_one(_piece, speaker, language, instruct, epoch, cancel)
        parts.extend(_parts_chunk)""", "3-synth")

rep("""def _synth_one(piece, speaker=None, language=None, instruct=None):
    parts = []
    sr = _sr
    with _lock:
        gen = _gen(piece, speaker, language, instruct)
        try:
            for item in gen:
                chunk, sr = _chunk_bytes(item, sr)
                if chunk:
                    parts.append(chunk)
        finally:
            try:
                gen.close()
            except Exception:
                pass
    return parts, sr""",
    """def _synth_one(piece, speaker=None, language=None, instruct=None, epoch=None, cancel=None):
    parts = []
    sr = _sr
    with _lock:
        if epoch is not None and epoch != _current_epoch():
            print("[tts] dropped (stale epoch at lock)", flush=True)
            return parts, sr
        gen = _gen(piece, speaker, language, instruct)
        try:
            for item in gen:
                chunk, sr = _chunk_bytes(item, sr)
                if chunk:
                    parts.append(chunk)
                if cancel is not None and cancel.is_set():
                    break
        finally:
            try:
                gen.close()
            except Exception:
                pass
            _cuda_sync()
    return parts, sr""", "4-synth_one")

# 4) 요청 진입: 스트림이면 epoch 증가, 아니면 현재 epoch 스냅샷
rep("""        t0 = time.time()

        _mp3 = ("mp3" in self.path) or (str(req.get("format") or "").lower() == "mp3")
        _want_stream = bool(req.get("stream")) or self.path.startswith("/v1/audio/speech_stream") or _mp3""",
    """        t0 = time.time()

        _mp3 = ("mp3" in self.path) or (str(req.get("format") or "").lower() == "mp3")
        _want_stream = bool(req.get("stream")) or self.path.startswith("/v1/audio/speech_stream") or _mp3
        if _want_stream:
            _epoch_id, _cancel = _new_stream_request()      # 새 발화 → 옛 발화 무효화
        else:
            _epoch_id, _cancel = _current_epoch(), None
        print("[tts] req kind=%s epoch=%d len=%d %r" %
              ("stream" if _want_stream else "plain", _epoch_id, len(str(text)), str(text)[:16]), flush=True)""",
    "5-request-entry")

# 5) 두 스트리밍 호출부에 epoch/cancel 전달
rep("""                        for _c in stream_synth(*_args):""",
    """                        for _c in stream_synth(*_args, epoch=_epoch_id, cancel=_cancel):""",
    "6-mp3-call")

rep("""                for chunk in stream_synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct")):""",
    """                for chunk in stream_synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct"), epoch=_epoch_id, cancel=_cancel):""",
    "7-pcm-call")

# 6) 비스트림 호출부
rep("""            pcm, sr = synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct"))""",
    """            pcm, sr = synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct"), epoch=_epoch_id)""",
    "8-synth-call")

# 7) 워밍업 호출은 epoch 없이
assert "for _ in stream_synth(\"Warm up.\", DEFAULT_SPEAKER, DEFAULT_LANG)" in t

stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_epoch_" + stamp)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
