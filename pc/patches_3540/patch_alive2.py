import json
import pathlib
import shutil
import time

OLD = (
    '    if os.environ.get("MICHEL_OVERLAY_FROZEN") == "1":\n'
    "        return True   # 포터블 exe: 오버레이=같은 exe라 프로세스 이름 검사가 통하지 않는다\n"
)

NEW = (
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
    if "--music-client*'}\"" in t.replace("\\", ""):
        out[tree] = "already"
        continue
    if OLD not in t:
        out[tree] = "anchor_missing"
        continue
    shutil.copy2(p, p.with_suffix(".py.bak_alive2_" + stamp))
    p.write_text(t.replace(OLD, NEW, 1), encoding="utf-8")
    out[tree] = "patched"

print(json.dumps(out, ensure_ascii=False, indent=1))
