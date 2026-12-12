import json
import pathlib
import shutil
import time

OLD = "        self.console.print(text, style=style, end=end, markup=False, highlight=False, soft_wrap=True)"

NEW = (
    "        try:\n"
    "            self.console.print(text, style=style, end=end, markup=False,\n"
    "                               highlight=False, soft_wrap=True)\n"
    "        except Exception:\n"
    "            # rich 가 레거시 Windows 콘솔(cp949)로 쓰다 죽는 경우가 있다(em dash 등).\n"
    "            # 표시 실패가 엔진을 죽이면 안 되므로 안전하게 넘어간다.\n"
    "            try:\n"
    "                print(text, end=end or \"\\n\", flush=True)\n"
    "            except Exception:\n"
    "                pass\n"
)

stamp = time.strftime("%H%M%S")
out = {}
for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    p = pathlib.Path(tree) / "src" / "speech_to_speech" / "api" / "openai_realtime" / "audio_client.py"
    if not p.exists():
        out[tree] = "missing"
        continue
    t = p.read_text(encoding="utf-8", errors="replace")
    if "표시 실패가 엔진을 죽이면 안 되므로" in t:
        out[tree] = "already"
        continue
    if OLD not in t:
        out[tree] = "anchor_missing"
        continue
    shutil.copy2(p, p.with_suffix(".py.bak_rich_" + stamp))
    p.write_text(t.replace(OLD, NEW, 1), encoding="utf-8")
    out[tree] = "patched"

print(json.dumps(out, ensure_ascii=False, indent=1))
