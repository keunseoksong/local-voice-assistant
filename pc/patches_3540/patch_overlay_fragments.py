# -*- coding: utf-8 -*-
"""3540 오버레이 TextSpeaker — 문장 파편(1~2글자)을 TTS로 보내지 않는다.

증상(2026-12-05 로그)
  req kind=plain len=2 '이,'     -> 2.32s audio
  req kind=plain len=1 ''        -> 10.88s audio   ← 1글자가 10초 헛소리
  req kind=plain len=1 ''        ->  8.64s audio
원인: 문장 분할이 만든 파편을 그대로 합성 → 모델이 늘어놓는다.

처방: 의미 글자(한글/영숫자) 2개 미만인 조각은 다음 조각과 합친다(carry).
      finish() 에서는 남은 조각을 그대로 보낸다(짧은 대답 "응." 보존).
"""
import py_compile
import shutil
import time

P = r"D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py"
raw = open(P, "rb").read()
CRLF = b"\r\n" in raw
t = raw.decode("utf-8", "replace")
if CRLF:
    t = t.replace("\r\n", "\n")

OLD = """    def feed(self, text: str) -> None:
        t = _strip_tts_tags(text or "")
        if not t:
            return
        for s in re.split(r"(?<=[.!?…。！？])\\s+", t):
            s = s.strip()
            if s:
                self._sents.put(s)

    def finish(self) -> None:
        self._done.set()"""

NEW = """    def feed(self, text: str) -> None:
        t = _strip_tts_tags(text or "")
        if not t:
            return
        carry = getattr(self, "_carry", "")
        for s in re.split(r"(?<=[.!?…。！？])\\s+", t):
            s = s.strip()
            if not s:
                continue
            merged = (carry + " " + s).strip() if carry else s
            # 의미 글자(한글/영숫자)가 2개 미만이면 다음 조각과 합친다.
            # (1~2글자 파편을 그대로 합성하면 모델이 8~10초 헛소리를 만든다)
            if len(re.sub(r"[^0-9A-Za-z가-힣]", "", merged)) < 2:
                carry = merged
                continue
            carry = ""
            self._sents.put(merged)
        self._carry = carry

    def finish(self) -> None:
        carry = getattr(self, "_carry", "")
        if carry and re.sub(r"[^0-9A-Za-z가-힣]", "", carry):
            self._sents.put(carry)
        self._carry = ""
        self._done.set()"""

assert t.count(OLD) == 1, "앵커 개수=%d" % t.count(OLD)
stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, P + ".bak_frag_" + stamp)
t = t.replace(OLD, NEW, 1)
out = t.replace("\n", "\r\n") if CRLF else t
open(P, "wb").write(out.encode("utf-8"))
py_compile.compile(P, doraise=True)
print("OK bytes=%d stamp=%s" % (len(out), stamp))
