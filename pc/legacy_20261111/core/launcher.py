# -*- coding: utf-8 -*-
"""얇은 런처: 같은 폴더의 overlay\\source\\voice_overlay.py 를 실행한다.

이렇게 하면 앱 로직을 소스에서 고쳐도 exe 재빌드가 필요 없다.
"""
import os
import runpy
import sys

ROOT = os.path.dirname(os.path.abspath(sys.executable))
SRC = os.path.join(ROOT, "overlay", "source", "voice_overlay.py")

if not os.path.exists(SRC):
    import ctypes
    ctypes.windll.user32.MessageBoxW(
        0, f"voice_overlay.py 를 찾을 수 없습니다.\n{SRC}", "Mitchell Voice", 0x10)
    raise SystemExit(1)

sys.path.insert(0, os.path.dirname(SRC))
sys.argv = [SRC] + sys.argv[1:]
runpy.run_path(SRC, run_name="__main__")
