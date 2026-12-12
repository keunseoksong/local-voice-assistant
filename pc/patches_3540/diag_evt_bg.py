# -*- coding: utf-8 -*-
"""이벤트 로그를 백그라운드로 뽑아 파일에 남긴다(소켓 타임아웃 회피)."""
import os
import subprocess

MP = "D:/Ai_Model/MichelVoice_Portable"
out = os.path.join(MP, "logs", "_evt.txt")
ps = (
    "$ErrorActionPreference='SilentlyContinue'; "
    "'== NOW ' + (Get-Date -Format 'MM-dd HH:mm:ss'); "
    "Get-Process MichelVoice | Select-Object Id,StartTime,@{n='MB';e={[int]($_.WorkingSet64/1MB)}} | Format-Table -AutoSize | Out-String -Width 120; "
    "$t=(Get-Date).AddHours(-8); "
    "Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=$t} | "
    "Where-Object { $_.Message -match 'MichelVoice' -and ($_.Id -eq 1000 -or $_.Id -eq 1001) } | "
    "Select-Object -First 8 TimeCreated,Id,@{n='M';e={($_.Message -split \"`n\" | Select-String 'P4:|P7:|모듈 이름|응용 프로그램 이름').Line -join ' | '}} | "
    "Format-Table -AutoSize | Out-String -Width 200"
)
r = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps],
                     stdout=open(out, "w", encoding="utf-8", errors="replace"),
                     stderr=subprocess.STDOUT, creationflags=0x08000000)
print("PS_STARTED", r.pid, "→", out)
