import json
import pathlib
import shutil
import time

SRC = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod_Portable")
DST = pathlib.Path(r"D:\Ai_Model\_cleanup_20261204\Vector_Wire_pod_Portable")
DST.mkdir(parents=True, exist_ok=True)

moved, errors = [], []
KEEP_LOGS = {"chipper.log"}   # 실행 중인 로그는 남긴다


def move(p: pathlib.Path):
    rel = p.relative_to(SRC)
    if "_cleanup" in str(rel).lower():
        return
    target = DST / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        size = p.stat().st_size
        shutil.move(str(p), str(target))
        moved.append((str(rel), size))
    except Exception as exc:
        errors.append(f"{rel}: {exc}")


# 1) 백업 파일
for p in list(SRC.rglob("*")):
    if p.is_file() and (".bak_" in p.name.lower() or p.name.lower().endswith(".bak")):
        move(p)

# 2) 빌드 로그·임시 러너
for p in list(SRC.rglob("*")):
    if not p.is_file():
        continue
    n = p.name.lower()
    if n.endswith(".log") and p.name not in KEEP_LOGS:
        move(p)
    elif p.parent == SRC / "source" and (n.startswith("rb") or n.startswith("run_") or n.startswith("build")) and n.endswith(".py"):
        move(p)

# 3) _old 폴더 통째로
old = SRC / "source" / "tray" / "_old"
if old.is_dir():
    target = DST / "source" / "tray" / "_old"
    try:
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(old), str(target))
        moved.append(("source/tray/_old/", sum(f.stat().st_size for f in target.rglob('*') if f.is_file())))
    except Exception as exc:
        errors.append(f"_old: {exc}")

total = sum(s for _, s in moved)
manifest = {
    "when": time.strftime("%Y-%m-%d %H:%M:%S"),
    "source": str(SRC),
    "count": len(moved),
    "mb": round(total / 1048576, 1),
    "errors": errors,
    "items": [m for m, _ in moved],
}
(DST / "_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
print("이동", len(moved), "개 /", round(total / 1048576, 1), "MB | 오류", len(errors))
if errors:
    print(errors[:3])
print("--- 남은 구조 ---")
for p in sorted(SRC.iterdir()):
    if p.is_dir():
        n = sum(1 for q in p.rglob("*") if q.is_file())
        print(f"  D {p.name:16} {n} files")
    else:
        print(f"  F {p.name:16} {round(p.stat().st_size/1048576,2)} MB")
