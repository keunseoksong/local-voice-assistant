# -*- coding: utf-8 -*-
"""3540 MichelVoice 크래시 증거 수집."""
import os
import subprocess
import time

MP = "D:/Ai_Model/MichelVoice_Portable"

r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq MichelVoice.exe", "/FO", "CSV", "/NH"],
                   capture_output=True, text=True, encoding="cp949", errors="replace")
print("앱실행:", "실행중" if "MichelVoice" in (r.stdout or "") else "없음")

# 최근 40분 애플리케이션 오류 이벤트
ps = (
    "$t=(Get-Date).AddMinutes(-40); "
    "Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=$t} -ErrorAction SilentlyContinue | "
    "Where-Object { $_.Message -match 'MichelVoice|python' } | "
    "Select-Object -First 6 TimeCreated,ProviderName,Id,LevelDisplayName,@{n='Msg';e={$_.Message.Substring(0,[Math]::Min(700,$_.Message.Length))}} | "
    "Format-List | Out-String -Width 200"
)
p = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, text=True, encoding="cp949", errors="replace",
                   creationflags=0x08000000)
print("=== 이벤트 로그 ===")
print((p.stdout or "").strip()[:2500] or "(해당 없음)")

# 로그 파일들
for f in ("logs/_overlay_start.log", "logs/_overlay_engine.log", "logs/last-run.log"):
    fp = os.path.join(MP, f)
    if os.path.exists(fp):
        mt = time.strftime("%m-%d %H:%M:%S", time.localtime(os.path.getmtime(fp)))
        txt = open(fp, encoding="utf-8", errors="replace").read()
        print(f"=== {f} ({mt}, {len(txt)}자) 마지막 900자 ===")
        print(txt[-900:])
