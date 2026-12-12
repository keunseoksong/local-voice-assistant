# -*- coding: utf-8 -*-
"""뮤텍스 이름 수정: r"Global\\MichelVoice_3540" -> r"Global\MichelVoice_3540"."""
import shutil
import time
import py_compile

PATH = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/michel_voice.py"
src = open(PATH, "r", encoding="utf-8").read()

BAD = 'r"Global\\\\MichelVoice_3540"'      # 파일 안에 백슬래시 2개
GOOD = 'r"Global\\MichelVoice_3540"'       # 백슬래시 1개
print("발견:", src.count(BAD))
assert src.count(BAD) == 1

bak = PATH + ".bak_mtxname_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(PATH, bak)
new = src.replace(BAD, GOOD, 1)
open(PATH, "w", encoding="utf-8", newline="").write(new)
py_compile.compile(PATH, doraise=True)

line = [l for l in new.splitlines() if "CreateMutexW" in l][0]
print("수정 후:", line.strip())
print("bak=", bak, "compile OK")
