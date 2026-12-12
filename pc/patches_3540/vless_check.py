# -*- coding: utf-8 -*-
"""VLESS 연결 상태 종합 점검: TTS/STT/bridge + 라우트."""
import json
import subprocess
import time
import urllib.request


def hit(name, url, data=None, ctype=None, timeout=20):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": ctype} if ctype else {})
        r = urllib.request.urlopen(req, timeout=timeout)
        return f"{name:22} OK {r.status} {round((time.time()-t0)*1000)}ms {r.read()[:60]!r}"
    except Exception as e:
        return f"{name:22} ERR {type(e).__name__} {round((time.time()-t0)*1000)}ms {str(e)[:60]}"


out = []
out.append(hit("STT health", "http://<GPU2080>:8792/health"))
out.append(hit("TTS health", "http://<GPU2080>:8791/health"))
body = json.dumps({"input": "안녕", "voice": "sohee", "language": "korean",
                   "response_format": "pcm"}).encode()
out.append(hit("TTS 합성(JSON POST)", "http://<GPU2080>:8791/v1/audio/speech",
               body, "application/json", timeout=30))
out.append(hit("bridge /music/now", "http://<BC250>:8778/music/now"))
out.append(hit("hermes 8642", "http://<BC250>:8642/p/michel-local/v1/models"))

try:
    r = subprocess.run(["cmd", "/c", "route", "print", "100.*"], capture_output=True,
                       text=True, encoding="cp949", errors="replace", timeout=20,
                       creationflags=0x08000000)
    keep = [l.strip() for l in (r.stdout or "").splitlines()
            if l.strip().startswith("100.")][:8]
    out.append("== 100.x 라우트 ==")
    out.extend("  " + k for k in keep)
except Exception as e:
    out.append("route ERR " + str(e)[:60])

text = "\n".join(out)
open("D:/Ai_Model/MichelVoice_Portable/logs/_vless_check.txt", "w", encoding="utf-8").write(text)
print(text)
