# -*- coding: utf-8 -*-
"""2080ti D:\\TTS_STT_Server 정리 + source 최신화.

정리(휴지통): build\\ (PyInstaller dist/work/spec — 재빌드 시 자동 재생성), source\\__pycache__
              같은 대상의 오래된 .bak_* (같은 stem 의 최신 1개만 남김)
유지: VoiceServer.exe · _internal · models · logs · bin(ffmpeg) · source · tray_icon.ico · voice_server.json
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time

HOME = r"D:/TTS_STT_Server"
SRC = os.path.join(HOME, "source")
PY = r"H:\AI_Models\TTS_STT_Server_backup\BUILD TOOL\python\Scripts\python.exe"


def recycle(path):
    """휴지통으로 보낸다(복원 가능)."""
    p = path.replace("'", "''")
    if os.path.isdir(path):
        ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
              "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('%s','OnlyErrorDialogs','SendToRecycleBin')" % p)
    else:
        ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
              "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('%s','OnlyErrorDialogs','SendToRecycleBin')" % p)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, text=True, creationflags=0x08000000, timeout=180)


def dsize(p):
    if os.path.isfile(p):
        return os.path.getsize(p)
    t = 0
    for dp, dn, fn in os.walk(p):
        for f in fn:
            try:
                t += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return t


rep = {"recycled": [], "kept_backups": [], "errors": []}

# 1) build\  (dist/work/spec)
b = os.path.join(HOME, "build")
if os.path.isdir(b):
    mb = round(dsize(b) / 1048576, 1)
    recycle(b)
    time.sleep(1.5)
    rep["recycled"].append("build\\ (%s MB) exists=%s" % (mb, os.path.exists(b)))

# 2) __pycache__
for dp, dn, fn in os.walk(SRC):
    for d in list(dn):
        if d == "__pycache__":
            full = os.path.join(dp, d)
            recycle(full)
            dn.remove(d)
            rep["recycled"].append(full.replace(HOME, "."))

# 3) 오래된 .bak_* — 같은 stem 의 최신 1개만 유지
stems = {}
for f in os.listdir(SRC):
    p = os.path.join(SRC, f)
    if os.path.isfile(p) and ".bak_" in f:
        stem = f.split(".bak_")[0]
        stems.setdefault(stem, []).append(p)
for stem, items in stems.items():
    items.sort(key=lambda q: os.path.getmtime(q), reverse=True)
    keep = items[0]
    rep["kept_backups"].append(os.path.basename(keep))
    for old in items[1:]:
        recycle(old)
        time.sleep(0.4)
        rep["recycled"].append(os.path.basename(old) + (" (남음!)" if os.path.exists(old) else ""))

# 4) requirements_locked.txt 최신화 (빌드 venv 기준)
try:
    r = subprocess.run([PY, "-m", "pip", "freeze"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300,
                       creationflags=0x08000000)
    pkgs = [l for l in (r.stdout or "").splitlines() if l.strip() and not l.startswith("#")]
    out = os.path.join(SRC, "requirements_locked.txt")
    if pkgs:
        shutil.copy2(out, out + ".bak_" + time.strftime("%Y%m%d_%H%M%S"))
        hdr = ("# VoiceServer 재빌드용 잠금 목록 (빌드 venv pip freeze)\n"
               "# 생성 %s · Python 3.12.14 · PyInstaller 6.22.3 · torch 2.11.0+cu128\n\n"
               % time.strftime("%Y-%m-%d %H:%M"))
        open(out, "w", encoding="utf-8").write(hdr + "\n".join(pkgs) + "\n")
        rep["requirements"] = len(pkgs)
    else:
        rep["errors"].append("pip freeze 실패 rc=%s %s" % (r.returncode, (r.stderr or "")[:120]))
except Exception as exc:
    rep["errors"].append("requirements: %r" % (exc,))

# 5) source 최신 상태 요약
def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()

rep["source_files"] = {f: {"bytes": os.path.getsize(os.path.join(SRC, f)),
                           "mtime": time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(os.path.join(SRC, f)))),
                           "md5": md5(os.path.join(SRC, f))[:12]}
                       for f in ("voice_server.py", "tts_http_server.py", "stt_http_server.py",
                                 "build_exe.bat", "requirements_locked.txt")
                       if os.path.isfile(os.path.join(SRC, f))}
rep["home_size_MB"] = round(dsize(HOME) / 1048576, 1)
print(json.dumps(rep, ensure_ascii=False, indent=1))
