import json
import pathlib
import shutil
import time

STAMP = time.strftime("%H%M%S")
OUT = {}

PAIRS = [
    ("""            finally:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass
""",
     """            finally:
                pass   # CoUninitialize 금지: 다른 스레드 COM 포인터 무효화 → 크래시
"""),
    ("""                finally:
                    if co is not None:
                        try:
                            co.CoUninitialize()
                        except Exception:
                            pass
""",
     """                finally:
                    pass   # CoUninitialize 금지(다른 스레드 COM 포인터 보호)
"""),
]

for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    p = pathlib.Path(tree) / "overlay" / "source" / "voice_overlay.py"
    t = p.read_text(encoding="utf-8", errors="replace")
    before = t
    for old, new in PAIRS:
        t = t.replace(old, new)
    key = pathlib.Path(tree).name
    if t == before:
        OUT[key] = "no_change"
        continue
    shutil.copy2(p, p.with_suffix(p.suffix + ".bak_com2_" + STAMP))
    p.write_text(t, encoding="utf-8")
    try:
        compile(t, str(p), "exec")
        OUT[key] = f"patched, CoUninitialize={t.count('CoUninitialize()')}"
    except SyntaxError as exc:
        OUT[key] = f"SYNTAX {exc.lineno}"

print(json.dumps(OUT, ensure_ascii=False, indent=1))
