import json
import pathlib
import shutil
import time

stamp = time.strftime("%H%M%S")
out = {}


def patch(rel, pairs, tag):
    for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
        p = pathlib.Path(tree) / rel
        if not p.exists():
            out[f"{rel}@{pathlib.Path(tree).name}"] = "missing"
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        changed = False
        for old, new in pairs:
            if new in t:
                continue
            if old not in t:
                out[f"{rel}@{pathlib.Path(tree).name}:{tag}"] = "anchor_missing"
                continue
            t = t.replace(old, new, 1)
            changed = True
        if changed:
            shutil.copy2(p, p.with_suffix(p.suffix + f".bak_{tag}_" + stamp))
            p.write_text(t, encoding="utf-8")
            try:
                compile(t, str(p), "exec")
                out[f"{rel}@{pathlib.Path(tree).name}:{tag}"] = "patched"
            except SyntaxError as exc:
                out[f"{rel}@{pathlib.Path(tree).name}:{tag}"] = f"SYNTAX {exc.lineno}"
        elif out.get(f"{rel}@{pathlib.Path(tree).name}:{tag}") is None:
            out[f"{rel}@{pathlib.Path(tree).name}:{tag}"] = "already"


# A) 엔진 워치독 PowerShell → 콘솔 숨김 (콘솔 깜빡임의 주범)
patch("overlay/source/voice_overlay.py", [(
    '                capture_output=True, text=True, timeout=15).stdout\n',
    '                capture_output=True, text=True, timeout=15,\n'
    '                creationflags=0x08000000).stdout   # CREATE_NO_WINDOW: 콘솔 깜빡임 방지\n',
)], "noflash")

# B) explorer 실행도 창 없이
patch("overlay/source/meeting_ui.py", [(
    'subprocess.Popen(["explorer", self.saved_dir])',
    'subprocess.Popen(["explorer", self.saved_dir], creationflags=0x08000000)',
)], "noflash")
patch("overlay/source/translate_ui.py", [(
    'subprocess.Popen(["explorer", self._saved_dir])',
    'subprocess.Popen(["explorer", self._saved_dir], creationflags=0x08000000)',
)], "noflash")

# C) idle 상태에서 '번역 시작/회의 시작' 이 영구 비활성 되지 않게
patch("overlay/source/translate_ui.py", [(
    'self._main("다시 준비" if self._ever_saved else "번역 시작", bool(self._ever_saved))',
    'self._main("다시 준비" if self._ever_saved else "번역 시작", True)',
)], "btn")
patch("overlay/source/meeting_ui.py", [(
    'self._main("다시 준비" if self._ever_saved else "회의 시작", bool(self._ever_saved))',
    'self._main("다시 준비" if self._ever_saved else "회의 시작", True)',
)], "btn")

print(json.dumps(out, ensure_ascii=False, indent=1))
