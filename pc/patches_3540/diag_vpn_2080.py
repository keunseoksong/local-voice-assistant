# -*- coding: utf-8 -*-
"""3540 → 2080ti 연결/VPN 라우팅 진단."""
import json
import os
import socket
import subprocess

MP = "D:/Ai_Model/MichelVoice_Portable"


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="cp949",
                           errors="replace", timeout=timeout, creationflags=0x08000000)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"ERR {type(e).__name__}: {e}"


def tcp(host, port, timeout=3.0):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    finally:
        try:
            s.close()
        except Exception:
            pass


# 1) 앱 설정이 보는 서버 주소
cfg = os.path.join(MP, "core", "voice_config.json")
if os.path.exists(cfg):
    try:
        d = json.load(open(cfg, encoding="utf-8-sig"))
        print("== voice_config 키:", list(d)[:12])
        for k, v in d.items():
            if isinstance(v, str) and ("http" in v or "100." in v or ":" in str(v)) and len(str(v)) < 120:
                print(f"   {k} = {v}")
    except Exception as e:
        print("config 읽기 실패", e)

# 2) TCP 연결 테스트
print("== TCP ==")
for host, port, name in (("<GPU2080>", 8791, "TTS(2080)"),
                         ("<GPU2080>", 8792, "STT(2080)"),
                         ("<BC250>", 8778, "bridge(bc-250)"),
                         ("<BC250>", 5001, "kobold(bc-250)")):
    r = tcp(host, port)
    print(f"   {name:16} {host}:{port} → {'OK' if r is True else r}")

# 3) tailscale 상태
print("== tailscale ==")
out = run(["tailscale", "status"])
print("\n".join(out.splitlines()[:8]) or "(출력 없음)")

# 4) 100.x 라우트
print("== 100.x 라우트 ==")
ps = ("Get-NetRoute -ErrorAction SilentlyContinue | Where-Object { $_.DestinationPrefix -like '100.*' -or "
      "$_.DestinationPrefix -like '0.0.0.0*' } | Select-Object DestinationPrefix,NextHop,InterfaceAlias,"
      "@{n='Metric';e={$_.RouteMetric}} | Sort-Object DestinationPrefix | Format-Table -AutoSize | Out-String -Width 120")
print(run(["powershell", "-NoProfile", "-Command", ps])[:1500])

# 5) 어댑터 목록 (VPN/Tailscale)
print("== 어댑터 ==")
ps2 = ("Get-NetAdapter | Select-Object Name,Status,InterfaceDescription,LinkSpeed | "
       "Format-Table -AutoSize | Out-String -Width 120")
print(run(["powershell", "-NoProfile", "-Command", ps2])[:1200])
