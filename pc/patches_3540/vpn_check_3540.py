# -*- coding: utf-8 -*-
"""VPN 켜진 3540에서 2080 STT/TTS 도달성 측정 (파일로 결과 기록)."""
import io
import time
import urllib.request
import wave


def get(url, t=5):
    t0 = time.time()
    try:
        r = urllib.request.urlopen(url, timeout=t)
        return r.status, r.read()[:120], round((time.time() - t0) * 1000)
    except Exception as e:
        return f"ERR {type(e).__name__}", str(e)[:90], round((time.time() - t0) * 1000)


out = []
for name, url in (("TTS", "http://<GPU2080>:8791/health"),
                  ("STT", "http://<GPU2080>:8792/health"),
                  ("bridge", "http://<BC250>:8778/music/now"),
                  ("hermes", "http://<BC250>:8642/p/michel-local/v1/models")):
    s, b, ms = get(url)
    out.append(f"{name:8} {s} {ms}ms {str(b)[:100]}")

buf = io.BytesIO()
with wave.open(buf, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(b"\x00\x00" * 16000)
bd = "----t"
body = (f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"t.wav\"\r\n"
        f"Content-Type: audio/wav\r\n\r\n").encode() + buf.getvalue() + \
       (f"\r\n--{bd}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n"
        f"faster-whisper-large-v3-turbo\r\n--{bd}--\r\n").encode()
req = urllib.request.Request("http://<GPU2080>:8792/v1/audio/transcriptions", data=body,
                             headers={"Content-Type": f"multipart/form-data; boundary={bd}",
                                      "Authorization": "Bearer local"})
t0 = time.time()
try:
    r = urllib.request.urlopen(req, timeout=35)
    out.append(f"STT POST {r.status} {round((time.time()-t0)*1000)}ms {r.read()[:120]}")
except Exception as e:
    out.append(f"STT POST ERR {type(e).__name__} {str(e)[:100]} {round((time.time()-t0)*1000)}ms")

text = "\n".join(out)
open("D:/Ai_Model/MichelVoice_Portable/logs/_vpncheck.txt", "w", encoding="utf-8").write(text)
print(text)
