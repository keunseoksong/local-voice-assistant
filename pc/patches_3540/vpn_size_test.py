# -*- coding: utf-8 -*-
"""STT 업로드 크기별 통과 여부 — MTU/DLP 차단인지 판정."""
import io
import time
import urllib.request
import wave

URL = "http://<GPU2080>:8792/v1/audio/transcriptions"


def make_wav(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


def post(wav: bytes, timeout=15):
    bd = "----t"
    body = (f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"t.wav\"\r\n"
            f"Content-Type: audio/wav\r\n\r\n").encode() + wav + \
           (f"\r\n--{bd}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n"
            f"faster-whisper-large-v3-turbo\r\n--{bd}--\r\n").encode()
    req = urllib.request.Request(URL, data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={bd}",
                                          "Authorization": "Bearer local"})
    t0 = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        return f"OK {r.status} {round((time.time()-t0)*1000)}ms {r.read()[:60]}", len(body)
    except Exception as e:
        return f"ERR {type(e).__name__} {str(e)[:70]} {round((time.time()-t0)*1000)}ms", len(body)


lines = []
for sec in (0.1, 0.3, 0.6, 1.0, 2.0):
    wav = make_wav(sec)
    res, n = post(wav)
    line = f"{sec:>4}s  body={n:>6}B  → {res}"
    print(line, flush=True)
    lines.append(line)

open("D:/Ai_Model/MichelVoice_Portable/logs/_sizes.txt", "w", encoding="utf-8").write("\n".join(lines))
