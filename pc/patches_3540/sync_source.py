# -*- coding: utf-8 -*-
"""D:/Ai_Model/MichelVoice_Portable/source 최신화 — 실행 소스 + 빌드 배치 + 의존성 목록.

원칙: 삭제 없음(복사·덮어쓰기만). 백업 꼬리(.bak_*·.pre_restore_*·.patched_*)와
__pycache__ 는 사본에서 제외해 목록을 깨끗하게 유지한다.
"""
import json
import os
import shutil
import subprocess
import time

BUILD = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech"
DST = r"D:/Ai_Model/MichelVoice_Portable/source"
PY = os.path.join(BUILD, ".venv", "Scripts", "python.exe")

IGN = shutil.ignore_patterns("__pycache__", "*.pyc", "*.bak_*", "*.pre_restore_*",
                             "*.patched_*", ".venv", "logs")

rep = {}

# 1) 디렉터리 트리
for name in ("core", "src", "assets"):
    s, d = os.path.join(BUILD, name), os.path.join(DST, name)
    if os.path.isdir(s):
        shutil.copytree(s, d, dirs_exist_ok=True, ignore=IGN)
        rep[name] = sum(len(f) for _, _, f in os.walk(d))

s, d = os.path.join(BUILD, "overlay", "app"), os.path.join(DST, "overlay", "app")
shutil.copytree(s, d, dirs_exist_ok=True, ignore=IGN)
rep["overlay/app"] = sum(len(f) for _, _, f in os.walk(d))

# 2) 단일 파일
for f in ("michel_voice.py", "music_client.py", "build_light5.bat", "_assemble_portable.py"):
    s = os.path.join(BUILD, f)
    if os.path.isfile(s):
        shutil.copy2(s, os.path.join(DST, f))
        rep[f] = os.path.getsize(s)

# 3) 의존성 목록
try:
    r = subprocess.run([PY, "-m", "pip", "freeze"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180,
                       creationflags=0x08000000)
    pkgs = [l for l in (r.stdout or "").splitlines() if l.strip() and not l.startswith("#")]
    hdr = ("# MichelVoice 포터블 재빌드용 패키지 목록 (빌드 venv 에서 pip freeze)\n"
           "# 생성 %s · Python 3.12 (uv cpython-3.12-windows-x86_64-none)\n"
           "# torch 는 CPU 휠 사용 — STT/TTS 는 원격(2080ti)이라 GPU 불필요\n\n"
           % time.strftime("%Y-%m-%d %H:%M"))
    open(os.path.join(DST, "requirements_build.txt"), "w", encoding="utf-8").write(hdr + "\n".join(pkgs) + "\n")
    rep["requirements_build.txt"] = len(pkgs)
except Exception as exc:
    rep["requirements_error"] = repr(exc)

# 4) README_SOURCE.txt
readme = """MichelVoice — 소스 사본
========================================
갱신 {stamp} · 3540 (Windows 11)

이 폴더는 **참고/백업용 사본**입니다. 실행은 상위 폴더(MichelVoice_Portable)의
MichelVoice.exe 하나로 하며, 화면·기능 모듈은 overlay\\app·core\\src 를 실행 시점에 읽습니다.
(그래서 overlay\\app 의 .py 수정은 재빌드 없이 다음 실행부터 반영됩니다. 진입점 michel_voice.py
와 exe 안에 든 모듈은 재빌드가 필요합니다.)

구성
  michel_voice.py        진입점(얇은 런처). 모드: 기본=오버레이, --music-client, --reader,
                         --engine-launcher, local|realtime|serve(엔진 본체)
  music_client.py        음악 재생기 — exe 안에 모듈로 포함됨(--music-client 로 재실행)
  overlay\\app\\           화면·기능 모듈 (voice_overlay, meeting, translate, reader, ui_icon 등)
  core\\                  음성 엔진 런처·설정 (run_voice, voice_config, asr_server)
  src\\                   speech_to_speech 라이브러리 소스
  assets\\                아이콘
  build_light5.bat       PyInstaller 빌드 (build_l\\dist 로)
  _assemble_portable.py  빌드 결과를 MichelVoice_Portable 로 조립
  requirements_build.txt 빌드 venv 의 pip freeze

2026-12-05 적용된 수정
  1) michel_voice.py — 단일 인스턴스 가드(Global\\MichelVoice_3540 뮤텍스).
     기본 오버레이 모드에만 걸고, 같은 exe 가 띄우는 자식 모드(--music-client·--reader·
     --engine-launcher·local)는 통과한다. 중복이면 로그 한 줄 남기고 조용히 종료.
     이전 인스턴스 종료를 최대 30초 기다린다(재시작 시 두 개가 뜨지 않게).
  2) music_client.py — exe 안 모듈로 통합(MICHEL_ROOT 로 logs/ 위치를 exe 폴더로 고정).
     외부 music_client.py 없이 동작한다.
  3) voice_overlay.py — pycaw COM MTA 초기화, CoUninitialize 제거(회의 버튼 크래시)
  4) voice_overlay.py — subprocess 전부 CREATE_NO_WINDOW(콘솔 깜빡임 제거)
  5) translate.py — ASR language=auto + hint, 감지 언어로 방향 판정
  6) translate_ui.py / meeting_ui.py — 시작 버튼 영구 비활성 버그, 작업표시줄 아이콘
  7) ui_icon.py — 아이콘·앱 ID 헬퍼

exe 재빌드가 필요할 때
  빌드 트리: D:\\Ai_Model\\_cleanup_20261204\\SpeechToSpeech
    build_light5.bat  →  build_l\\dist\\MichelVoice
    _assemble_portable.py  →  MichelVoice_Portable 로 복사
  주의: MichelVoice.exe 가 실행 중이면 덮어쓰기가 실패한다(먼저 종료).
        PyInstaller 창은 숨기지 말고 콘솔로 두면 진행률이 보인다.

의존성 (venv 사본은 넣지 않음)
  requirements_build.txt  ← 빌드 venv pip freeze ({npkg}개)
  Python 3.12 (uv cpython-3.12-windows-x86_64-none) · PyInstaller 6.22.3
  복원:  python -m venv .venv  →  pip install -r requirements_build.txt
""".replace("{stamp}", time.strftime("%Y-%m-%d %H:%M")).replace("{npkg}", str(rep.get("requirements_build.txt", "?")))

with open(os.path.join(DST, "README_SOURCE.txt"), "w", encoding="utf-8-sig", newline="\r\n") as fh:
    fh.write(readme)

print(json.dumps(rep, ensure_ascii=False, indent=1))
print("README bytes:", os.path.getsize(os.path.join(DST, "README_SOURCE.txt")))
