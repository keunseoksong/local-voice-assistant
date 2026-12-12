# -*- coding: utf-8 -*-
"""3540 MichelVoice_Portable 정리 + source 최신화.

정리(휴지통): __pycache__, *.patched_*, *.pre_restore_*, 같은 stem 의 오래된 .bak_*(최신 1개만 유지)
유지: exe · _internal · core · src · overlay · assets · models · library · meetings · translate · logs · source
최신화: source\ 를 실행본과 동일하게 동기화 + requirements_build.txt 재생성 + README_SOURCE 갱신
"""
import hashlib
import json
import os
import shutil
import subprocess
import time

ROOT = r"D:/Ai_Model/MichelVoice_Portable"
SRC = os.path.join(ROOT, "source")
BUILD = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech"
PY = os.path.join(BUILD, ".venv", "Scripts", "python.exe")
NO_WIN = 0x08000000


def recycle(path):
    p = path.replace("'", "''")
    if os.path.isdir(path):
        ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
              "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('%s','OnlyErrorDialogs','SendToRecycleBin')" % p)
    else:
        ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
              "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('%s','OnlyErrorDialogs','SendToRecycleBin')" % p)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, text=True, creationflags=NO_WIN, timeout=180)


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


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


rep = {"recycled": [], "kept": [], "source_sync": {}, "errors": []}
before = round(dsize(ROOT) / 1048576, 1)

# ---------- 1) __pycache__ ----------
for dp, dn, fn in os.walk(ROOT):
    if "_internal" in dp:
        continue
    for d in list(dn):
        if d == "__pycache__":
            full = os.path.join(dp, d)
            recycle(full)
            dn.remove(d)
            rep["recycled"].append(full.replace(ROOT, "."))

# ---------- 2) patched / pre_restore ----------
for dp, dn, fn in os.walk(ROOT):
    if "_internal" in dp:
        continue
    for f in fn:
        if ".patched_" in f or ".pre_restore_" in f:
            full = os.path.join(dp, f)
            recycle(full)
            time.sleep(0.3)
            rep["recycled"].append(full.replace(ROOT, ".") + ("" if not os.path.exists(full) else " (남음!)"))

# ---------- 3) 오래된 .bak_* 정리(같은 stem 최신 1개 유지) ----------
stems = {}
for dp, dn, fn in os.walk(ROOT):
    if "_internal" in dp:
        continue
    for f in fn:
        if ".bak" in f:
            p = os.path.join(dp, f)
            key = (dp, f.split(".bak")[0])
            stems.setdefault(key, []).append(p)
for key, items in stems.items():
    items.sort(key=lambda q: os.path.getmtime(q), reverse=True)
    rep["kept"].append(items[0].replace(ROOT, "."))
    for old in items[1:]:
        recycle(old)
        time.sleep(0.3)
        rep["recycled"].append(old.replace(ROOT, ".") + ("" if not os.path.exists(old) else " (남음!)"))

# ---------- 4) source 동기화 ----------
IGN = shutil.ignore_patterns("__pycache__", "*.pyc", "*.bak*", "*.patched_*", "*.pre_restore_*", ".venv")
for name in ("core", "src", "assets"):
    s, d = os.path.join(ROOT, name), os.path.join(SRC, name)
    if os.path.isdir(s):
        shutil.copytree(s, d, dirs_exist_ok=True, ignore=IGN)
        rep["source_sync"][name] = sum(len(f) for _, _, f in os.walk(d))

s, d = os.path.join(ROOT, "overlay", "app"), os.path.join(SRC, "overlay", "app")
shutil.copytree(s, d, dirs_exist_ok=True, ignore=IGN)
rep["source_sync"]["overlay/app"] = sum(len(f) for _, _, f in os.walk(d))

for f in ("michel_voice.py", "music_client.py", "build_light5.bat", "_assemble_portable.py"):
    s = os.path.join(ROOT, f)
    if os.path.isfile(s):
        shutil.copy2(s, os.path.join(SRC, f))
        rep["source_sync"][f] = os.path.getsize(s)

# ---------- 5) requirements_build.txt 재생성 ----------
try:
    r = subprocess.run([PY, "-m", "pip", "freeze"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300, creationflags=NO_WIN)
    pkgs = [l for l in (r.stdout or "").splitlines() if l.strip() and not l.startswith("#")]
    if pkgs:
        out = os.path.join(SRC, "requirements_build.txt")
        if os.path.isfile(out):
            shutil.copy2(out, out + ".bak_" + time.strftime("%Y%m%d_%H%M%S"))
        hdr = ("# MichelVoice 포터블 재빌드용 패키지 목록 (빌드 venv pip freeze)\n"
               "# 생성 %s · Python 3.12 (uv cpython-3.12-windows-x86_64-none)\n"
               "# torch 는 CPU 휠 — STT/TTS 는 원격(2080ti)이라 GPU 불필요\n\n"
               % time.strftime("%Y-%m-%d %H:%M"))
        open(out, "w", encoding="utf-8").write(hdr + "\n".join(pkgs) + "\n")
        rep["requirements"] = len(pkgs)
except Exception as exc:
    rep["errors"].append("requirements: %r" % (exc,))

# ---------- 6) README_SOURCE 갱신(수정 이력 추가) ----------
try:
    rp = os.path.join(SRC, "README_SOURCE.txt")
    t = open(rp, "r", encoding="utf-8-sig", errors="replace").read()
    add = (
        "\n2026-12-05 추가 (barge-in 즉시 중단)\n"
        "  8) src\\speech_to_speech\\api\\openai_realtime\\audio_client.py — 재생 프록시 등록 시\n"
        "     local_speak.start_speak_server(None) 호출. --tts openai 모드에서도 8776 /control 이 열린다\n"
        "     (이전에는 로컬 TTS 핸들러가 없어 서버가 안 떠서, 오버레이의 중단 명령이 조용히 실패).\n"
        "  9) overlay\\app\\voice_overlay.py (TextSpeaker.feed) — 의미 글자 2개 미만 조각은 다음 조각과 병합.\n"
        "     1~2글자 파편이 8~10초 헛소리 오디오로 나오던 문제.\n"
        "  ※ 같은 수정이 빌드 트리(D:\\Ai_Model\\_cleanup_20261204\\SpeechToSpeech)의 src·overlay 사본에도 들어 있다.\n"
        "    (exe 재빌드 시 포터블로 복사되므로 두 곳을 같이 유지해야 한다)\n"
    )
    if "2026-12-05 추가 (barge-in 즉시 중단)" not in t:
        with open(rp, "w", encoding="utf-8-sig", newline="\r\n") as fh:
            fh.write(t.rstrip() + "\n" + add)
        rep["readme"] = "updated"
    else:
        rep["readme"] = "already"
except Exception as exc:
    rep["errors"].append("readme: %r" % (exc,))

# ---------- 7) 검증: 실행본 vs source 해시 ----------
pairs = [
    ("src/speech_to_speech/api/openai_realtime/audio_client.py",),
    ("overlay/app/voice_overlay.py",),
    ("core/run_voice.py",),
    ("michel_voice.py",),
    ("music_client.py",),
]
for (rel,) in pairs:
    a, b = os.path.join(ROOT, rel), os.path.join(SRC, rel)
    rep.setdefault("verify", {})[rel] = (md5(a) == md5(b)) if os.path.exists(a) and os.path.exists(b) else None

rep["size_MB_before"] = before
rep["size_MB_after"] = round(dsize(ROOT) / 1048576, 1)
print(json.dumps(rep, ensure_ascii=False, indent=1))
