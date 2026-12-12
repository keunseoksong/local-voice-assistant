import json
import pathlib
import shutil
import time

OLD = (
    '        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],\n'
    "                           capture_output=True, text=True, timeout=60)\n"
)
NEW = (
    '        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],\n'
    "                           capture_output=True, text=True, timeout=60,\n"
    "                           creationflags=0x08000000)   # CREATE_NO_WINDOW: 콘솔창 깜빡임 방지\n"
)

stamp = time.strftime("%H%M%S")
out = {}
for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    for name in ("meeting.py", "translate.py"):
        p = pathlib.Path(tree) / "overlay" / "source" / name
        if not p.exists():
            out[str(p)] = "missing"
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        if "CREATE_NO_WINDOW: 콘솔창 깜빡임 방지" in t:
            out[name + "@" + pathlib.Path(tree).name] = "already"
            continue
        if OLD not in t:
            out[name + "@" + pathlib.Path(tree).name] = "anchor_missing"
            continue
        shutil.copy2(p, p.with_suffix(".py.bak_noflash_" + stamp))
        new_t = t.replace(OLD, NEW, 1)
        p.write_text(new_t, encoding="utf-8")
        try:
            compile(new_t, str(p), "exec")
            out[name + "@" + pathlib.Path(tree).name] = "patched"
        except SyntaxError as exc:
            out[name + "@" + pathlib.Path(tree).name] = "SYNTAX %s" % exc.lineno

print(json.dumps(out, ensure_ascii=False, indent=1))
