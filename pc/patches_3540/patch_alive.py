import json
import pathlib
import shutil
import time

NEW = (
    "def _overlay_alive():\n"
    '    pid = os.environ.get("MICHEL_OVERLAY_PID")\n'
    "    if pid:\n"
    "        try:\n"
    '            r = subprocess.run(["tasklist", "/FI", "PID eq %s" % pid, "/FO", "CSV", "/NH"],\n'
    "                               capture_output=True, text=True, timeout=15,\n"
    "                               creationflags=0x08000000)\n"
    '            return str(pid) in (r.stdout or "")\n'
    "        except Exception:\n"
    "            return True\n"
    '    if os.environ.get("MICHEL_OVERLAY_FROZEN") == "1":\n'
    "        # 포터블 exe: MichelVoice.exe 중 재생기(--music-client)가 아닌 것이 살아있으면 오버레이 생존\n"
    "        try:\n"
    "            r = subprocess.run(\n"
    '                ["powershell", "-NoProfile", "-Command",\n'
    '                 "(Get-CimInstance Win32_Process | Where-Object "\n'
    "                 \"{$_.Name -eq 'MichelVoice.exe' -and $_.CommandLine -notlike '*--music-client*'}\"\n"
    '                 " | Measure-Object).Count"],\n'
    "                capture_output=True, text=True, timeout=20, creationflags=0x08000000)\n"
    '            return int((r.stdout or "0").strip() or 0) > 0\n'
    "        except Exception:\n"
    "            return True\n"
)

stamp = time.strftime("%H%M%S")
out = {}
for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    p = pathlib.Path(tree) / "music_client.py"
    if not p.exists():
        out[tree] = "missing"
        continue
    t = p.read_text(encoding="utf-8", errors="replace")
    i = t.find("def _overlay_alive():")
    if i < 0:
        out[tree] = "no_func"
        continue
    j = t.find("\ndef ", i + 10)
    if j < 0:
        j = len(t)
    body = t[i:j]
    if "Where-Object {$_.Name -eq 'MichelVoice.exe'" in body or "Where-Object \"\n" in body:
        out[tree] = "already"
        continue
    rest = body.split("\n", 1)[1] if "\n" in body else ""
    rest = rest.lstrip("\n")
    shutil.copy2(p, p.with_suffix(".py.bak_alive_" + stamp))
    p.write_text(t[:i] + NEW + rest + t[j:], encoding="utf-8")
    out[tree] = "patched"

print(json.dumps(out, ensure_ascii=False, indent=1))
