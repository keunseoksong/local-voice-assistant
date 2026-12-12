import json
import pathlib
import shutil
import time

OLD = (
    '            _py = os.path.join(ROOT, "overlay", ".venv", "Scripts", "pythonw.exe")\n'
    '            _app = os.path.join(ROOT, "overlay", "source", "reader_app.py")\n'
)

NEW = (
    '            _py = os.path.join(ROOT, "overlay", ".venv", "Scripts", "pythonw.exe")\n'
    '            _app = os.path.join(ROOT, "overlay", "source", "reader_app.py")\n'
    '            if getattr(sys, "frozen", False) and os.path.isfile(_app):\n'
    '                # 포터블: 같은 exe 를 --reader 로 띄워 별도 프로세스를 만든다\n'
    '                _sp.Popen([sys.executable, "--reader"],\n'
    '                          cwd=os.path.join(ROOT, "overlay", "source"), close_fds=True)\n'
    '                return\n'
)

stamp = time.strftime("%H%M%S")
out = {}
for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    p = pathlib.Path(tree) / "overlay" / "source" / "voice_overlay.py"
    if not p.exists():
        out[tree] = "missing"
        continue
    t = p.read_text(encoding="utf-8", errors="replace")
    if 'sys.executable, "--reader"' in t:
        out[tree] = "already"
        continue
    if OLD not in t:
        out[tree] = "anchor_missing"
        continue
    shutil.copy2(p, p.with_suffix(".py.bak_reader_" + stamp))
    new_t = t.replace(OLD, NEW, 1)
    p.write_text(new_t, encoding="utf-8")
    try:
        compile(new_t, str(p), "exec")
        out[tree] = "patched"
    except SyntaxError as exc:
        out[tree] = "SYNTAX %s:%s" % (exc.lineno, exc.msg)

print(json.dumps(out, ensure_ascii=False, indent=1))
