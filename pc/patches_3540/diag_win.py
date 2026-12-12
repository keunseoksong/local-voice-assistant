# -*- coding: utf-8 -*-
"""오버레이 창 존재 여부 + logs 폴더 최근 파일 확인."""
import os
import subprocess
import time

MP = "D:/Ai_Model/MichelVoice_Portable"
LG = os.path.join(MP, "logs")

out = os.path.join(LG, "_win.txt")
ps = ("Get-Process MichelVoice | Select-Object Id,MainWindowHandle,MainWindowTitle,"
      "StartTime,Responding | Format-Table -AutoSize | Out-String -Width 150")
r = subprocess.Popen(["powershell", "-NoProfile", "-Command",
                      "$ErrorActionPreference='SilentlyContinue'; " + ps],
                     stdout=open(out, "w", encoding="utf-8", errors="replace"),
                     stderr=subprocess.STDOUT, creationflags=0x08000000)
print("PS", r.pid)

print("=== logs 최근 12개 (mtime) ===")
items = []
for f in os.listdir(LG):
    p = os.path.join(LG, f)
    try:
        st = os.stat(p)
    except OSError:
        continue
    items.append((st.st_mtime, f, st.st_size))
for mt, f, sz in sorted(items, reverse=True)[:12]:
    print(f"  {time.strftime('%m-%d %H:%M:%S', time.localtime(mt))}  {sz:>8}B  {f}")
