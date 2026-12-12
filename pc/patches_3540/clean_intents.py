import json
import pathlib
import shutil
import time

p = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod_Portable\wire-pod\chipper\intent-data\ko-KR.json")
raw = p.read_text(encoding="utf-8", errors="replace")
d = json.loads(raw)
print("top keys:", list(d.keys()) if isinstance(d, dict) else type(d))

ents = d.get("variables") if isinstance(d, dict) else None
print("variables type:", type(ents).__name__, "len:", len(ents) if hasattr(ents, "__len__") else "-")
if isinstance(ents, list) and ents:
    print("첫 항목 keys:", list(ents[0].keys())[:8])
    print("첫 항목 name:", ents[0].get("name"))

short = []
total = 0
for e in (ents or []):
    kp = e.get("keyphrases") or []
    total += len(kp)
    for k in kp:
        if len(str(k).strip()) <= 3:
            short.append((e.get("name"), k))
print("keyphrase 총:", total, "| 3자 이하:", len(short))
from collections import Counter
c = Counter(n for n, _ in short)
print("영향 intent 상위:", c.most_common(10))
print("예시:", short[:12])

# 백업 후 3자 이하 keyphrase 제거
shutil.copy2(p, p.with_name(p.stem + ".json.bak_" + time.strftime("%Y%m%d_%H%M%S")))
removed = 0
for e in (ents or []):
    kp = e.get("keyphrases") or []
    keep = [k for k in kp if len(str(k).strip()) > 3]
    removed += len(kp) - len(keep)
    e["keyphrases"] = keep
p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
print("제거:", removed, "| 새 크기:", p.stat().st_size)
print("'이리와' 남아있나:", "이리와" in p.read_text(encoding="utf-8", errors="replace"))
