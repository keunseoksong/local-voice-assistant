import json
import pathlib
import shutil
import time

STAMP = time.strftime("%H%M%S")
OUT = {}

ICON_CALL = '''        try:
            import ui_icon
            ui_icon.app_id("MichelVoice.Lite")
            ui_icon.apply(self)
        except Exception:
            pass
'''

OLD = "        super().__init__(None)\n        self.ov = overlay\n"
NEW = "        super().__init__(None)\n" + ICON_CALL + "        self.ov = overlay\n"

for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    for name in ("translate_ui.py", "meeting_ui.py"):
        p = pathlib.Path(tree) / "overlay" / "source" / name
        if not p.exists():
            OUT[name] = "missing"
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        key = f"{name}@{pathlib.Path(tree).name}"
        if "ui_icon.apply(self)" in t:
            OUT[key] = "already"
            continue
        if OLD not in t:
            OUT[key] = "anchor_missing"
            continue
        shutil.copy2(p, p.with_suffix(p.suffix + ".bak_icon_" + STAMP))
        new_t = t.replace(OLD, NEW, 1)
        p.write_text(new_t, encoding="utf-8")
        try:
            compile(new_t, str(p), "exec")
            OUT[key] = "patched"
        except SyntaxError as exc:
            OUT[key] = f"SYNTAX {exc.lineno}"

print(json.dumps(OUT, ensure_ascii=False, indent=1))
