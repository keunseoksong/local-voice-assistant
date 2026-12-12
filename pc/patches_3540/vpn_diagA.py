# -*- coding: utf-8 -*-
"""VPN 켠 상태 진단: 100.64/10 라우트가 어디로 가는가 + 업로드 통과 여부."""
import io
import subprocess
import time
import urllib.request
import wave

OUT = []


def sh(args, timeout=25):
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="cp949",
                           errors="replace", timeout=timeout, creationflags=0x08000000)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"ERR {type(e).__name__}: {e}"


def post(wav, timeout=15):
    bd = "----t"
    body = (f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"t.wav\"\r\n"
            f"Content-Type: audio/wav\r\n\r\n").encode() + wav + \
           (f"\r\n--{bd}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n"
            f"faster-whisper-large-v3-turbo\r\n--{bd}--\r\n").encode()
    req = urllib.request.Request("http://<GPU2080>:8792/v1/audio/transcriptions", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={bd}"})
    t0 = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        return f"OK {r.status} {round((time.time()-t0)*1000)}ms"
    except Exception as e:
        return f"ERR {type(e).__name__} {round((time.time()-t0)*1000)}ms"


print("== route print 100.* ==", flush=True)
rt = sh(["cmd", "/c", "route", "print", "100.*"])
for line in rt.splitlines():
    s = line.strip()
    if s and (s.startswith("100.") or "인터페이스" in s or "Interface" in s or "활성" in s):
        OUT.append("  " + s[:100])

print("== 인터페이스 MTU ==", flush=True)
mt = sh(["cmd", "/c", "netsh interface ipv4 show subinterfaces"])
for line in mt.splitlines():
    s = line.strip()
    if s and ("MTU" in s or s.startswith("---") or s[:1].isdigit() or any(k in s for k in ("Tailscale", "이더넷", "Panda", "TAP"))):
        OUT.append("  " + s[:100])

print("== 첫 홉 (tracert -h 2) ==", flush=True)
tr = sh(["tracert", "-d", "-h", "2", "-w", "700", "<GPU2080>"], timeout=20)
for line in tr.splitlines()[:6]:
    if line.strip():
        OUT.append("  " + line.strip()[:100])

buf = io.BytesIO()
with wave.open(buf, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(b"\x00\x00" * 16000)
OUT.append("== 1초(32KB) STT 업로드 ==")
OUT.append("  " + post(buf.getvalue()))

text = "\n".join(OUT)
open("D:/Ai_Model/MichelVoice_Portable/logs/_vpnA.txt", "w", encoding="utf-8").write(text)
print(text)
