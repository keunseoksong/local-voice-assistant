import json
import pathlib
import shutil
import time

NEW_BLOCK = [
    "        p = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=subprocess.PIPE,",
    "                             stderr=subprocess.STDOUT, bufsize=0,",
    "                             startupinfo=_si, creationflags=0x08000000)",
    "        for raw in iter(p.stdout.readline, b\"\"):",
    "            line = _decode_child_bytes(raw)",
    "            sys.stdout.write(line)",
    "            sys.stdout.flush()",
    "            logf.write(\"[%7.2fs] %s\" % (time.time() - start, line))",
    "            logf.flush()",
]

HELPER = [
    "def _decode_child_bytes(raw: bytes) -> str:",
    '    """엔진 자식 출력 바이트를 안전하게 디코드한다.',
    "",
    "    frozen exe 자식이 로캘(cp949)로 쓰는 경우가 있어 UTF-8 로만 읽으면",
    "    한글이 U+FFFD 로 소실된다. UTF-8 → cp949 순으로 시도한다.",
    '    """',
    '    for enc in ("utf-8", "cp949"):',
    "        try:",
    "            return raw.decode(enc)",
    "        except UnicodeDecodeError:",
    "            continue",
    '    return raw.decode("utf-8", "replace")',
    "",
    "",
    "def main():",
]

stamp = time.strftime("%H%M%S")
out = {}
for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    p = pathlib.Path(tree) / "core" / "run_voice.py"
    if not p.exists():
        out[tree] = "missing"
        continue
    t = p.read_text(encoding="utf-8", errors="replace")
    if "_decode_child_bytes" in t:
        out[tree] = "already"
        continue
    lines = t.splitlines()
    start = next((i for i, l in enumerate(lines) if "p = subprocess.Popen(argv" in l), None)
    if start is None:
        out[tree] = "no_popen"
        continue
    end = next((i for i in range(start, len(lines)) if "logf.flush()" in lines[i]), None)
    if end is None:
        out[tree] = "no_end"
        continue
    lines[start:end + 1] = NEW_BLOCK
    mi = next((i for i, l in enumerate(lines) if l == "def main():"), None)
    if mi is None:
        out[tree] = "no_main"
        continue
    lines[mi:mi + 1] = HELPER
    shutil.copy2(p, p.with_suffix(".py.bak_dec_" + stamp))
    new_t = "\n".join(lines) + "\n"
    p.write_text(new_t, encoding="utf-8")
    try:
        compile(new_t, str(p), "exec")
        out[tree] = "patched"
    except SyntaxError as exc:
        out[tree] = "SYNTAX %s:%s" % (exc.lineno, exc.msg)

print(json.dumps(out, ensure_ascii=False, indent=1))
