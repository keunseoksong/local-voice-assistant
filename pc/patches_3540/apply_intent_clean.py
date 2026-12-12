import json
import pathlib
import shutil
import time

p = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod_Portable\wire-pod\chipper\intent-data\ko-KR.json")
d = json.loads(p.read_text(encoding="utf-8", errors="replace"))
shutil.copy2(p, p.with_name(p.stem + ".json.bak_clean_" + time.strftime("%Y%m%d_%H%M%S")))

removed = []
for e in d:
    if not isinstance(e, dict):
        continue
    kp = e.get("keyphrases") or []
    keep = []
    for k in kp:
        if len(str(k).strip()) <= 3:
            removed.append((e.get("name"), k))
        else:
            keep.append(k)
    e["keyphrases"] = keep

p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
print("제거", len(removed), "개 (총", sum(len(e.get("keyphrases") or []) for e in d), "개 남음)")
print("'이리와' 남음:", "이리와" in p.read_text(encoding="utf-8", errors="replace"))
print("제거 예시:", removed[:8])
# 빈 keyphrase intent 수
empty = [e.get("name") for e in d if isinstance(e, dict) and not (e.get("keyphrases") or [])]
print("keyphrase 0개가 된 intent:", len(empty))
