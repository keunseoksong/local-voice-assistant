import json
import pathlib
import shutil
import time

STAMP = time.strftime("%H%M%S")
OUT = {}

ICON_MOD = '''"""창 아이콘·작업표시줄 그룹 헬퍼 (포터블/소스 공용)."""
import os


def apply(win) -> None:
    try:
        from PySide6.QtGui import QIcon
        here = os.path.dirname(os.path.abspath(__file__))
        root = os.path.dirname(os.path.dirname(here))
        for base in (root, here):
            p = os.path.join(base, "assets", "michel_voice.ico")
            if os.path.isfile(p):
                win.setWindowIcon(QIcon(p))
                return
    except Exception:
        pass


def app_id(name: str = "MichelVoice.Lite") -> None:
    """작업표시줄이 같은 앱으로 묶이고 아이콘도 앱 것을 쓰게 한다."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(name)
    except Exception:
        pass
'''

NEW_TRANSCRIBE = '''    def _transcribe(self, wav: bytes):
        """전사 + 감지 언어 반환. 드롭다운(pair_lang)을 우선 힌트로 쓴다."""
        def call(lang: str):
            req = urllib.request.Request(
                f"{ASR_URL}/transcribe?language={lang}", data=wav,
                headers={"Content-Type": "audio/wav"})
            with urllib.request.urlopen(req, timeout=180) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            return (d.get("text") or "").strip(), (d.get("language") or "").lower()

        try:
            text, lang = call("auto")
            allowed = {"ko", self.pair_lang}
            if not text or (lang and lang not in allowed):
                t2, l2 = call(self.pair_lang)     # 드롭다운 언어로 재시도
                if t2:
                    return t2, (l2 or self.pair_lang)
            return text, lang
        except Exception as exc:
            self.error = f"전사 실패: {exc}"
            return "", ""
'''

OLD_TRANSCRIBE = '''    def _transcribe(self, wav: bytes) -> str:
        try:
            req = urllib.request.Request(f"{ASR_URL}/transcribe?language=auto",
                                         data=wav, headers={"Content-Type": "audio/wav"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return (json.loads(r.read().decode()).get("text") or "").strip()
        except Exception as exc:
            self.error = f"전사 실패: {exc}"
            return ""
'''

ICON_CALL = '''        try:
            import ui_icon
            ui_icon.app_id("MichelVoice.Lite")
            ui_icon.apply(self)
        except Exception:
            pass
'''


def edit(tree, rel, pairs, tag):
    p = pathlib.Path(tree) / rel
    if not p.exists():
        OUT[f"{rel}@{pathlib.Path(tree).name}"] = "missing"
        return
    t = p.read_text(encoding="utf-8", errors="replace")
    changed = False
    for old, new in pairs:
        if old in t and new.strip() and new in t:
            continue
        if old not in t:
            OUT[f"{rel}@{pathlib.Path(tree).name}:{tag}"] = "anchor_missing"
            continue
        t = t.replace(old, new, 1)
        changed = True
    if changed:
        shutil.copy2(p, p.with_suffix(p.suffix + f".bak_{tag}_" + STAMP))
        p.write_text(t, encoding="utf-8")
        try:
            compile(t, str(p), "exec")
            OUT[f"{rel}@{pathlib.Path(tree).name}:{tag}"] = "patched"
        except SyntaxError as exc:
            OUT[f"{rel}@{pathlib.Path(tree).name}:{tag}"] = f"SYNTAX {exc.lineno}"


for tree in (r"D:\Ai_Model\MichelVoice_Portable", r"D:\Ai_Model\SpeechToSpeech"):
    (pathlib.Path(tree) / "overlay" / "source" / "ui_icon.py").write_text(
        ICON_MOD, encoding="utf-8")

    # 회의 idle 상태에서 버튼이 영구 비활성 되지 않게
    edit(tree, "overlay/source/meeting_ui.py", [(
        '            else:\n                self._set_main("회의 시작", False)\n',
        '            else:\n                self._set_main("회의 시작", True)\n',
    )], "btn")

    # 번역: 드롭다운 언어를 ASR 힌트로 + 감지 언어를 방향 판정에 사용
    edit(tree, "overlay/source/translate.py", [
        (OLD_TRANSCRIBE, NEW_TRANSCRIBE),
        ("            text = self._transcribe(_pcm_to_wav(audio))",
         "            text, lang = self._transcribe(_pcm_to_wav(audio))"),
        ('            src = detect_lang(text)',
         '            src = lang if lang in ("ko", self.pair_lang) else detect_lang(text)'),
    ], "lang")

    # 창 아이콘 + 작업표시줄 그룹
    edit(tree, "overlay/source/translate_ui.py", [(
        "class TranslateWindow(QWidget):\n    def __init__(self, ov):\n        super().__init__(None)\n",
        "class TranslateWindow(QWidget):\n    def __init__(self, ov):\n        super().__init__(None)\n" + ICON_CALL,
    )], "icon")
    edit(tree, "overlay/source/meeting_ui.py", [(
        "class MeetingWindow(QWidget):\n    def __init__(self, ov):\n        super().__init__(None)\n",
        "class MeetingWindow(QWidget):\n    def __init__(self, ov):\n        super().__init__(None)\n" + ICON_CALL,
    )], "icon")

print(json.dumps(OUT, ensure_ascii=False, indent=1))
