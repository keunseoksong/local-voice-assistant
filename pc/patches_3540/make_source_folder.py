import json
import pathlib
import shutil

ROOT = pathlib.Path(r"D:\Ai_Model\MichelVoice_Portable")
SRC = ROOT / "source"
SRC.mkdir(exist_ok=True)

IGN = shutil.ignore_patterns("__pycache__", "*.pyc", "*.log")

plan = [
    (ROOT / "overlay" / "source", SRC / "overlay" / "source"),
    (ROOT / "core", SRC / "core"),
    (ROOT / "src", SRC / "src"),
    (ROOT / "assets", SRC / "assets"),
]
res = {}
for s, d in plan:
    if not s.exists():
        res[s.name] = "missing"
        continue
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(s, d, ignore=IGN)
    res[str(s.relative_to(ROOT))] = sum(1 for f in d.rglob("*") if f.is_file())

mc = ROOT / "music_client.py"
if mc.exists():
    shutil.copy2(mc, SRC / "music_client.py")
    res["music_client.py"] = 1

README = """MichelVoice — 소스 사본
========================================
2026-12-05 복사. 이 폴더는 **참고/백업용 사본**입니다.
실행본은 상위 폴더(MichelVoice_Portable)의 overlay\\source·core·src·music_client.py 이며,
MichelVoice.exe 가 그 .py 들을 직접 읽어 동작합니다(재빌드 없이 소스 수정 반영).

구성
  overlay\\source\\   화면·기능 모듈 (voice_overlay, meeting, translate, reader, ui_icon 등)
  core\\             음성 엔진 런처·설정 (run_voice, voice_config 등)
  src\\              speech_to_speech 라이브러리 소스
  assets\\           아이콘
  music_client.py   음악 재생 클라이언트

2026-12-05 적용된 수정 (실행본에 반영됨)
  1) voice_overlay.py — pycaw COM 을 MTA 로 초기화, CoUninitialize 제거(회의 버튼 크래시 해결)
  2) voice_overlay.py — external_running() 등 subprocess 전부 CREATE_NO_WINDOW (콘솔 깜빡임 제거)
  3) translate.py — ASR 에 language=auto + hint=<드롭다운 언어>, 감지 언어로 방향 판정
  4) translate_ui.py / meeting_ui.py — idle 상태에서 시작 버튼이 영구 비활성 되던 버그 수정
  5) translate_ui.py / meeting_ui.py — setWindowIcon + AppUserModelID (작업표시줄 아이콘)
  6) ui_icon.py — 신규 (아이콘·앱 ID 헬퍼)

exe 재빌드가 필요할 때
  소스 트리: D:\\Ai_Model\\_cleanup_20261204\\SpeechToSpeech (정리 폴더로 이동됨)
  그 폴더의 .venv(py3.12) + build_light5.bat + _assemble_portable.py 사용.
"""
(SRC / "README_SOURCE.txt").write_bytes(README.encode("utf-8-sig"))

print(json.dumps(res, ensure_ascii=False, indent=1))
tot = sum(f.stat().st_size for f in SRC.rglob("*") if f.is_file())
print("source 총:", round(tot / 1048576, 2), "MB /", sum(1 for f in SRC.rglob("*") if f.is_file()), "files")
