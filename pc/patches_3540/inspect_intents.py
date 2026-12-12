import json
import pathlib

p = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod_Portable\wire-pod\chipper\intent-data\ko-KR.json")
d = json.loads(p.read_text(encoding="utf-8", errors="replace"))
print("type:", type(d).__name__, "len:", len(d))
print("첫 항목:", json.dumps(d[0], ensure_ascii=False)[:300])

total = 0
short = []
for e in d:
    if not isinstance(e, dict):
        continue
    kp = e.get("keyphrases") or []
    total += len(kp)
    for k in kp:
        if len(str(k).strip()) <= 3:
            short.append((e.get("name"), k))
print("keyphrase 총:", total, "| 3자 이하:", len(short))
print("예시:", short[:10])
