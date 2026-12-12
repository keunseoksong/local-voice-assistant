# -*- coding: utf-8 -*-
"""_patch_com_del 에 '늦은 적용' 로그 추가 + 앱 재시작."""
import py_compile
import shutil
import time

MP = "D:/Ai_Model/MichelVoice_Portable"
TARGETS = [
    MP + "/overlay/app/voice_overlay.py",
    MP + "/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

OLD = '''    _COM_PATCH_STATE["n"] = n
    _COM_PATCH_STATE["err"] = err
    return n'''
NEW = '''    _COM_PATCH_STATE["n"] = n
    _COM_PATCH_STATE["err"] = err
    if n and n != _COM_PATCH_STATE.get("logged"):
        _COM_PATCH_STATE["logged"] = n
        try:
            with open(os.path.join(ROOT, "logs", "_overlay_start.log"), "a",
                      encoding="utf-8") as _lf:
                _lf.write("  com_del_patched(late)=%d\\n" % n)
        except Exception:
            pass
    return n'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if "_COM_PATCH_STATE.get(\"logged\")" in t:
        print("이미:", p.split("/")[-3]); continue
    if OLD not in t:
        print("패턴 없음:", p.split("/")[-3]); continue
    shutil.copy2(p, p + ".bak_com4_" + time.strftime("%Y%m%d_%H%M%S"))
    t = t.replace(OLD, NEW, 1)
    open(p, "w", encoding="utf-8", newline="").write(t)
    py_compile.compile(p, doraise=True)
    print("적용 OK:", p.split("/")[-3])

import subprocess
subprocess.run(["taskkill", "/F", "/IM", "MichelVoice.exe"], capture_output=True, creationflags=0x08000000)
time.sleep(2)
subprocess.Popen([MP + "/MichelVoice.exe"], cwd=MP, creationflags=0x08000000)
print("RESTARTED")
