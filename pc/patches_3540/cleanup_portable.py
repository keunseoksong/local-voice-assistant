import json
import pathlib
import shutil
import time

ROOT = pathlib.Path(r"D:\Ai_Model\MichelVoice_Portable")
DEST = ROOT / "_cleanup_20261204"
DEST.mkdir(exist_ok=True)

moved = []
errors = []

# 1) 백업 파일(*.bak*) — 실행에 쓰이지 않음
for p in list(ROOT.rglob("*.bak*")):
    if not p.is_file() or DEST in p.parents:
        continue
    rel = p.relative_to(ROOT)
    target = DEST / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(p), str(target))
        moved.append((str(rel), p.stat().st_size if p.exists() else target.stat().st_size))
    except Exception as exc:
        errors.append(f"{rel}: {exc}")

# 2) __pycache__ — 다음 실행 때 자동 재생성
pyc = [d for d in ROOT.rglob("__pycache__") if d.is_dir() and DEST not in d.parents]
for d in pyc:
    rel = d.relative_to(ROOT)
    target = DEST / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(d), str(target))
        moved.append((str(rel) + "/", 0))
    except Exception as exc:
        errors.append(f"{rel}: {exc}")

total = sum(s for _, s in moved)
manifest = {
    "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    "root": str(ROOT),
    "moved_count": len(moved),
    "moved_mb": round(total / 1048576, 2),
    "pycache_dirs": len(pyc),
    "errors": errors,
    "items": [m for m, _ in moved],
}
(DEST / "_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

print("MOVED", len(moved), "items,", round(total / 1048576, 2), "MB")
print("PYCACHE dirs:", len(pyc))
print("ERRORS:", errors[:5] if errors else "none")
print("DEST:", DEST)
