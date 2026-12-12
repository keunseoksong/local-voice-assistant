# -*- coding: utf-8 -*-
"""build_exe.bat 경로 정비 — 빌드 venv 가 H:로 옮겨져 python\\ 이 없다.

1) python\\Scripts\\python.exe  ->  "H:\\AI_Models\\TTS_STT_Server_backup\\BUILD TOOL\\python\\Scripts\\python.exe"
2) build\\work 미리 생성(지운 상태에서 빌드하면 warn-*.txt FileNotFoundError 로 죽는 이력)
"""
import shutil
import time

P = r"D:/TTS_STT_Server/source/build_exe.bat"
src = open(P, "rb").read().decode("cp949", "replace")

A1 = r"python\Scripts\python.exe -m PyInstaller"
R1 = '"H:\\AI_Models\\TTS_STT_Server_backup\\BUILD TOOL\\python\\Scripts\\python.exe" -m PyInstaller'
assert src.count(A1) == 1, "앵커1=%d" % src.count(A1)

A2 = "if not exist build mkdir build"
R2 = "if not exist build mkdir build\r\nif not exist build\\work mkdir build\\work"
assert src.count(A2) == 1, "앵커2=%d" % src.count(A2)

bak = P + ".bak_venvpath_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, bak)

new = src.replace(A1, R1, 1).replace(A2, R2, 1)
open(P, "wb").write(new.encode("cp949", "replace"))
print("bak=", bak)
print("--- 변경 후 PyInstaller 줄 ---")
for line in new.splitlines():
    if "PyInstaller" in line or "build\\work" in line:
        print(line[:160])
