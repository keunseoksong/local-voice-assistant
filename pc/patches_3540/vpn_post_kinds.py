# -*- coding: utf-8 -*-
"""POST 종류별 비교: JSON POST(TTS) vs multipart(STT) — 무엇이 막히는지 판정."""
import json
import time
import urllib.request

TTS = "http://<GPU2080>:8791"
STT = "http://<GPU2080>:8792"


def call(name, req, timeout=15):
    t0 = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        return f"{name:26} OK {r.status} {round((time.time()-t0)*1000)}ms {r.read()[:50]}"
    except Exception as e:
        return f"{name:26} ERR {type(e).__name__} {str(e)[:60]} {round((time.time()-t0)*1000)}ms"


lines = []

# 1) JSON POST (TTS 합성, 아주 짧은 텍스트)
body = json.dumps({"input": "안", "voice": "sohee", "language": "korean",
                   "response_format": "pcm"}).encode()
req = urllib.request.Request(TTS + "/v1/audio/speech", data=body,
                             headers={"Content-Type": "application/json"})
lines.append(call("TTS JSON POST(짧음)", req, timeout=25))
print(lines[-1], flush=True)

# 2) STT: multipart
bd = "----t"
small = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
body2 = (f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"t.wav\"\r\n"
         f"Content-Type: audio/wav\r\n\r\n").encode() + small + \
        (f"\r\n--{bd}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nx\r\n--{bd}--\r\n").encode()
req2 = urllib.request.Request(STT + "/v1/audio/transcriptions", data=body2,
                              headers={"Content-Type": f"multipart/form-data; boundary={bd}"})
lines.append(call("STT multipart(68B)", req2))
print(lines[-1], flush=True)

# 3) STT: 빈 본문 POST (본문 없는 POST 허용 여부)
req3 = urllib.request.Request(STT + "/v1/audio/transcriptions", data=b"",
                              headers={"Content-Type": "application/json"})
lines.append(call("STT POST(빈 본문)", req3))
print(lines[-1], flush=True)

open("D:/Ai_Model/MichelVoice_Portable/logs/_postkinds.txt", "w", encoding="utf-8").write("\n".join(lines))
