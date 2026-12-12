# 3540 포터블 조립 — build_p\dist\MichelVoice 를 D:\Ai_Model\MichelVoice_Portable 로
import json
import pathlib
import shutil

SRC = pathlib.Path(r"D:\Ai_Model\SpeechToSpeech")
DST = pathlib.Path(r"D:\Ai_Model\MichelVoice_Portable")
DIST = SRC / "build_p" / "dist" / "MichelVoice"

out = {"dist_exists": DIST.exists()}
if not DIST.exists():
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit

DST.mkdir(parents=True, exist_ok=True)

# 1) exe + _internal
exe = DIST / "MichelVoice.exe"
if exe.exists():
    shutil.copy2(exe, DST / "MichelVoice.exe")
internal = DIST / "_internal"
if internal.is_dir():
    shutil.copytree(internal, DST / "_internal", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

# 2) 소스 폴더 (venv·로그·백업 제외)
IGN = shutil.ignore_patterns("__pycache__", "*.pyc", ".venv", "backup", "logs",
                             "meetings", "library", "*.tmp")
for name in ("core", "src", "assets", "translate"):
    p = SRC / name
    if p.exists():
        shutil.copytree(p, DST / name, dirs_exist_ok=True, ignore=IGN)
if (SRC / "overlay" / "source").exists():
    shutil.copytree(SRC / "overlay" / "source", DST / "overlay" / "source",
                    dirs_exist_ok=True, ignore=IGN)
for f in ("music_client.py",):
    if (SRC / f).exists():
        shutil.copy2(SRC / f, DST / f)

# 3) 결과 집계
def stat(p):
    if not p.exists():
        return {"exists": False}
    if p.is_dir():
        files = [x for x in p.rglob("*") if x.is_file()]
        return {"exists": True, "files": len(files),
                "MB": round(sum(x.stat().st_size for x in files) / 1048576, 1)}
    return {"exists": True, "MB": round(p.stat().st_size / 1048576, 2)}

out["portable"] = {n: stat(DST / n) for n in
                   ("MichelVoice.exe", "_internal", "core", "src", "assets",
                    "overlay", "music_client.py")}
out["root"] = str(DST)
print(json.dumps(out, ensure_ascii=False, indent=1))
