# -*- coding: utf-8 -*-
"""3540 엔진 — --tts openai 모드에서도 /control(재생 즉시 중단) 문을 열게 한다.

배경
  local_speak.py 에는 register_playback()/flush_playback()/cancel_response() 와
  8776 HTTP 서버가 이미 있다. 그런데 start_speak_server() 는 로컬 TTS 핸들러가
  있을 때만 호출되므로, --tts openai (2080ti 위임) 에서는 8776 이 열리지 않아
  오버레이의 _engine_flush() 가 조용히 실패했다(텍스트 barge-in 무효).

수정
  audio worker(부모 프로세스)가 재생 프록시를 등록하는 그 자리에서
  start_speak_server(None) 을 호출 → /control 만 열린 문이 상시 뜬다.
  (TTS 백엔드와 무관. /speak 는 핸들러가 없어 500 이지만 이 경로는 쓰지 않는다.)
"""
import os
import py_compile
import shutil
import time

P = r"D:/Ai_Model/MichelVoice_Portable/src/speech_to_speech/api/openai_realtime/audio_client.py"
raw = open(P, "rb").read()
CRLF = b"\r\n" in raw
t = raw.decode("utf-8", "replace")
if CRLF:
    t = t.replace("\r\n", "\n")

OLD = """            from speech_to_speech.TTS import local_speak as _ls
            _ls.register_playback(self.playback)
            print(f"[audio] playback registered pid={_os.getpid()}", flush=True)"""

NEW = """            from speech_to_speech.TTS import local_speak as _ls
            _ls.register_playback(self.playback)
            # barge-in: --tts openai 에서도 /control(재생 즉시 중단) 문을 연다.
            try:
                _ls.start_speak_server(None)
            except Exception as _se:
                print(f"[audio] control server skip: {_se}", flush=True)
            print(f"[audio] playback registered pid={_os.getpid()}", flush=True)"""

assert t.count(OLD) == 1, "앵커 개수=%d" % t.count(OLD)
stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_control8776_" + stamp)
t = t.replace(OLD, NEW, 1)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
