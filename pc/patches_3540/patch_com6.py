# -*- coding: utf-8 -*-
"""comtypes 를 import 하는 모든 지점 바로 뒤에서 _patch_com_del() 즉시 호출."""
import py_compile
import re
import shutil
import time

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

MARK = "# com-patch: import 직후 즉시 무력화"

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if MARK in t:
        print("이미:", p.split("/")[-3])
        continue
    shutil.copy2(p, p + ".bak_com6_" + time.strftime("%Y%m%d_%H%M%S"))
    out = []
    n_ins = 0
    for line in t.splitlines():
        out.append(line)
        s = line.strip()
        if s == "import comtypes" or s.startswith("import comtypes as"):
            indent = line[:len(line) - len(line.lstrip())]
            out.append(indent + MARK)
            out.append(indent + "try:")
            out.append(indent + "    _patch_com_del()")
            out.append(indent + "except Exception:")
            out.append(indent + "    pass")
            n_ins += 1
    t2 = "\n".join(out) + ("\n" if t.endswith("\n") else "")
    open(p, "w", encoding="utf-8", newline="").write(t2)
    py_compile.compile(p, doraise=True)
    print(f"적용 OK: {p.split('/')[-3]} | 삽입 {n_ins}곳")
