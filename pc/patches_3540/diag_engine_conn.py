# -*- coding: utf-8 -*-
"""앱/엔진이 실제로 어느 주소로 요청하는지 + 연결 실패 흔적 확인."""
import json
import os
import subprocess


def run(cmd, timeout=25):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="cp949",
                           errors="replace", timeout=timeout, creationflags=0x08000000)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"ERR {type(e).__name__}: {e}"


MP = "D:/Ai_Model/MichelVoice_Portable"

print("== voice_config.json ==")
p = os.path.join(MP, "core", "voice_config.json")
if os.path.exists(p):
    try:
        print(json.dumps(json.load(open(p, encoding="utf-8-sig")), ensure_ascii=False, indent=1)[:1800])
    except Exception as e:
        print("읽기 실패", e)

print("== 실행 중 프로세스 커맨드라인 ==")
ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -match "
      "'MichelVoice|speech-to-speech|python|pythonw|chipper' } | "
      "Select-Object ProcessId,Name,@{n='CL';e={$_.CommandLine}} | "
      "Format-List | Out-String -Width 300")
out = run(["powershell", "-NoProfile", "-Command", ps], timeout=40)
for line in out.splitlines():
    if line.strip():
        print("  ", line.strip()[:260])

print("== 로그의 연결 오류 (마지막) ==")
for f in ("logs/michelvoice-stdout.log", "logs/_overlay_engine.log", "logs/last-run.log"):
    fp = os.path.join(MP, f)
    if not os.path.exists(fp):
        continue
    txt = open(fp, encoding="utf-8", errors="replace").read()
    hits = [l for l in txt.splitlines() if any(k in l for k in
            ("ConnectError", "ReadError", "연결", "refused", "timed out", "Timeout", "8791", "8792"))]
    print(f"-- {f}: {len(hits)}건")
    for l in hits[-5:]:
        print("     ", l.strip()[:180])
