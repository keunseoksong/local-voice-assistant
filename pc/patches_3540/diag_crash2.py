# -*- coding: utf-8 -*-
"""MichelVoice 크래시 시각 정밀 확인."""
import subprocess
import time

ps = (
    "Get-Process MichelVoice -ErrorAction SilentlyContinue | "
    "Select-Object Id,StartTime,@{n='MB';e={[int]($_.WorkingSet64/1MB)}},MainWindowTitle | Format-Table -AutoSize | Out-String -Width 160; "
    "$t=(Get-Date).AddHours(-6); "
    "Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=$t} -ErrorAction SilentlyContinue | "
    "Where-Object { $_.Message -match 'MichelVoice' -and ($_.Id -eq 1000 -or $_.Id -eq 1001) } | "
    "Select-Object -First 6 TimeCreated,Id,@{n='Sig';e={($_.Message -split \"`n\" | Select-String 'P4:|오류 있는 모듈 이름|오류 있는 응용 프로그램 이름').Line -join ' | '}} | "
    "Format-Table -AutoSize | Out-String -Width 200"
)
p = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, text=True, encoding="cp949", errors="replace",
                   creationflags=0x08000000)
print("지금:", time.strftime("%m-%d %H:%M:%S"))
print((p.stdout or "").strip()[:2500] or "(출력 없음)")
print((p.stderr or "").strip()[:300])
