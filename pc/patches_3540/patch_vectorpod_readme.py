# -*- coding: utf-8 -*-
"""VectorPod README.txt — chipper.exe 이름 통일 반영(예외 2개 -> 1개)."""
import shutil
import time

PATH = r"D:/Ai_Model/Vector_Wire_pod_Portable/README.txt"
raw = open(PATH, "rb").read()
CRLF = b"\r\n" in raw
src = raw.decode("utf-8-sig")
if CRLF:
    src = src.replace("\r\n", "\n")

REPL = [
    ("4. VPN 예외 등록 (프로그램 단위) — 2개",
     "4. VPN 예외 등록 (프로그램 단위) — 1개"),
    ("     <이 폴더>\\VectorPod.exe\n     <이 폴더>\\wire-pod\\chipper\\chipper.exe\n",
     "     <이 폴더>\\VectorPod.exe\n     (chipper 도 같은 이름 VectorPod.exe 로 뜹니다 — 경로는 wire-pod\\chipper\\)\n"),
    ("   예: D:\\Ai_Model\\Vector_Wire_pod_Portable\\VectorPod.exe\n"
     "       D:\\Ai_Model\\Vector_Wire_pod_Portable\\wire-pod\\chipper\\chipper.exe\n",
     "   예: D:\\Ai_Model\\Vector_Wire_pod_Portable\\VectorPod.exe\n"),
    ("   wire-pod\\chipper\\     chipper.exe + DLL + webroot + intent-data + jdocs + apiConfig.json",
     "   wire-pod\\chipper\\     VectorPod.exe + DLL + webroot + intent-data + jdocs + apiConfig.json"),
]

for a, _ in REPL:
    c = src.count(a)
    assert c == 1, "앵커 개수=%d : %r" % (c, a[:50])

bak = PATH + ".bak_dedupe_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(PATH, bak)

new = src
for a, r in REPL:
    new = new.replace(a, r, 1)

print("남은 chipper.exe 언급:", new.count("chipper.exe"))
out = new.replace("\n", "\r\n") if CRLF else new
open(PATH, "wb").write(b"\xef\xbb\xbf" + out.encode("utf-8"))
print("bak=", bak, "bytes:", len(raw), "->", len(out.encode("utf-8")) + 3)
