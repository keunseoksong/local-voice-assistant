# -*- coding: utf-8 -*-
"""음성 오버레이 v8 — 음성비서 앱 (엔진 관리 + 설정 창)

- 앱을 켜면 음성 엔진을 켜고, 앱을 끄면 엔진도 끈다
- 다각형이 내 목소리(파랑)·비서 목소리(분홍)·생각(보라)에 반응
- 다각형 아래 대화 로그(휠 스크롤)
- 우클릭(창·트레이) → 설정 / 스피커 음소거 / 숨기기 / 종료
"""
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request

import numpy as np
import soundcard as sc
from PySide6.QtCore import (QEvent, QPoint, QPointF, QRectF, QSharedMemory, QSize, Qt,
                                 QThread, QTimer, Signal)
from PySide6.QtGui import (QAbstractFileIconProvider, QAction, QColor, QFont,
                           QGuiApplication, QIcon, QKeySequence, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QLabel, QLineEdit, QListView,
                               QMenu, QPushButton, QSpinBox, QSystemTrayIcon, QTabWidget,
                               QTextBrowser, QToolTip, QVBoxLayout, QWidget)

if getattr(sys, "frozen", False):
    HERE = os.path.dirname(os.path.abspath(sys.executable))  # exe 위치
    ROOT = HERE
    for _ in range(6):                                       # 앱 루트 자동 탐색
        has_core = os.path.exists(os.path.join(ROOT, "core", "run_voice.py"))
        if os.path.isdir(os.path.join(ROOT, "models")) and (has_core or os.path.exists(os.path.join(ROOT, "run_voice.py"))):
            break
        ROOT = os.path.dirname(ROOT)
    SRC = os.path.join(ROOT, "overlay", "source")
    CORE = os.path.join(ROOT, "core")
else:
    HERE = os.path.dirname(os.path.abspath(__file__))        # ...\overlay\source
    ROOT = os.path.dirname(os.path.dirname(HERE))             # ...\SpeechToSpeech
    SRC = HERE
    CORE = os.path.join(ROOT, "core")
for _p in (SRC, ROOT, CORE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import voice_config  # noqa: E402
import meeting  # noqa: E402

# ---------- 배치 ----------
W, H = 380, 706
HUD_CX, HUD_CY, HUD_R = W / 2, 236, 104       # 링 중심/반지름
BUBBLE = QRectF(34, 46, W - 68, 44)           # 들은 말 말풍선
BADGE = QRectF(W - 132, 12, 120, 26)          # 상태 배지
LOG_RECT = QRectF(16, 392, W - 32, 228)         # 자막/로그 (높이 3배)
_ICON_Y = H - 40
_ICON_X0 = 54
_ICON_GAP = 48
MUTE_BTN = QRectF(_ICON_X0, _ICON_Y, 32, 32)                    # 스피커
MEET_BTN = QRectF(_ICON_X0 + _ICON_GAP, _ICON_Y, 32, 32)        # 회의록
TR_BTN = QRectF(_ICON_X0 + 2 * _ICON_GAP, _ICON_Y, 32, 32)      # 번역
RD_BTN = QRectF(_ICON_X0 + 3 * _ICON_GAP, _ICON_Y, 32, 32)      # 낭독기
PHT_BTN = QRectF(_ICON_X0 + 4 * _ICON_GAP, _ICON_Y, 32, 32)     # 사진 번역
PHD_BTN = QRectF(_ICON_X0 + 5 * _ICON_GAP, _ICON_Y, 32, 32)     # 사진 설명
PHS_BTN = QRectF(-100, -100, 1, 1)   # 사진 검색 기능 비활성(화면 밖)
ENTRY_RECT = QRectF(16, 626, W - 32, 30)      # 하단 글 입력창

LOG_PATH = os.path.join(ROOT, "logs", "last-run.log")
BRIDGE = "http://<BC250>:8778"   # 예약 알림 큐

C_IDLE = QColor(96, 226, 230)
C_LISTEN = QColor(90, 160, 255)
C_THINK = QColor(170, 120, 255)
C_SPEAK = QColor(255, 120, 170)
C_LOADING = QColor(130, 145, 155)
C_ERROR = QColor(255, 80, 80)

_DISP_TAG = re.compile(r"\[[^\]\n]{0,30}\]")
_DISP_PAREN = re.compile(r"\([^)\n]{0,160}\)|（[^）\n]{0,160}）")


def _clean_for_display(text: str) -> str:
    """로그창에는 말만 남긴다 — 발화자 태그·행동 묘사 제거."""
    out = _DISP_TAG.sub("", text or "")
    out = _DISP_PAREN.sub("", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


# ====================== 오디오 미터 ======================
class MicMeter:
    """마이크 입력 레벨 — WASAPI 공유 모드(soundcard).

    sounddevice(portaudio)로 열면 엔진 오디오 자식이 죽는다(실측).
    """

    def __init__(self, samplerate=16000, device_name: str = ""):
        self.level = 0.0
        self.error = ""
        self.device_name = device_name
        self._stop = threading.Event()
        self._sr = samplerate
        self._t = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._t.start()

    def _run(self):
        try:
            # 시스템 기본 마이크를 쓴다(포터블). 설정에 이름이 있으면 그 장치를 찾는다.
            dev = None
            want = (self.device_name or "").strip()
            if want:
                dev = next((m for m in sc.all_microphones(include_loopback=False)
                            if want.lower() in m.name.lower()), None)
            dev = dev or sc.default_microphone()
            with dev.recorder(samplerate=self._sr, channels=1) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=4096)   # 256ms 블록(호출 4배 감소)
                    rms = float(np.sqrt(np.mean(np.square(data))))
                    self.level = min(1.0, (rms ** 0.5) * 3.4)
        except Exception as exc:
            self.error = str(exc)[:160]

    def stop(self):
        self._stop.set()


class SpeakerMeter:
    """스피커 출력 레벨(루프백)."""

    def __init__(self, samplerate=16000, device_name: str = ""):
        self.level = 0.0
        self.error = ""
        self.device_name = device_name
        self._stop = threading.Event()
        self._sr = samplerate
        self._t = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._t.start()

    @staticmethod
    def _find_loopback(want: str = ""):
        spk = None
        if want:
            spk = next((s for s in sc.all_speakers() if want.lower() in s.name.lower()), None)
        spk = spk or sc.default_speaker()
        loops = [m for m in sc.all_microphones(include_loopback=True) if m.isloopback]
        if not loops:
            return None
        for m in loops:
            if spk is not None and m.name == spk.name:
                return m
        for m in loops:
            if spk is not None and (spk.name in m.name or m.name in spk.name):
                return m
        return loops[0]

    def _run(self):
        try:
            dev = self._find_loopback(getattr(self, 'device_name', ''))
            if dev is None:
                self.error = "no loopback device"
                return
            with dev.recorder(samplerate=self._sr, channels=1) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=1024)
                    rms = float(np.sqrt(np.mean(np.square(data))))
                    self.level = min(1.0, (rms ** 0.5) * 3.4)
        except Exception as exc:
            self.error = str(exc)[:160]

    def stop(self):
        self._stop.set()


# ====================== 대화 로그 ======================
class Transcript:
    """last-run.log를 읽어 대화 목록으로 만든다(타임스탬프 접두사 제거)."""

    TS = re.compile(r"^\[\s*[\d.]+s\]\s*")
    ENGINE = re.compile(r"(\s-\s(INFO|WARNING|ERROR|DEBUG|CRITICAL)\s-)|(^Loading)|(^Ready)|(^ARGS:)|(^-{3,})")

    def __init__(self, path=LOG_PATH):
        self.path = path
        self._off = 0
        self._buf = ""
        self.entries = []
        self._in_block = False
        self.pending_user = False
        self.speaking = False
        self._sniff_tail()
        self.ready = self._detect_ready()
        self.poll()          # 시작 시 이미 쌓인 대화도 보여준다

    def _sniff_tail(self):
        try:
            self._off = max(0, os.path.getsize(self.path) - 300_000)
        except OSError:
            self._off = 0

    def _detect_ready(self) -> bool:
        try:
            size = os.path.getsize(self.path)
            with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(max(0, size - 8000))
                return "Ready" in f.read()
        except OSError:
            return False

    def poll(self) -> bool:
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return False
        if size < self._off:
            self._off, self._buf = 0, ""
            self.entries, self._in_block = [], False
            self.ready = False
        if size == self._off:
            self.ready = self.ready or self._detect_ready()
            return False
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._off)
                chunk = f.read()
                self._off = f.tell()
        except OSError:
            return False
        if not chunk:
            return False
        if "Ready" in chunk:
            self.ready = True
        changed = False
        self._buf += chunk
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if self._consume(line):
                changed = True
        return changed

    def _consume(self, line: str) -> bool:
        s = self.TS.sub("", line.strip())
        if not s:
            return False
        if s.startswith("USER:"):
            self.entries.append(["user", s[5:].strip()])
            self._in_block = True
            self.pending_user = True
            self.speaking = False
            return True
        if s.startswith("ASSISTANT:"):
            self.entries.append(["assistant", s[10:].strip()])
            self._in_block = True
            self.pending_user = False
            self.speaking = True
            return True
        if self.ENGINE.search(s):
            self._in_block = False
            return False
        if self._in_block and self.entries:
            self.entries[-1][1] += " " + s
            return True
        return False


# ====================== 엔진 관리 ======================

class EngineMeter:
    """엔진(비서) 프로세스 트리의 오디오 세션 피크만 측정.

    장치 전체 루프백을 쓰면 유튜브·화상회의 소리까지 '비서가 말하는 중'으로
    잡힌다. 세션 단위 피크(IAudioMeterInformation)로 분리한다.
    """

    def __init__(self, pid_fn, samplerate: int = 16000, device_name: str = ""):
        self.level = 0.0
        self.error = ""
        self.pid_fn = pid_fn
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def start(self):
        if not self._t.is_alive():
            self._stop.clear()
            self._t = threading.Thread(target=self._run, daemon=True)
            self._t.start()

    def stop(self):
        self._stop.set()
        self.level = 0.0

    def _pids(self):
        try:
            import psutil
        except Exception:
            return set()
        root = None
        try:
            root = self.pid_fn()
        except Exception:
            root = None
        out = set()
        if root:
            try:
                p = psutil.Process(root)
                out.add(p.pid)
                for ch in p.children(recursive=True):
                    out.add(ch.pid)
            except Exception:
                pass
            return out
        # 외부에서 켜진 엔진(adopt)이면 이름으로 찾는다
        try:
            for proc in psutil.process_iter(["name"]):
                if (proc.info.get("name") or "").lower() in ("speech-to-speech.exe", "python.exe"):
                    try:
                        cl = " ".join(proc.cmdline()).lower()
                    except Exception:
                        continue
                    if "run_voice" in cl or "speech-to-speech" in cl:
                        out.add(proc.pid)
        except Exception:
            pass
        return out

    def _run(self):
        import time as _time
        try:
            import comtypes
            comtypes.CoInitialize()
            from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
            from ctypes import POINTER, c_float
            from pycaw.pycaw import AudioUtilities

            class _Meter(IUnknown):
                _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
                _methods_ = [COMMETHOD([], HRESULT, "GetPeakValue",
                                       (["out"], POINTER(c_float), "pfPeak"))]

            ctls = {}
            pids = set()
            prev_pids = set()
            last_pid = last_sess = 0.0
            while not self._stop.is_set():
                now = _time.time()
                if now - last_pid > 1.0:
                    last_pid = now
                    pids = self._pids()
                if now - last_sess > 2.0 or pids != prev_pids:
                    last_sess = now
                    prev_pids = pids
                    ctls = {}
                    try:
                        for s in AudioUtilities.GetAllSessions():
                            try:
                                if s.ProcessId in pids:
                                    ctls[s.ProcessId] = s._ctl.QueryInterface(_Meter)
                            except Exception:
                                continue
                    except Exception as exc:
                        self.error = str(exc)[:80]
                peak = 0.0
                for c in list(ctls.values()):
                    try:
                        v = float(c.GetPeakValue())
                        if v > peak:
                            peak = v
                    except Exception:
                        pass
                self.level = peak
                _time.sleep(0.10)
        except Exception as exc:
            self.error = str(exc)[:120]



class ConsoleHider:
    """엔진(speech-to-speech)이 내부에서 띄우는 자식 프로세스의 콘솔 창을 감춘다.

    우리 코드 밖에서 만들어지는 창이라 플래그로 막을 수 없어,
    엔진 프로세스 트리에 속한 콘솔 창만 골라 SW_HIDE 한다(다른 콘솔은 건드리지 않음).
    """

    def __init__(self, root_pid_fn, interval: float = 2.0):
        self.root_pid_fn = root_pid_fn
        self.interval = interval
        self.hidden = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def start(self):
        if not self._t.is_alive():
            self._stop.clear()
            self._t = threading.Thread(target=self._run, daemon=True)
            self._t.start()

    def stop(self):
        self._stop.set()

    def _pids(self):
        try:
            import psutil
        except Exception:
            return set()
        try:
            root = self.root_pid_fn()
        except Exception:
            root = None
        if not root:
            return set()
        try:
            p = psutil.Process(root)
            return {p.pid} | {c.pid for c in p.children(recursive=True)}
        except Exception:
            return set()

    def _run(self):
        import time as _t
        try:
            import ctypes
            import ctypes.wintypes as wt
        except Exception:
            return
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        box = {"pids": set()}

        def cb(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                buf = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, buf, 64)
                if buf.value != "ConsoleWindowClass":
                    return True
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value in box["pids"]:
                    user32.ShowWindow(hwnd, 0)      # SW_HIDE
                    self.hidden += 1
            except Exception:
                pass
            return True

        ref = WNDENUMPROC(cb)
        while not self._stop.is_set():
            box["pids"] = self._pids()
            if box["pids"]:
                try:
                    user32.EnumWindows(ref, 0)
                except Exception:
                    pass
            _t.sleep(self.interval)


class Engine:
    """음성 엔진(run_voice.py)을 자식 프로세스로 켜고 끈다."""

    def __init__(self, root=ROOT):
        self.root = root
        self.python = os.path.join(root, ".venv", "Scripts", "python.exe")
        self.script = os.path.join(root, "core", "run_voice.py")
        if not os.path.exists(self.script):
            self.script = os.path.join(root, "run_voice.py")
        self.proc = None
        self.external = False
        self.error = ""
        self._log = None

    def root_pid(self):
        """현재 엔진 루트 프로세스 PID(없으면 None)."""
        if self.proc is not None and self.proc.poll() is None:
            return self.proc.pid
        return None

    def running(self) -> bool:
        if self.proc is not None and self.proc.poll() is None:
            return True
        return self.external

    @staticmethod
    def external_running() -> bool:
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-Process speech-to-speech -ErrorAction SilentlyContinue).Count"],
                capture_output=True, text=True, timeout=15).stdout
            return (out or "").strip() not in ("", "0")
        except Exception:
            return False

    def adopt(self) -> bool:
        if self.external_running():
            self.external = True
            return True
        return False

    def start(self) -> bool:
        if self.running():
            return True
        if not os.path.exists(self.python) or not os.path.exists(self.script):
            self.error = "venv 또는 run_voice.py 없음"
            return False
        try:
            self._log = open(os.path.join(self.root, "logs", "_overlay_engine.log"), "a",
                             encoding="utf-8", errors="replace")
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 7          # SW_SHOWMINNOACTIVE (최소화: 창은 안 뜨고 작업표시줄만)
            self.proc = subprocess.Popen(
                [self.python, self.script], cwd=self.root,
                stdout=self._log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                startupinfo=si, creationflags=0x00000010, close_fds=True)
            self.external = False
            self.error = ""
            return True
        except Exception as exc:
            self.error = str(exc)[:160]
            return False

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            subprocess.run(f"taskkill /F /T /PID {self.proc.pid}", shell=True,
                           capture_output=True, creationflags=0x08000000)
        self.proc = None
        self.external = False
        subprocess.run("taskkill /F /IM speech-to-speech.exe", shell=True,
                       capture_output=True, creationflags=0x08000000)

    def restart(self) -> bool:
        self.stop()
        time.sleep(2)
        return self.start()


# ====================== 설정 창 ======================
class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.cfg = json.loads(json.dumps(cfg))
        self.setWindowTitle("음성비서 설정")
        self.setMinimumWidth(460)

        tabs = QTabWidget()
        tabs.addTab(self._backend_tab(), "백엔드")
        tabs.addTab(self._voice_tab(), "음성")
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Save).setText("저장")
        box.button(QDialogButtonBox.Cancel).setText("취소")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(box)

    # --- 탭 1: 백엔드 ---
    def _backend_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        b = self.cfg["backend"]
        self.cb_preset = QComboBox()
        for name, _u, _m in voice_config.PRESETS:
            self.cb_preset.addItem(name)
        idx = self.cb_preset.findText(voice_config.preset_for(b.get("base_url", "")))
        self.cb_preset.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_preset.currentIndexChanged.connect(self._on_preset)

        self.ed_url = QLineEdit(b.get("base_url", ""))
        self.ed_key = QLineEdit(b.get("api_key", ""))
        self.ed_key.setEchoMode(QLineEdit.Password)
        self.ed_model = QLineEdit(b.get("model", ""))
        self.lb_test = QLabel(" ")
        btn = QPushButton("연결 테스트")
        btn.clicked.connect(self._test)

        f.addRow("프리셋", self.cb_preset)
        f.addRow("서버 주소", self.ed_url)
        f.addRow("API 키", self.ed_key)
        f.addRow("모델 이름", self.ed_model)
        f.addRow(btn, self.lb_test)
        return w

    def _on_preset(self, i: int):
        name, url, model = voice_config.PRESETS[i]
        if url:
            self.ed_url.setText(url)
            self.ed_model.setText(model)

    def _test(self):
        url = self.ed_url.text().strip().rstrip("/")
        key = self.ed_key.text().strip()
        self.lb_test.setText("확인 중…")
        QApplication.processEvents()
        try:
            req = urllib.request.Request(url + "/models",
                                         headers={"Authorization": "Bearer " + key})
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", "replace"))
            ids = [m.get("id") for m in (data.get("data") or [])][:3]
            self.lb_test.setText(f"✅ 연결됨 {ids}" if data.get("data") else "⚠️ 모델 목록 비어 있음")
        except Exception as exc:
            self.lb_test.setText(f"❌ 실패: {str(exc)[:60]}")

    # --- 탭 2: 음성 ---
    def _voice_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        v = self.cfg["voice"]
        self.cb_speaker = QComboBox()
        self.cb_speaker.addItems(voice_config.TTS_SPEAKERS)
        if v.get("tts_speaker") in voice_config.TTS_SPEAKERS:
            self.cb_speaker.setCurrentText(v["tts_speaker"])
        self.cb_lang = QComboBox()
        self.cb_lang.addItems(voice_config.LANGUAGES)
        if v.get("language") in voice_config.LANGUAGES:
            self.cb_lang.setCurrentText(v["language"])
        self.sp_tokens = QSpinBox()
        self.sp_tokens.setRange(512, 8192)
        self.sp_tokens.setSingleStep(256)
        self.sp_tokens.setValue(int(v.get("max_new_tokens", 4096)))

        self.chk_restart = QComboBox()
        self.chk_restart.addItems(["자동 재시작 (3회)", "자동 재시작 안 함"])
        self.chk_restart.setCurrentIndex(0 if self.cfg["engine"].get("auto_restart", True) else 1)

        # 마이크/스피커 선택 (기본 = Windows 기본 장치 → 포터블)
        self.cb_mic = QComboBox()
        self.cb_mic.addItem("자동 (Windows 기본)", "")
        try:
            import soundcard as _sc
            for _m in _sc.all_microphones(include_loopback=False):
                self.cb_mic.addItem(_m.name, _m.name)
        except Exception as _e:
            print("mic list failed:", _e, flush=True)
        _i = self.cb_mic.findData(v.get("mic_device", ""))
        self.cb_mic.setCurrentIndex(max(0, _i))
        self.cb_spk_dev = QComboBox()
        self.cb_spk_dev.addItem("자동 (Windows 기본)", "")
        try:
            import soundcard as _sc2
            for _s in _sc2.all_speakers():
                self.cb_spk_dev.addItem(_s.name, _s.name)
        except Exception as _e:
            print("speaker list failed:", _e, flush=True)
        _j = self.cb_spk_dev.findData(v.get("speaker_device", ""))
        self.cb_spk_dev.setCurrentIndex(max(0, _j))
        self.cb_aec = QComboBox()
        self.cb_aec.addItems(["사용 (스피커 직결 권장)", "사용 안 함 (블루투스·이어폰)"])
        self.cb_aec.setCurrentIndex(0 if self.cfg["voice"].get("echo_cancellation", True) else 1)
        f.addRow("마이크", self.cb_mic)
        f.addRow("스피커", self.cb_spk_dev)
        f.addRow("에코 제거(AEC)", self.cb_aec)
        f.addRow("TTS 음성", self.cb_speaker)
        f.addRow("언어", self.cb_lang)
        f.addRow("최대 토큰(응답 길이)", self.sp_tokens)
        f.addRow("엔진 오류 시", self.chk_restart)
        f.addRow(QLabel("STT: Qwen3-ASR 1.7B (고정)\n마이크/스피커: Windows 기본 장치"))
        return w

    def result_config(self) -> dict:
        c = self.cfg
        c["backend"].update({
            "base_url": self.ed_url.text().strip(),
            "api_key": self.ed_key.text().strip(),
            "model": self.ed_model.text().strip(),
            "preset": self.cb_preset.currentText(),
        })
        c["voice"].update({
            "tts_speaker": self.cb_speaker.currentText(),
            "language": self.cb_lang.currentText(),
            "max_new_tokens": self.sp_tokens.value(),
            "mic_device": self.cb_mic.currentData() or "",
            "speaker_device": self.cb_spk_dev.currentData() or "",
            "echo_cancellation": self.cb_aec.currentIndex() == 0,
        })
        c["engine"]["auto_restart"] = self.chk_restart.currentIndex() == 0
        return c


# ====================== 오버레이 ======================
def make_icon(color: QColor) -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(16, 20, 26, 235))
    p.drawEllipse(2, 2, 60, 60)
    p.setPen(QPen(color, 5))
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    for i in range(6):
        a = math.radians(-90 + i * 60)
        x, y = 32 + 20 * math.cos(a), 32 + 20 * math.sin(a)
        path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
    path.closeSubpath()
    p.drawPath(path)
    p.end()
    return QIcon(pm)


class TextTurn(QThread):
    """타이핑 입력 → 브리지(8778) 스트리밍 호출. 음성과 같은 세션 기록을 쓴다."""
    sig_delta = Signal(str)
    sig_done = Signal(str)
    sig_err = Signal(str)
    URL = "http://<BC250>:8778/v1/chat/completions"

    def __init__(self, text: str, model: str = "michel-local", parent=None):
        super().__init__(parent)
        self.text = text
        self.model = model
        self._stop = False
        # 엔진과 같은 API 키 파일을 쓴다(없으면 빈 값 → 브리지가 401)
        self.key = os.environ.get("API_SERVER_KEY", "")
        if not self.key:
            try:
                for kp in (os.path.join(CORE, "hermes_key.txt"),
                           os.path.join(ROOT, "core", "hermes_key.txt")):
                    if os.path.isfile(kp):
                        self.key = open(kp, encoding="utf-8").read().strip()
                        if self.key:
                            break
            except Exception:
                pass

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": self.text}],
            "stream": True,
            "max_tokens": 1600,
        }, ensure_ascii=False).encode("utf-8")
        hdrs = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.key:
            hdrs["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.URL, data=body, headers=hdrs)
        full = ""
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                for raw in r:
                    if self._stop:
                        return
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        j = json.loads(data)
                    except Exception:
                        continue
                    ch = j.get("choices") or []
                    if not ch:
                        continue
                    delta = ch[0].get("delta") or {}
                    piece = delta.get("content") or ""
                    if piece:
                        full += piece
                        self.sig_delta.emit(piece)
        except Exception as exc:  # noqa: BLE001
            self.sig_err.emit(str(exc))
            return
        self.sig_done.emit(full.strip())


def _strip_tts_tags(text: str) -> str:
    """TTS로 보내기 전에 [라벨]·(행동 묘사)를 제거한다."""
    t = re.sub(r"\[[^\]]{0,30}\]", " ", text or "")
    t = re.sub(r"\([^)]{0,160}\)", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


class TextSpeaker(QThread):
    """응답을 문장 단위로 엔진 TTS(/speak)로 읽어준다.

    문장이 **도착하는 즉시** 합성을 시작한다(feed/finish) — 전체 텍스트를 기다리지 않는다.
    다음 문장은 미리 합성(선반입)해 문장 사이 간격을 없앤다. 새 입력이 오면 중단.
    """
    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._stop = False
        import queue as _queue
        self._sents = _queue.Queue()
        self._done = threading.Event()
        if text:
            self.feed(text)
            self.finish()

    def feed(self, text: str) -> None:
        t = _strip_tts_tags(text or "")
        if not t:
            return
        for s in re.split(r"(?<=[.!?…。！？])\s+", t):
            s = s.strip()
            if s:
                self._sents.put(s)

    def finish(self) -> None:
        self._done.set()

    def _set_win(self, **kw) -> None:
        w = self.parent()
        for k, v in kw.items():
            try:
                setattr(w, k, v)
            except Exception:
                pass

    def stop(self) -> None:
        self._stop = True
        self._done.set()
        self._set_win(_ty_speaking=False, _ty_level=0.0)

    def run(self) -> None:
        try:
            import io as _io
            import queue as _queue
            import wave as _wave

            import soundcard as _sc
            from reader import speak as _speak
        except Exception:
            return

        q = _queue.Queue(maxsize=5)

        def producer() -> None:
            while not self._stop:
                try:
                    s = self._sents.get(timeout=0.2)
                except _queue.Empty:
                    if self._done.is_set():
                        break
                    continue
                if self._stop:
                    break
                try:
                    data = _speak(s, None)
                except Exception:
                    continue
                if self._stop:
                    break
                q.put(data)
            q.put(None)

        threading.Thread(target=producer, name="tts-prefetch", daemon=True).start()

        try:
            spk = _sc.default_speaker()
        except Exception:
            return

        while not self._stop:
            try:
                data = q.get(timeout=0.3)
            except _queue.Empty:
                if self._done.is_set() and self._sents.empty():
                    break
                continue
            if data is None:
                break
            if not data:
                continue        # 204(취소) → 건너뜀
            try:
                with _wave.open(_io.BytesIO(data), "rb") as w:
                    sr = w.getframerate()
                    ch = w.getnchannels()
                    raw = w.readframes(w.getnframes())
                a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if ch > 1:
                    a = a.reshape(-1, ch).mean(axis=1)
                self._set_win(_ty_speaking=True)
                try:
                    _pw = self.parent()
                    if _pw is not None and hasattr(_pw, '_mic_mute'):
                        _pw._mic_mute(True)          # 시작 1.5초만 차단(누출 방지)
                        _pw._mic_mute_later(1.5)     # 이후 복원 → 말로 끊기 가능
                except Exception:
                    pass
                step = max(1, int(sr * 0.2))       # 200ms 슬라이스 → 레벨 갱신
                with spk.player(samplerate=sr, channels=1) as p:
                    for i in range(0, len(a), step):
                        if self._stop:
                            break
                        seg = a[i:i + step]
                        if seg.size == 0:
                            break
                        lvl = float(np.sqrt(np.mean(seg ** 2)))
                        self._set_win(_ty_level=min(1.0, lvl * 4.0))
                        p.play(seg)
                self._set_win(_ty_level=0.0)
            except Exception:
                continue
        try:
            _pw = self.parent()
            if _pw is not None and hasattr(_pw, '_mic_mute'):
                _pw._mic_mute(False)       # 낭독 끝 → 마이크 복원
        except Exception:
            pass
        self._set_win(_ty_speaking=False, _ty_level=0.0)


class Overlay(QWidget):
    sig_meeting_text = Signal(str)      # 워커 스레드 → UI (직접 위젯 접근 금지)
    sig_meeting_state = Signal(str)      # preparing | recording | busy | idle
    sig_meeting_saved = Signal(str, str)  # 메시지, 폴더
    sig_tr_pair = Signal(object)          # 번역 쌍(dict)
    sig_tr_state = Signal(str)            # preparing | ready | recording | busy | idle
    sig_tr_saved = Signal(str, str)       # 메시지, 폴더

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(W, H)
        self.setWindowTitle("음성비서")
        self.setAcceptDrops(True)
        self.cfg = voice_config.load()
        self.engine = Engine()
        self._conhide = ConsoleHider(self.engine.root_pid)
        self._conhide.start()   # 엔진 자식들의 콘솔 창 감추기
        self._engine_error = False
        self._dead_since = None
        self._drag = None
        self._phase = 0.0
        self._lvl_mic = 0.0
        self._lvl_spk = 0.0
        self._speak_seen = 0.0
        self._muted = False
        self._hover_mute = False
        self._state = "idle"
        self._log_change_ts = time.time()
        self._meeting = None
        self._meeting_starting = False
        self._meeting_status_text = ""
        self._meet_win = None
        self._hover_meet = False
        self._hover_tr = False
        self._hover_rd = False
        self._hover_pht = False
        self._hover_phd = False
        self._hover_phs = False
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        QTimer.singleShot(0, lambda: self.entry.installEventFilter(self) if hasattr(self, 'entry') else None)
        # 안전장치: 이전 실행에서 남은 엔진 세션 음소거를 시작 시 해제한다(중단 수단으로는 쓰지 않음)
        QTimer.singleShot(2500, lambda: self._eng_mute(False))
        QTimer.singleShot(20000, lambda: self._eng_mute(False))
        self._translate = None
        self._tr_starting = False
        self._tr_win = None
        self.sig_tr_pair.connect(self._on_tr_pair)
        self.sig_tr_state.connect(self._on_tr_state)
        self.sig_tr_saved.connect(self._on_tr_saved)
        self.sig_meeting_text.connect(self._on_meeting_text)
        self.sig_meeting_state.connect(self._on_meeting_state)
        self.sig_meeting_saved.connect(self._on_meeting_saved)
        # 이전 크래시로 남은 ASR 서버 회수(VRAM 고아 방지)
        threading.Thread(target=self._kill_stale_asr, daemon=True).start()

        self._center_on_screen()

        # 엔진: 이미 켜져 있으면 그대로 쓰고, 아니면 새로 켠다
        if not self.engine.adopt():
            self.engine.start()

        # 엔진이 마이크를 쓰므로 기본은 계측하지 않는다(장치 충돌 방지)
        self.mic = MicMeter(device_name=self.cfg['voice'].get('mic_device','')) if os.environ.get("OVERLAY_MIC", "1") == "1" else None
        self.spk = EngineMeter(self.engine.root_pid)  # 비서 목소리만(유튜브 분리)
        try:
            self._spk_legacy = SpeakerMeter(device_name=self.cfg['voice'].get('speaker_device',''))
        except Exception:
            self._spk_legacy = None
        if self.mic:
            self.mic.start()
        self.spk.start()

        self.tr = Transcript()
        self.log = QTextBrowser(self)
        self.log.setGeometry(LOG_RECT.toRect())
        self.log.setStyleSheet(
            "QTextBrowser{background: rgba(8,16,24,150); border:1px solid rgba(120,220,230,40);"
            " border-radius:10px; color:#cfe9ee; padding:8px 10px;}"
            "QScrollBar:vertical{background:transparent;width:6px;}"
            "QScrollBar::handle:vertical{background:rgba(120,220,230,90);border-radius:3px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}")
        self.log.setFont(QFont("Malgun Gothic", 9))
        self.log.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.log.setFocusPolicy(Qt.StrongFocus)
        self.log.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.log.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._render_log()
        self.log.verticalScrollBar()

        # 텍스트 입력(음성 대신 타이핑) — Enter로 전송
        self.entry = QLineEdit(self)
        self.entry.setGeometry(ENTRY_RECT.toRect())
        self.entry.setPlaceholderText("여기에 입력하고 Enter (음성 대신)")
        self.entry.setFont(QFont("Malgun Gothic", 9))
        self.entry.setStyleSheet(
            "QLineEdit{background: rgba(8,16,24,175); border:1px solid rgba(120,220,230,55);"
            " border-radius:8px; color:#e6f6f9; padding:4px 8px;}"
            "QLineEdit:focus{border:1px solid rgba(120,220,230,150);}")
        self.entry.returnPressed.connect(self.submit_text)
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

        self.poll = QTimer(self)
        self.poll.timeout.connect(self._poll_log)
        self.poll.start(400)

        self.watch = QTimer(self)
        self.watch.timeout.connect(self._watch_engine)
        self.watch.start(2000)

        self.remwatch = QTimer(self)
        self.remwatch.timeout.connect(self._poll_reminders)
        self.remwatch.start(15000)

        self.tray = QSystemTrayIcon(make_icon(C_LOADING), self)
        self.tray.setToolTip("음성비서")
        self.tray.setContextMenu(self._build_menu())
        self.tray.activated.connect(
            lambda r: self._toggle_visible() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()
        self._refresh_icon()

    # ---------- 메뉴 ----------
    def _build_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("설정…", self.open_settings)
        m.addAction("스피커 음소거" if not self._muted else "스피커 음소거 해제", self.toggle_mute)
        m.addAction("숨기기" if self.isVisible() else "보이기", self._toggle_visible)
        m.addSeparator()
        m.addAction("종료", self.quit_app)
        return m

    def contextMenuEvent(self, e):
        self.tray.setContextMenu(self._build_menu())
        self._build_menu().exec(e.globalPos())

    # ---------- 엔진 ----------
    def _watch_engine(self):
        if self.engine.running():
            if self._engine_error:
                self._engine_error = False
                self._refresh_icon()
            self._dead_since = None
            self.engine.external = self.engine.external and self.engine.proc is None
            return
        if self._dead_since is None:
            self._dead_since = time.time()
            return
        if time.time() - self._dead_since < 3:
            return
        limit = int(self.cfg["engine"].get("restart_limit", 3))
        if (getattr(self, "_meeting", None) is not None or getattr(self, "_meeting_starting", False)
                or getattr(self, "_translate", None) is not None or getattr(self, "_tr_starting", False)):
            return          # 회의 중에는 엔진을 올리지 않는다(ASR이 VRAM 사용)
        auto = bool(self.cfg["engine"].get("auto_restart", True))
        if auto and getattr(self, "_restarts", 0) < limit:
            self._restarts = getattr(self, "_restarts", 0) + 1
            self.engine.start()
            self._dead_since = None
        else:
            self._engine_error = True
            self._refresh_icon()

    def _refresh_icon(self):
        if self._engine_error:
            icon, tip = make_icon(C_ERROR), "엔진 오류 — 우클릭 → 설정 확인"
        elif self.tr.ready:
            icon, tip = make_icon(QColor(92, 224, 140)), "음성비서 — 준비됨"
        else:
            icon, tip = make_icon(C_LOADING), "음성비서 — 모델 로딩 중"
        self.tray.setIcon(icon)
        self.tray.setToolTip(tip)
        self.setWindowIcon(icon)

    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self)
        # 항상 위(오버레이 뒤로 숨지 않게) + 오버레이 옆에 배치
        dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        dlg.setModal(True)
        geo = self.frameGeometry()
        scr = QGuiApplication.primaryScreen().availableGeometry()
        right_x = geo.right() + 12
        if right_x + 520 > scr.right():
            right_x = max(scr.left() + 8, geo.left() - 520)
        dlg.move(right_x, max(scr.top() + 40, geo.top()))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        if dlg.exec() == QDialog.Accepted:
            self.cfg = dlg.result_config()
            voice_config.save(self.cfg)
            self._restarts = 0
            self._engine_error = False
            self.engine.restart()
            self._dead_since = None
            self._refresh_icon()



    def _kill_stale_asr(self):
        try:
            import meeting as _m
            n = _m.kill_stale_asr()
            if n:
                print(f"stale ASR reclaimed: {n}", flush=True)
        except Exception:
            pass

    # ---------- 양방향 번역 ----------
    def set_pair_lang(self, lang: str):
        """한국어 ↔ 상대 언어(zh|en) 선택 — 저장하고 세션에 즉시 반영."""
        lang = (lang or "zh").lower()
        if lang not in ("zh", "en"):
            return
        try:
            self.cfg.setdefault("translate", {})["pair_lang"] = lang
            voice_config.save(self.cfg)
        except Exception:
            pass
        s = getattr(self, "_translate", None)
        if s is not None:
            try:
                s.set_pair_lang(lang)
            except Exception:
                pass

    def open_translate_window(self):
        try:
            from translate_ui import TranslateWindow
        except Exception as exc:
            self.tr.entries.append(["assistant", f"[번역] 창 로드 실패: {exc}"])
            self._render_log()
            return
        w = getattr(self, "_tr_win", None)
        if w is None:
            w = TranslateWindow(self)
            self._tr_win = w
            g = self.geometry()
            w.move(g.right() + 12, g.top() + 30)
            w.show()
        else:
            w.show()
            w.raise_()
            w.activateWindow()
            if self._translate is not None:
                w.set_state("recording")
            elif self._tr_starting:
                w.set_state("preparing")
            elif w._state in ("idle",):
                pass
            return
        if self._translate is None and not self._tr_starting:
            self.prepare_translate()

    def prepare_translate(self):
        if self._translate is not None and self._translate.is_prepared():
            self.sig_tr_state.emit("ready")
            return
        if self._tr_starting:
            return
        self._tr_starting = True
        self.sig_tr_state.emit("preparing")

        def work():
            sess = None
            try:
                import translate as translate_mod
                sess = translate_mod.TranslateSession(
                    ROOT, self.cfg,
                    on_pair=self.sig_tr_pair.emit,
                    on_status=lambda s: None)
                self.engine.stop()          # ASR이 VRAM을 쓰도록 엔진 정지
                ok = sess.prepare()
            except Exception as exc:
                self._tr_starting = False
                self.sig_tr_saved.emit(f"[번역] 준비 실패: {exc}", "")
                self.engine.start()
                return
            self._tr_starting = False
            if ok:
                self._translate = sess
                self.sig_tr_state.emit("ready")
            else:
                self._translate = None
                self.sig_tr_saved.emit(f"[번역] 준비 실패: {sess.error}", "")
                self.engine.start()

        threading.Thread(target=work, daemon=True).start()

    def begin_translate(self):
        s = getattr(self, "_translate", None)
        if s is None or not s.is_prepared():
            self.prepare_translate()
            return
        if s.begin():
            self.sig_tr_state.emit("recording")
        else:
            self.sig_tr_saved.emit("[번역] 시작 실패", "")

    def stop_translate(self):
        s = getattr(self, "_translate", None)
        if not s:
            return
        self._translate = None
        self.sig_tr_state.emit("busy")

        def work():
            try:
                res = s.stop()
            except Exception as exc:
                res = {"dir": "", "pairs": 0, "error": str(exc)}
            msg = f"[번역] 저장 완료 — {res.get('pairs', 0)}쌍"
            if res.get("error"):
                msg += f" (오류: {res['error']})"
            self.sig_tr_saved.emit(msg, res.get("dir", ""))
            try:
                self.spk.start()
                if self.mic:
                    self.mic.start()
            except Exception:
                pass
            self.engine.start()

        threading.Thread(target=work, daemon=True).start()

    def cancel_translate(self):
        s = getattr(self, "_translate", None)
        self._translate = None
        if s is not None:
            def work():
                try:
                    s.abort()
                except Exception:
                    pass
                try:
                    self.spk.start()
                    if self.mic:
                        self.mic.start()
                except Exception:
                    pass
                self.engine.start()
            threading.Thread(target=work, daemon=True).start()
        elif not self.engine.running():
            self.engine.start()
        self.sig_tr_state.emit("idle")

    def _on_tr_pair(self, pair):
        w = getattr(self, "_tr_win", None)
        if w is not None:
            w.add_pair(pair)

    def _on_tr_state(self, state):
        w = getattr(self, "_tr_win", None)
        if w is not None:
            w.set_state(state)
        if state == "preparing":
            try:
                self.spk.stop()
                if self.mic:
                    self.mic.stop()
            except Exception:
                pass

    def _on_tr_saved(self, msg, folder):
        self.tr.entries.append(["assistant", msg])
        self._render_log()
        w = getattr(self, "_tr_win", None)
        if w is not None:
            w.set_state("idle")
            if folder:
                w.set_saved(folder)


    # ---------- 글 입력(타이핑) ----------
    def submit_text(self):
        txt = self.entry.text().strip()
        if not txt:
            return
        self.entry.clear()
        self._stop_typed()
        self._engine_flush()      # 텍스트 입력 = 즉시 정지 + 대기 큐 삭제
        self._tx_said = ""
        try:
            self._speaker = TextSpeaker("", self)
            self._speaker.start()          # 문장이 오는 즉시 합성 시작
        except Exception:
            self._speaker = None
        self.tr.entries.append(["user", txt])
        self._ty_buf = ""
        self._ty_open = False
        self._ty_waiting = True
        self._render_log()
        self._tt = TextTurn(txt, "michel-local", self)
        self._tt.sig_delta.connect(self._on_typed_delta)
        self._tt.sig_done.connect(self._on_typed_done)
        self._tt.sig_err.connect(self._on_typed_err)
        self._tt.start()

    def _on_typed_delta(self, piece: str) -> None:
        self._ty_buf = getattr(self, "_ty_buf", "") + piece
        if not getattr(self, "_ty_open", False):
            self.tr.entries.append(["assistant", ""])
            self._ty_open = True
        if self.tr.entries:
            self.tr.entries[-1][1] = re.sub(r"^\s*\[[^\]]{1,24}\]\s*", "", self._ty_buf)
        self._render_log()
        self._feed_typed_speech(piece)

    def _feed_typed_speech(self, piece: str) -> None:
        """스트리밍 조각에서 완성된 문장을 뽑아 TTS 큐에 넣는다."""
        sp = getattr(self, "_speaker", None)
        if sp is None:
            return
        buf = getattr(self, "_tx_said", "") + (piece or "")
        sents = re.findall(r"[^.!?…。！？]*[.!?…。！？]", buf)
        if not sents and len(buf) >= 12:
            # 긴 첫 문장 대기 방지: 쉼표에서 먼저 끊어 읽기 시작
            m2 = re.match(r"^(.*?[,，])\s*(.+)$", buf, re.S)
            if m2 and len(m2.group(1)) >= 8:
                sents = [m2.group(1)]
                buf = m2.group(2)
        if sents:
            used = "".join(sents)
            buf = buf[len(used):]
            for s in sents:
                if s.strip():
                    try:
                        sp.feed(s)
                    except Exception:
                        pass
        self._tx_said = buf

    def _on_typed_done(self, full: str) -> None:
        self._ty_open = False
        self._ty_waiting = False
        full = re.sub(r"^\s*\[[^\]]{1,24}\]\s*", "", full or "").strip()
        if full:
            if self.tr.entries and self.tr.entries[-1][0] == "assistant":
                self.tr.entries[-1][1] = full
            else:
                self.tr.entries.append(["assistant", full])
            self._render_log()
            sp = getattr(self, "_speaker", None)
            if sp is not None:
                rest = getattr(self, "_tx_said", "")
                if rest.strip():
                    try:
                        sp.feed(rest)
                    except Exception:
                        pass
                self._tx_said = ""
                try:
                    sp.finish()
                except Exception:
                    pass
            else:
                self._speaker = TextSpeaker(full, self)
                self._speaker.start()

    def _on_typed_err(self, msg: str) -> None:
        self._ty_open = False
        self._ty_waiting = False
        self.tr.entries.append(["assistant", f"[입력 오류] {msg}"])
        self._render_log()

    def _stop_typed(self) -> None:
        for attr in ("_tt", "_speaker"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.stop()
                    w.wait(1500)
                except Exception:
                    pass
            setattr(self, attr, None)
        self._ty_open = False

    # ---------- 문서 낭독기 ----------
    def open_reader_window(self):
        try:
            import importlib
            for _m in ("reader", "reader_ui"):
                if _m in sys.modules:
                    importlib.reload(sys.modules[_m])
            from reader_ui import ReaderWindow
        except Exception as exc:  # noqa: BLE001
            self.tr.entries.append(["assistant", f"[낭독기] 창 로드 실패: {exc}"])
            self._render_log()
            return
        w = getattr(self, "_rd_win", None)
        if w is None:
            w = ReaderWindow(self)
            self._rd_win = w
            g = self.geometry()
            w.move(g.right() + 12, g.top() + 30)
            w.show()
        else:
            w.reload_docs()
            w.show()
            w.raise_()
            w.activateWindow()

    def close_reader(self):
        w = getattr(self, "_rd_win", None)
        if w is not None:
            try:
                w.stop_play(silent=True)
                w.close()
            except Exception:
                pass
            self._rd_win = None

    # ---------- 회의록 ----------
    def open_meeting_window(self):
        try:
            from meeting_ui import MeetingWindow
        except Exception as exc:
            self.tr.entries.append(["assistant", f"[회의록] 창 로드 실패: {exc}"])
            self._render_log()
            return
        w = getattr(self, "_meet_win", None)
        if w is None:
            w = MeetingWindow(self)
            self._meet_win = w
            g = self.geometry()
            w.move(g.right() + 12, g.top() + 30)
            w.show()
        else:
            w.show()
            w.raise_()
            w.activateWindow()
        # 창이 뜨면 곧바로 ASR 준비 시작
        if getattr(self, "_meeting", None):
            if self._meeting.is_prepared():
                w.set_state("recording")
            else:
                w.set_state("preparing")
        elif self._meeting_starting:
            w.set_state("preparing")
        else:
            w.reset_for_new()
            self.prepare_meeting()

    def prepare_meeting(self):
        """ASR 서버만 올린다. 준비되면 ready 신호 → 창의 '회의 시작' 활성화."""
        if self._meeting is not None and self._meeting.is_prepared():
            self.sig_meeting_state.emit("ready")
            return
        if self._meeting_starting:
            return
        self._meeting_starting = True
        try:
            self.spk.stop()      # 엔진이 꺼지므로 루프백 캡처 불필요
            if self.mic:
                self.mic.stop()  # 회의 녹음기가 같은 마이크를 쓰므로 중복 캡처 제거
        except Exception:
            pass
        self.sig_meeting_state.emit("preparing")

        def work():
            sess = None
            try:
                import meeting as meeting_mod
                sess = meeting_mod.MeetingSession(
                    ROOT, self.cfg,
                    on_text=self.sig_meeting_text.emit,
                    on_status=lambda s: None)
                self.engine.stop()          # ASR이 VRAM을 쓰도록 엔진 정지
                ok = sess.prepare()
            except Exception as exc:
                self._meeting_starting = False
                self.sig_meeting_saved.emit(f"[회의록] 준비 실패: {exc}", "")
                self.engine.start()
                return
            self._meeting_starting = False
            if ok:
                self._meeting = sess
                self.sig_meeting_state.emit("ready")
            else:
                self._meeting = None
                self.sig_meeting_saved.emit(f"[회의록] 준비 실패: {sess.error}", "")
                self.engine.start()

        threading.Thread(target=work, daemon=True).start()

    def begin_meeting(self):
        """준비된 서버로 녹음 시작."""
        m = getattr(self, "_meeting", None)
        if not m:
            self.prepare_meeting()
            return
        if not m.is_prepared():
            self.prepare_meeting()
            return
        if m.begin():
            self.sig_meeting_state.emit("recording")
        else:
            self.sig_meeting_saved.emit("[회의록] 녹음 시작 실패", "")

    def cancel_meeting(self):
        """녹음 없이 창만 닫은 경우 — 서버 회수 후 엔진 복귀."""
        m = getattr(self, "_meeting", None)
        self._meeting = None
        if m is not None:
            def work():
                try:
                    m.abort()
                except Exception:
                    pass
                try:
                    self.spk.start()
                    if self.mic:
                        self.mic.start()
                except Exception:
                    pass
                self.engine.start()
            threading.Thread(target=work, daemon=True).start()
        elif not self.engine.running():
            self.engine.start()
        self.sig_meeting_state.emit("idle")

    def start_meeting(self):
        self.prepare_meeting()

    def toggle_meeting(self):
        if getattr(self, "_meeting", None):
            self.stop_meeting()
        else:
            self.open_meeting_window()

    def _on_meeting_text(self, line: str):
        self.tr.entries.append(["user", line])
        self._render_log()
        w = getattr(self, "_meet_win", None)
        if w is not None:
            w.append_line(line)

    def _on_meeting_state(self, state: str):
        w = getattr(self, "_meet_win", None)
        if w is not None:
            w.set_state(state)
        self._meeting_status_text = "회의 기록 중" if state == "recording" else ""
        self.update()

    def _on_meeting_saved(self, msg: str, folder: str):
        self.tr.entries.append(["assistant", msg])
        self._render_log()
        w = getattr(self, "_meet_win", None)
        if w is not None:
            w.set_state("idle")
            if folder:
                w.set_saved(folder)
        self._meeting_status_text = ""
        self.update()

    def stop_meeting(self):
        m = getattr(self, "_meeting", None)
        if not m:
            return
        self._meeting = None
        self.sig_meeting_state.emit("busy")

        def work():
            try:
                res = m.stop()
            except Exception as exc:
                res = {"dir": "", "lines": 0, "minutes": False, "error": str(exc)}
            d = res.get("dir", "")
            msg = f"[회의록] 저장 완료 — {res.get('lines', 0)}줄"
            if res.get("minutes"):
                msg += " · 요약 포함"
            if res.get("error"):
                msg += f" (오류: {res['error']})"
            if d:
                msg += f"\n{d}"
            self.sig_meeting_saved.emit(msg, d)
            try:
                self.spk.start()
                if self.mic:
                    self.mic.start()
            except Exception:
                pass
            self.engine.start()      # 엔진 복귀

        threading.Thread(target=work, daemon=True).start()

    # ---------- 위치/마우스 ----------
    def _center_on_screen(self):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.center() - QPoint(W // 2, H // 2))

    def _in_poly(self, pt) -> bool:
        dx, dy = pt.x() - HUD_CX, pt.y() - HUD_CY
        return (dx * dx + dy * dy) ** 0.5 <= HUD_R + 30

    def mousePressEvent(self, e):
        pt = e.position().toPoint()
        if e.button() != Qt.LeftButton:
            return
        if MUTE_BTN.contains(pt):
            self.toggle_mute()
            e.accept()
            return
        if MEET_BTN.contains(pt):
            self.open_meeting_window()
            e.accept()
            return
        if TR_BTN.contains(pt):
            self.open_translate_window()
            e.accept()
            return
        if RD_BTN.contains(pt):
            self.open_reader_window()
            e.accept()
            return
        if PHT_BTN.contains(pt):
            self.pick_photo("translate")
            e.accept()
            return
        if PHD_BTN.contains(pt):
            self.pick_photo("describe")
            e.accept()
            return
        if PHS_BTN.contains(pt):
            self.pick_photo("search")
            e.accept()
            return
        if LOG_RECT.contains(pt):      # 자막창은 스크롤/선택용
            return
        self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        e.accept()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()
        else:
            pt = e.position().toPoint()
            hv = MUTE_BTN.contains(pt)
            hm = MEET_BTN.contains(pt)
            ht = TR_BTN.contains(pt)
            hr = RD_BTN.contains(pt)
            hp1 = PHT_BTN.contains(pt)
            hp2 = PHD_BTN.contains(pt)
            hp3 = PHS_BTN.contains(pt)
            if (hv != self._hover_mute or hm != self._hover_meet
                    or ht != self._hover_tr or hr != self._hover_rd
                    or hp1 != self._hover_pht or hp2 != self._hover_phd
                    or hp3 != self._hover_phs):
                self._hover_mute, self._hover_meet = hv, hm
                self._hover_tr, self._hover_rd = ht, hr
                self._hover_pht, self._hover_phd, self._hover_phs = hp1, hp2, hp3
                self.update()
            _tip = None
            if hv:
                _tip = '음소거 해제' if self._muted else '음소거'
            elif hm:
                _tip = '회의록'
            elif ht:
                _tip = '양방향 번역'
            elif hr:
                _tip = '문서 낭독기'
            elif hp1:
                _tip = '사진 번역'
            elif hp2:
                _tip = '사진 설명'
            elif hp3:
                _tip = '사진 검색'
            if _tip != getattr(self, '_tip_now', None):
                self._tip_now = _tip
                if _tip:
                    QToolTip.showText(e.globalPosition().toPoint(), _tip, self)
                else:
                    QToolTip.hideText()

    def mouseReleaseEvent(self, e):
        self._drag = None

    # ---------- 동작 ----------
    def _speaker_volume(self):
        """설정된 스피커(없으면 Windows 기본) 엔드포인트의 볼륨 인터페이스."""
        from pycaw.pycaw import AudioUtilities
        want = (self.cfg["voice"].get("speaker_device") or "").strip()
        if want:
            for d in AudioUtilities.GetAllDevices():
                try:
                    name = (d.FriendlyName or "")
                    if want.lower() in name.lower() and int(getattr(d, "state", 1)) == 1:
                        return d.EndpointVolume, name
                except Exception:
                    continue
        return AudioUtilities.GetSpeakers().EndpointVolume, "기본 장치"

    def _speaker_volumes(self):
        """음소거 대상: 설정된 스피커 + Windows 기본 장치."""
        from pycaw.pycaw import AudioUtilities
        out = []
        want = (self.cfg["voice"].get("speaker_device") or "").strip()
        if want:
            for d in AudioUtilities.GetAllDevices():
                try:
                    if want.lower() in (d.FriendlyName or "").lower() and int(getattr(d, "state", 1)) == 1:
                        out.append((d.EndpointVolume, d.FriendlyName))
                        break
                except Exception:
                    continue
        try:
            out.append((AudioUtilities.GetSpeakers().EndpointVolume, "기본 장치"))
        except Exception:
            pass
        return out

    def toggle_mute(self):
        new = not self._muted
        self._muted = new          # UI 즉시 반영
        self.tray.setContextMenu(self._build_menu())
        self.update()

        def work():
            # Qt 메인 스레드는 COM이 STA로 고정돼 있어 pycaw 호출이 실패한다.
            # 별도 스레드에서 COM을 새로 초기화해야 한다.
            try:
                import comtypes
                comtypes.CoInitialize()
            except Exception:
                pass
            devices, sessions = [], 0
            t_start = time.time()
            try:
                from pycaw.pycaw import AudioUtilities
                # ① 기본 스피커부터 즉시(≈60ms) — 체감 지연 제거
                try:
                    AudioUtilities.GetSpeakers().EndpointVolume.SetMute(new, None)
                    devices.append("default")
                except Exception as exc:
                    print("default mute err:", exc, flush=True)
                # 출력 장치만: 기본 스피커 + 설정에 지정된 스피커 (마이크는 건드리지 않는다)
                targets = []
                try:
                    targets.append((AudioUtilities.GetSpeakers().EndpointVolume, "default"))
                except Exception:
                    pass
                want = (self.cfg["voice"].get("speaker_device") or "").strip()
                if want:
                    for d in AudioUtilities.GetAllDevices():
                        try:
                            if want.lower() in (d.FriendlyName or "").lower():
                                targets.append((d.EndpointVolume, d.FriendlyName[:24]))
                                break
                        except Exception:
                            continue
                for vol, name in targets:
                    try:
                        vol.SetMute(new, None)
                        devices.append(name)
                    except Exception:
                        continue
                for s in AudioUtilities.GetAllSessions():
                    p = s.Process
                    try:
                        if p and "speech" in (p.name() or "").lower():
                            s.SimpleAudioVolume.SetMute(new, None)
                            sessions += 1
                    except Exception:
                        continue
            except Exception as exc:
                print(f"mute error: {exc}", flush=True)
            print(f"mute={new} devices={devices} sessions={sessions} took={round((time.time()-t_start)*1000)}ms", flush=True)
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
        self.tray.setContextMenu(self._build_menu())

    def quit_app(self):
        try:
            self._stop_typed()
        except Exception:
            pass
        try:
            self.close_reader()
        except Exception:
            pass
        self.timer.stop()
        self.poll.stop()
        self.watch.stop()
        if self.mic:
            self.mic.stop()
        self.spk.stop()
        if getattr(self, "_meeting", None):
            try:
                self._meeting.stop()
            except Exception:
                pass
        self.engine.stop()          # 앱을 끄면 엔진도 끈다
        self.tray.hide()
        QApplication.quit()

    # ---------- 예약 알림 재생 ----------
    def _poll_reminders(self):
        """다리(8778)에 예약 알림 큐를 물어보고, 시간이 된 것은 소리로 읽는다."""
        try:
            with urllib.request.urlopen(BRIDGE + "/reminders/due", timeout=6) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
        except Exception:
            return
        for item in (data.get("due") or []):
            task = (item.get("task") or "알림").strip()
            line = f"{task} 하실 시간이야."
            if not self._muted:              # 음소거면 글만 남긴다
                self._speak(f"{line}")
            self.tr.entries.append(["assistant", f"[알림] {line}"])
            self._render_log()
            self._ack_reminder(item.get("id", ""))

    def _ack_reminder(self, rid: str):
        if not rid:
            return
        try:
            req = urllib.request.Request(
                BRIDGE + "/reminders/ack",
                data=json.dumps({"id": rid}).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=6).read()
        except Exception:
            pass

    def _speak(self, text: str):
        """Windows 음성으로 WAV를 만들고, 설정된 스피커로 재생한다(GPU 미사용)."""
        import tempfile
        import wave
        safe = (text or "").replace("'", "''")[:300]
        wav = os.path.join(tempfile.gettempdir(), f"michel_rem_{int(time.time() * 1000)}.wav")
        ps = ("Add-Type -AssemblyName System.Speech; "
              "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$v=$s.GetInstalledVoices()|Where-Object{$_.VoiceInfo.Culture.Name -like 'ko*'}|"
              "Select-Object -First 1; if($v){$s.SelectVoice($v.VoiceInfo.Name)}; $s.Rate=0; "
              f"$s.SetOutputToWaveFile('{wav}'); $s.Speak('" + safe + "'); $s.Dispose()")
        try:
            subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                           creationflags=0x08000000, timeout=30)
        except Exception as exc:
            print("speak synth failed:", exc, flush=True)
            return

        def _play():
            try:
                import soundcard as sc2
                with wave.open(wav, "rb") as w:
                    sr, ch = w.getframerate(), w.getnchannels()
                    raw = w.readframes(w.getnframes())
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if ch > 1:
                    arr = arr.reshape(-1, ch)
                want = (self.cfg["voice"].get("speaker_device") or "").strip()
                spk = None
                if want:
                    spk = next((s for s in sc2.all_speakers() if want.lower() in s.name.lower()), None)
                spk = spk or sc2.default_speaker()
                with spk.player(samplerate=sr, channels=ch) as pl:
                    pl.play(arr)
            except Exception as exc:
                print("play failed:", exc, flush=True)
            finally:
                try:
                    os.remove(wav)
                except OSError:
                    pass

        threading.Thread(target=_play, daemon=True).start()
    # ---------- 갱신 ----------
    def _engine_ready_port(self) -> bool:
        """엔진이 --port 8775 로 열리면 준비 완료(로그 파싱 실패 대비)."""
        now = time.time()
        if now - getattr(self, "_rdy_chk", 0.0) < 2.0:
            return getattr(self, "_rdy_val", False)
        self._rdy_chk = now
        ok = False
        try:
            import socket as _sock
            with _sock.create_connection(("127.0.0.1", 8775), timeout=0.4):
                ok = True
        except Exception:
            ok = False
        self._rdy_val = ok
        return ok

    def _tick(self):
        self._apply_photo_result()
        # 유휴 상태면 프레임을 낮춰 CPU를 아낀다(투명창 재그리기 비용 큼)
        try:
            if not self.tr.ready and self._engine_ready_port():
                self.tr.ready = True
                self.update()          # 배지 즉시 갱신(재그리기 서명과 무관하게)
                self._refresh_icon()
        except Exception:
            pass
        try:
            busy = self._state != "idle"
            want = 66 if busy else 125   # 대화중 15fps / 유휴 8fps
            if self.timer.interval() != want:
                self.timer.setInterval(want)
        except Exception:
            pass
        self._phase += 0.05
        tr_sess = getattr(self, "_translate", None)
        m = getattr(self, "_meeting", None)
        if tr_sess is not None and getattr(tr_sess, "level", None) is not None:
            mic_lv = float(tr_sess.level)
        elif m is not None and getattr(m, "level", None) is not None:
            mic_lv = float(m.level)      # 회의 녹음기 RMS 재사용
        else:
            mic_lv = self.mic.level if self.mic else 0.0
        k_m = 0.55 if mic_lv > self._lvl_mic else 0.10
        self._lvl_mic += (mic_lv - self._lvl_mic) * k_m
        ty_lvl = float(getattr(self, "_ty_level", 0.0) or 0.0)
        spk_lv = max(self.spk.level, ty_lvl)
        k_s = 0.60 if spk_lv > self._lvl_spk else 0.08
        self._lvl_spk += (spk_lv - self._lvl_spk) * k_s
        if getattr(self, '_photo_speaking', False):
            self._lvl_spk = max(self._lvl_spk, 0.32 + 0.48 * abs(math.sin(self._phase * 2.4)))

        # 말하는 중 판정: 로그 플래그 시점과 실제 재생 시점이 어긋나므로
        # 소리(스피커 레벨)를 1차 근거로 쓰되, '답변 대기/말하는 중'일 때만 인정한다.
        # (유튜브 등 바깥 소리에 배지가 반응하지 않도록)
        # 엔진 음소거 해제: 엔진이 실제로 조용해진 뒤(최소 1초, 최대 60초)
        try:
            if getattr(self, '_eng_muted', False):
                _held = time.time() - getattr(self, '_eng_mute_ts', 0.0)
                _quiet = (not self.tr.speaking) and self._lvl_spk < 0.03
                if (_held > 1.0 and _quiet) or _held > 60.0:
                    self._eng_mute(False)
        except Exception:
            pass
        # 엔진이 '사용자 발화'를 감지한 순간 → 우리 낭독은 양보(최신 입력 우선)
        try:
            _pu = bool(self.tr.pending_user)
            if _pu and not getattr(self, '_pu_prev', False) and (
                    getattr(self, '_ty_speaking', False) or getattr(self, '_ty_waiting', False)
                    or getattr(self, '_photo_speaking', False)):
                self._yield_to_engine()
            self._pu_prev = _pu
        except Exception:
            pass
        # ---- barge-in: 사용자 목소리일 때만 끊는다(스피커 누출은 비율로 배제) ----
        try:
            if self._lvl_spk > 0.05:      # 방금 소리가 나고 있었다
                if not getattr(self, '_spk_on', False):
                    self._spk_on = True
                    self._spk_start_ts = time.time()
                _mv = float(getattr(getattr(self, 'mic', None), 'level', 0.0) or 0.0)
                # [계측] 실제 값 기록(임계값 보정용)
                try:
                    if _mv > 0.10 and time.time() - getattr(self, '_mv_log_ts', 0.0) > 0.5:
                        self._mv_log_ts = time.time()
                        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'logs', 'mic_level.log'), 'a', encoding='utf-8') as _f:
                            _f.write(f'{time.strftime("%H:%M:%S")} spk={self._lvl_spk:.2f} mic={_mv:.2f}\n')
                except Exception:
                    pass
                # 재생 시작 300ms 는 무시(버퍼 여과) + 마이크가 재생보다 확실히 클 때만
                if (time.time() - getattr(self, '_spk_start_ts', 0.0) > 0.3
                        and _mv > 0.45 and _mv > 1.6 * max(0.05, self._lvl_spk)):
                    if not getattr(self, '_mic_loud_since', 0.0):
                        self._mic_loud_since = time.time()
                    elif (time.time() - self._mic_loud_since > 0.2
                          and time.time() - getattr(self, '_flush_ts', 0.0) > 1.0):
                        # 엔진은 자체 VAD가 취소한다(중복 취소 금지). 우리 낭독만 멈춘다.
                        self._flush_ts = time.time()
                        self._mic_loud_since = 0.0
                        self._photo_gen = getattr(self, '_photo_gen', 0) + 1
                        _ttx = getattr(self, '_tt', None)
                        if _ttx is not None:
                            try:
                                _ttx.stop()
                            except Exception:
                                pass
                        _sp = getattr(self, '_speaker', None)
                        if _sp is not None:
                            try:
                                _sp.stop()
                            except Exception:
                                pass
                else:
                    self._mic_loud_since = 0.0
            else:
                self._spk_on = False
                self._mic_loud_since = 0.0
        except Exception:
            pass
        loud = self._lvl_spk > 0.030
        answering = (self.tr.speaking or self.tr.pending_user
                     or getattr(self, '_photo_speaking', False)
                     or getattr(self, "_ty_waiting", False)
                     or getattr(self, "_ty_speaking", False))
        if loud and answering:
            self._speak_seen = time.time()
        hold = (time.time() - self._speak_seen) < 2.0

        if answering and (loud or hold):
            state = "speak"
        elif self._lvl_mic > 0.04:
            state = "listen"
        elif ((self.tr.pending_user and not getattr(self, '_pu_stale', False))
              or getattr(self, "_ty_waiting", False)):
            state = "think"
        else:
            state = "idle"
        # 로그가 15초 이상 안 움직이면 pending_user 를 낡은 값으로 본다(배지 고착 방지)
        _lc = getattr(self, '_log_change_ts', 0.0)
        if _lc and (time.time() - _lc) > 15.0:
            self._pu_stale = bool(self.tr.pending_user)
        elif _lc:
            self._pu_stale = False
        # 엔진 준비 전에는 배지를 '준비 중'으로 고정(다른 상태값이 이기지 않게)
        if not getattr(self.tr, 'ready', False):
            state = "idle"
            self._think_since = 0.0
        else:
            self._think_since = 0.0
        # 유휴 + 변화 없음이면 재그리기 생략(반투명 창 합성 비용 절감)
        sig = (state, round(self._lvl_mic, 2), round(self._lvl_spk, 2),
               self.tr.pending_user, self.tr.speaking, self.tr.ready,
               getattr(self, "_ty_waiting", False), getattr(self, "_ty_speaking", False))
        changed = (state != self._state) or (sig != getattr(self, "_sig", None))
        self._state = state
        self._sig = sig
        if changed or state != "idle":
            self.update()

    def _poll_log(self):
        if self.tr.poll():
            self._log_change_ts = time.time()
            self._render_log()
            self._refresh_icon()

    def _render_log(self):
        rows = self.tr.entries[-40:]
        html = []
        for role, text in rows:
            _img = None
            try:
                _m = re.search(r"@@(.+?)@@", text or "")
                if _m and os.path.isfile(_m.group(1)):
                    _img = _m.group(1)
                    text = (text or "").replace(_m.group(0), "").strip()
            except Exception:
                _img = None
            text = _clean_for_display(text or "").replace("<", "&lt;").replace(">", "&gt;")
            if _img:
                _url = "file:///" + _img.replace("\\", "/")
                html.append('<p style="margin:2px 0 2px 0;color:#7fd3ff;">'
                            + text + '</p><p style="margin:0 0 6px 0;"><img src="'
                            + _url + '" width="190"></p>')
                continue
            if role == "user":
                html.append(f'<p style="margin:2px 0 6px 0;color:#7fd3ff;">{text}</p>')
            else:
                html.append(f'<p style="margin:2px 0 6px 0;color:#f4c8dc;">{text}</p>')
        sb = self.log.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 24
        old_value = sb.value()
        self.log.setHtml("".join(html) or '<p style="color:#5b7178;">아직 대화 기록이 없어.</p>')
        # setHtml()은 스크롤을 맨 위로 되돌린다. 그대로 두면 다음 호출의 at_bottom 판정이
        # 항상 False가 되어 로그가 영원히 맨 위에 머문다 → 이전 상태를 복원한다.
        if at_bottom:
            sb.setValue(sb.maximum())
        else:
            sb.setValue(min(old_value, sb.maximum()))

    # ---------- 그리기 ----------
    def _state_style(self):
        if getattr(self, "_meeting", None):
            return QColor(255, 176, 64), getattr(self, "_meeting_status_text", "회의 기록 중"), "회의 기록 중"
        if not self.engine.running():
            return C_ERROR, "연결 끊김", "연결 끊김"
        if self._engine_error:
            return C_ERROR, "오류", "오류"
        if self._muted:
            return QColor(255, 92, 112), "음소거", "음소거"
        if not self.tr.ready and self._state == "idle":
            return C_LOADING, "준비 중", "로딩 중"
        return {"speak": (C_SPEAK, "말하는 중", "말하는 중"),
                "listen": (C_LISTEN, "듣는 중", "듣고 있습니다"),
                "think": (C_THINK, "생각 중", "생각 중"),
                "idle": (C_IDLE, "대기", "대기 중")}[self._state]

    # ---------- 사진 (OCR + 12B 비전) ----------
    def _mic_mute_later(self, sec: float = 1.5) -> None:
        """sec 초 뒤 마이크 복원(낭독 시작 구간만 차단)."""
        def work():
            time.sleep(max(0.2, sec))
            self._mic_mute(False)
        threading.Thread(target=work, daemon=True).start()

    def _mic_mute(self, on: bool) -> None:
        """기본 마이크를 음소거/복원(우리 낭독 중 스피커 소리가 엔진에 전사되는 것 방지)."""
        def work():
            try:
                import comtypes
                comtypes.CoInitialize()
                from pycaw.pycaw import AudioUtilities
                m = AudioUtilities.GetMicrophone()
                if m is not None:
                    m.EndpointVolume.SetMute(1 if on else 0, None)
            except Exception:
                pass
            finally:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass
        threading.Thread(target=work, daemon=True).start()

    def _eng_sessions(self):
        """엔진 프로세스 트리의 오디오 세션 볼륨 객체 목록."""
        import psutil
        from pycaw.pycaw import AudioUtilities

        pids = set()
        try:
            root = self.engine.root_pid()
        except Exception:
            root = None
        if root:
            pids.add(root)
            try:
                pids |= {c.pid for c in psutil.Process(root).children(recursive=True)}
            except Exception:
                pass
        vols = []
        for s in AudioUtilities.GetAllSessions():
            try:
                if s.Process is not None and s.Process.pid in pids:
                    vols.append(s.SimpleAudioVolume)
            except Exception:
                continue
        return vols

    def _eng_mute(self, on: bool) -> None:
        """엔진 오디오 세션 음소거/해제. 이전 상태를 저장하지 않고 매번 새로 조회한다.

        - on: 1로 설정하고 2초 뒤 자동 해제 예약(그 사이 새 요청이 있으면 무효)
        - off: 항상 SetMute(0) — 이미 풀려 있어도 안전
        """
        if not hasattr(self, "_mute_lock"):
            self._mute_lock = threading.Lock()
        if on:
            self._eng_muted = True
            self._eng_mute_ts = time.time()
            self._mute_gen = getattr(self, "_mute_gen", 0) + 1
        gen = getattr(self, "_mute_gen", 0)

        def work():
            with self._mute_lock:
                co = None
                try:
                    import comtypes as co
                    co.CoInitialize()
                except Exception:
                    co = None
                try:
                    for vol in self._eng_sessions():
                        try:
                            vol.SetMute(1 if on else 0, None)
                        except Exception as exc:
                            print(f"[eng_mute] SetMute 실패: {exc}", flush=True)
                except Exception as exc:
                    print(f"[eng_mute] 세션 조회 실패: {exc}", flush=True)
                finally:
                    if co is not None:
                        try:
                            co.CoUninitialize()
                        except Exception:
                            pass
            if not on and gen == getattr(self, "_mute_gen", 0):
                self._eng_muted = False

        threading.Thread(target=work, daemon=True).start()

        if on:
            def _auto_off():
                time.sleep(2.0)
                if gen == getattr(self, "_mute_gen", 0):
                    self._eng_mute(False)

            threading.Thread(target=_auto_off, daemon=True).start()

    def _speak_cancel(self) -> None:
        """진행/대기 중인 /speak 만 무효화(서버 응답은 유지)."""
        try:
            import urllib.request as _u
            body = json.dumps({"action": "speak_cancel"}).encode()
            _u.urlopen(_u.Request("http://127.0.0.1:8776/control", data=body,
                                  headers={"Content-Type": "application/json"}),
                       timeout=1.5).read()
        except Exception:
            pass

    def _yield_to_engine(self) -> None:
        """엔진이 사용자 발화를 감지했을 때 우리 낭독(타이핑·사진)만 양보한다."""
        for attr in ("_tt", "_speaker"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.stop()
                except Exception:
                    pass
        self._ty_waiting = False
        self._photo_gen = getattr(self, "_photo_gen", 0) + 1
        threading.Thread(target=self._speak_cancel, daemon=True).start()

    def _engine_flush(self) -> None:
        """엔진의 재생·대기 큐를 즉시 비운다(끊기 + 누적 턴 삭제)."""
        self._flush_ts = time.time()      # 폭주 방지: 호출 즉시 기록
        try:
            import urllib.request as _u
            body = json.dumps({"action": "cancel"}).encode()
            req = _u.Request("http://127.0.0.1:8776/control", data=body,
                             headers={"Content-Type": "application/json"})
            _u.urlopen(req, timeout=1.5).read()
            self._flush_ts = time.time()
        except Exception:
            pass

    def pick_photo(self, mode='translate'):
        # 커스텀 선택기(탐색기형: 폴더 진입·위로·드라이브·바로가기, 큰 아이콘, 지연 썸네일).
        # 윈도우 네이티브 대화상자는 이 앱(항상 위 Tool 창)에서 포커스를 못 잡고
        # 멈추거나 뒤로 숨는 문제가 있어 쓰지 않는다.
        from photo_picker import PhotoPicker
        try:
            start = getattr(self, '_photo_dir', '') or ''
            dlg = PhotoPicker(start)
            _g = self.geometry()
            dlg.move(_g.right() + 12, _g.top() + 30)
            ok = dlg.exec() == QDialog.Accepted
            path = dlg.selected_path()
            if path:
                self._photo_dir = os.path.dirname(path)
            self.raise_()
            if ok and path:
                self.ask_photo(path, mode)
        except Exception as e:
            self.tr.entries.append(['assistant', '사진 창 오류: ' + type(e).__name__ + ': ' + str(e)[:120]])
            self._render_log()

    def ask_photo(self, path, mode='translate'):
        self._yield_to_engine()
        threading.Thread(target=self._engine_flush, daemon=True).start()
        label = {'translate': '사진 번역', 'describe': '사진 설명', 'search': '사진 검색'}.get(mode, '사진')
        self.tr.entries.append(['user', '[' + label + '] ' + os.path.basename(path)
                                + ' @@' + path + '@@'])
        self.tr.entries.append(['assistant', '...'])
        self._render_log()
        self._photo_result = None
        threading.Thread(target=self._photo_worker, args=(path, mode), daemon=True).start()

    def _photo_worker(self, path, mode):
        import base64
        try:
            with open(path, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode()
            body = json.dumps({'image': b64, 'mode': mode}).encode()
            req = urllib.request.Request('http://<BC250>:8778/vision', data=body,
                                         headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=180) as r:
                d = json.load(r)
            ans = d.get('answer') or d.get('error') or ''
            if not d.get('ok'):
                ans = '실패: ' + str(ans)
        except Exception as e:
            ans = '실패: ' + type(e).__name__ + ': ' + str(e)
        self._photo_result = ans

    def _apply_photo_result(self):
        res = getattr(self, '_photo_result', None)
        if res is None:
            return
        self._photo_result = None
        if self.tr.entries and self.tr.entries[-1][0] == 'assistant' and self.tr.entries[-1][1] == '...':
            self.tr.entries[-1][1] = res
        else:
            self.tr.entries.append(['assistant', res])
        self._render_log()
        self._photo_speak(res)

    def _photo_speak(self, text):
        """엔진 TTS 낭독 — 짧은 조각으로 나누고 다음 조각을 미리 합성한다.
        (합성 속도 실측: 글자당 약 0.1초 → 200자 조각은 첫 소리까지 20초 걸림)"""
        _t = re.sub(r'@@.+?@@', ' ', text or '').strip()
        if not _t:
            return
        _parts = [p.strip() for p in re.split(r'(?<=[.!?。！？\n])\s*', _t) if p.strip()]
        pieces = []
        for p in _parts:
            while len(p) > 60:
                cut = max(p.rfind(' ', 18, 60), p.rfind(',', 18, 60), p.rfind('，', 18, 60), 40)
                pieces.append(p[:cut].strip())
                p = p[cut:].strip()
            if p:
                pieces.append(p)
        # 첫 조각은 더 짧게(25자) 쪼개 첫 소리를 앞당긴다
        if pieces and len(pieces[0]) > 14:
            f = pieces[0]
            cut = max(f.rfind(' ', 6, 14), f.rfind(',', 6, 14), 8)
            pieces = [f[:cut].strip(), f[cut:].strip()] + pieces[1:]
        pieces = [x for x in pieces if x]
        if not pieces:
            return

        self._photo_gen = getattr(self, '_photo_gen', 0) + 1
        _gen = self._photo_gen
        import queue
        q = queue.Queue(maxsize=3)

        def prod():
            try:
                import reader
                for pc in pieces:
                    if _gen != getattr(self, '_photo_gen', _gen):
                        q.put(None)
                        return
                    wav = reader.speak(pc)
                    a, sr = reader.read_wav(wav)
                    q.put((a, sr))
            except Exception:
                pass
            q.put(None)

        def play():
            try:
                self._mic_mute(True)
                self._mic_mute_later(1.5)
            except Exception:
                pass
            try:
                import soundcard as _sc
            except Exception:
                try:
                    self._speak(_t)
                except Exception:
                    pass
                return
            try:
                while True:
                    item = q.get()
                    if item is None:
                        break
                    if _gen != getattr(self, '_photo_gen', _gen):
                        break
                    a, sr = item
                    self._photo_speaking = True   # 실제 소리가 날 때부터 반응
                    with _sc.default_speaker().player(samplerate=sr, channels=1) as _sp:
                        _sp.play(a)
            except Exception:
                pass
            finally:
                self._photo_speaking = False
                self._lvl_spk = 0.0
                try:
                    self._mic_mute(False)
                except Exception:
                    pass
                self.update()

        threading.Thread(target=prod, daemon=True).start()
        threading.Thread(target=play, daemon=True).start()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if os.path.splitext(p)[1].lower() in ('.png', '.jpg', '.jpeg', '.bmp', '.webp'):
                self.ask_photo(p, 'translate')
                break
        e.acceptProposedAction()


    # ---------- 클립보드 붙여넣기(Ctrl+V) ----------
    def keyPressEvent(self, e):
        try:
            if e.matches(QKeySequence.Paste) and self._paste_image():
                e.accept()
                return
        except Exception:
            pass
        super().keyPressEvent(e)

    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.KeyPress and ev.matches(QKeySequence.Paste):
                if self._paste_image():
                    return True
        except Exception:
            pass
        return super().eventFilter(obj, ev)

    def _paste_image(self):
        try:
            md = QGuiApplication.clipboard().mimeData()
        except Exception:
            return False
        if md is None:
            return False
        try:
            if md.hasText() and getattr(self, 'entry', None) is not None and self.entry.hasFocus():
                return False   # 글자 붙여넣기는 입력창이 처리
        except Exception:
            pass
        if md.hasImage():
            img = QGuiApplication.clipboard().image()
            if not img.isNull():
                import tempfile
                try:
                    _td = tempfile.gettempdir()
                    _now = time.time()
                    for _fn in os.listdir(_td):
                        if _fn.startswith('michel_paste_') and _fn.endswith('.png'):
                            _fp = os.path.join(_td, _fn)
                            if _now - os.path.getmtime(_fp) > 3600:
                                os.remove(_fp)
                except Exception:
                    pass
                path = os.path.join(tempfile.gettempdir(), 'michel_paste_' + str(int(time.time())) + '.png')
                if img.save(path, 'PNG'):
                    self.ask_photo(path, 'describe')
                    return True
        if md.hasUrls():
            for u in md.urls():
                p2 = u.toLocalFile()
                if os.path.splitext(p2)[1].lower() in ('.png', '.jpg', '.jpeg', '.bmp', '.webp'):
                    self.ask_photo(p2, 'describe')
                    return True
        return False

    def _last_user(self):
        for role, text in reversed(self.tr.entries):
            if role == "user":
                return text
        return ""

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        col, badge_txt, _ = self._state_style()

        level = (self._lvl_spk if self._state == "speak" else
                 self._lvl_mic if self._state == "listen" else
                 0.18 + 0.10 * math.sin(self._phase * 0.7) if self._state == "think" else 0.12)

        # 배경 판(둥근 사각형, 아주 은은하게)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(4, 9, 15, 150))
        p.drawRoundedRect(QRectF(2, 2, W - 4, H - 4), 18, 18)
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 70), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(2, 2, W - 4, H - 4), 18, 18)

        # 바깥 글로우
        glow = QRadialGradient(HUD_CX, HUD_CY, HUD_R * 2.0)
        glow.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), 46 + int(90 * level)))
        glow.setColorAt(0.6, QColor(col.red(), col.green(), col.blue(), 12))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QRectF(HUD_CX - HUD_R * 2, HUD_CY - HUD_R * 2,
                             HUD_R * 4, HUD_R * 4))

        # 눈금 링 (60개)
        for i in range(60):
            a = 2 * math.pi * i / 60 + self._phase * 0.06
            long_tick = (i % 5 == 0)
            r1 = HUD_R + 14
            r2 = r1 + (9 if long_tick else 4)
            alpha = 150 if long_tick else 70
            pen = QPen(QColor(col.red(), col.green(), col.blue(), alpha))
            pen.setWidthF(1.4 if long_tick else 1.0)
            p.setPen(pen)
            p.drawLine(QPointF(HUD_CX + r1 * math.cos(a), HUD_CY + r1 * math.sin(a)),
                       QPointF(HUD_CX + r2 * math.cos(a), HUD_CY + r2 * math.sin(a)))

        # 동심원 2겹
        for rr, alpha, wdt in ((HUD_R + 4, 200, 1.6), (HUD_R - 16, 90, 1.0)):
            pen = QPen(QColor(col.red(), col.green(), col.blue(), alpha))
            pen.setWidthF(wdt)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(HUD_CX, HUD_CY), rr, rr)

        # 안쪽 원(파형 배경)
        inner = QRadialGradient(HUD_CX, HUD_CY, HUD_R * 0.72)
        inner.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), 26 + int(40 * level)))
        inner.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
        p.setPen(Qt.NoPen)
        p.setBrush(inner)
        p.drawEllipse(QPointF(HUD_CX, HUD_CY), HUD_R * 0.72, HUD_R * 0.72)

        # 파형 막대 (중앙)
        bars = 21
        span = HUD_R * 1.15
        bar_w = 5.0
        gap = span / bars
        p.setPen(Qt.NoPen)
        for i in range(bars):
            x = HUD_CX - span / 2 + gap * (i + 0.5)
            d = abs(i - bars // 2) / (bars / 2)
            shape = (1.0 - d * 0.75)
            wob = 0.55 + 0.45 * math.sin(self._phase * 2.3 + i * 0.55)
            hh = 8 + (HUD_R * 0.62) * level * shape * wob
            a = 235 - int(90 * d)
            p.setBrush(QColor(col.red(), col.green(), col.blue(), min(255, a)))
            p.drawRoundedRect(QRectF(x - bar_w / 2, HUD_CY - hh / 2, bar_w, hh), 2.5, 2.5)

        # 말풍선 (방금 들은 말) — 잠깐만 표시하고 사라진다(로그와 중복 방지)
        said = self._last_user()
        if said:
            if said != getattr(self, "_bubble_text", None):
                self._bubble_text = said
                self._bubble_at = time.time()
            age = time.time() - getattr(self, "_bubble_at", 0.0)
            if self._state == "listen" or age < 6.0:
                fade = 1.0 if self._state == "listen" or age < 4.0 else max(0.0, (6.0 - age) / 2.0)
                p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), int(110 * fade)), 1.2))
                p.setBrush(QColor(10, 22, 34, int(210 * fade)))
                p.drawRoundedRect(BUBBLE, 14, 14)
                p.setPen(QColor(214, 244, 250, int(235 * fade)))
                f = QFont("Malgun Gothic", 9)
                p.setFont(f)
                txt = said if len(said) <= 26 else said[:25] + "…"
                p.drawText(BUBBLE.adjusted(12, 0, -12, 0), Qt.AlignCenter, txt)

        # 상태 배지 (우상단)
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 150), 1.0))
        p.setBrush(QColor(8, 18, 28, 200))
        p.drawRoundedRect(BADGE, 13, 13)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        dot_x = BADGE.left() + 14
        p.drawEllipse(QPointF(dot_x, BADGE.center().y()), 3.2, 3.2)
        p.setPen(QColor(226, 244, 248, 230))
        p.setFont(QFont("Malgun Gothic", 8))
        p.drawText(BADGE.adjusted(24, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, badge_txt)

        # 스피커(음소거) 버튼 — 우하단, 배경 없이
        spk_col = QColor(255, 92, 112) if self._muted else (
            QColor(92, 224, 140) if self.tr.ready else QColor(140, 152, 160))
        if self._hover_mute:
            spk_col = spk_col.lighter(125)
        p.setPen(QPen(spk_col, 1.8))
        p.setBrush(Qt.NoBrush)
        cx, cy = MUTE_BTN.center().x(), MUTE_BTN.center().y()
        p.save()
        p.translate(cx, cy)
        p.scale(1.45, 1.45)
        p.translate(-cx, -cy)
        path = QPainterPath()
        path.moveTo(cx - 7, cy - 2.5)
        path.lineTo(cx - 3.5, cy - 2.5)
        path.lineTo(cx + 1, cy - 6)
        path.lineTo(cx + 1, cy + 6)
        path.lineTo(cx - 3.5, cy + 2.5)
        path.lineTo(cx - 7, cy + 2.5)
        path.closeSubpath()
        p.drawPath(path)
        if self._muted:
            p.setPen(QPen(spk_col, 1.8))
            p.drawLine(cx + 3, cy - 4, cx + 7, cy + 4)
            p.drawLine(cx + 7, cy - 4, cx + 3, cy + 4)
        else:
            p.setPen(QPen(spk_col, 1.6))
            p.drawArc(QRectF(cx + 1, cy - 5, 8, 10), -55 * 16, 110 * 16)
        p.restore()

        # 회의록 버튼 — 문서 아이콘
        meet_col = QColor(255, 176, 64) if getattr(self, "_meeting", None) else QColor(140, 152, 160)
        if self._hover_meet:
            meet_col = meet_col.lighter(125)
        mx, my = MEET_BTN.center().x(), MEET_BTN.center().y()
        p.save()
        p.translate(mx, my)
        p.scale(1.45, 1.45)
        p.translate(-mx, -my)
        p.setPen(QPen(meet_col, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(mx - 5.5, my - 7, 11, 14), 2, 2)
        p.setPen(QPen(meet_col, 1.4))
        p.drawLine(int(mx - 3), int(my - 3), int(mx + 3), int(my - 3))
        p.drawLine(int(mx - 3), int(my + 0.5), int(mx + 3), int(my + 0.5))
        p.drawLine(int(mx - 3), int(my + 4), int(mx + 1), int(my + 4))
        p.restore()

        # 번역 버튼 — 지구본
        tr_col = QColor(126, 200, 255) if getattr(self, "_translate", None) else QColor(140, 152, 160)
        if self._hover_tr:
            tr_col = tr_col.lighter(125)
        tx, ty = TR_BTN.center().x(), TR_BTN.center().y()
        p.save()
        p.translate(tx, ty)
        p.scale(1.35, 1.35)
        p.translate(-tx, -ty)
        p.setPen(QPen(tr_col, 1.7))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(tx, ty), 7.0, 7.0)
        p.drawLine(int(tx - 7), int(ty), int(tx + 7), int(ty))
        p.drawEllipse(QPointF(tx, ty), 3.0, 7.0)
        p.restore()

        # 문서 낭독기 버튼 — 펼친 책
        rd_col = QColor(190, 150, 255) if getattr(self, "_rd_win", None) else QColor(140, 152, 160)
        if self._hover_rd:
            rd_col = rd_col.lighter(125)
        rx, ry = RD_BTN.center().x(), RD_BTN.center().y()
        p.save()
        p.translate(rx, ry)
        p.scale(1.4, 1.4)
        p.translate(-rx, -ry)
        p.setPen(QPen(rd_col, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawLine(int(rx), int(ry - 6), int(rx), int(ry + 6))
        p.drawLine(int(rx), int(ry - 6), int(rx - 6), int(ry - 3))
        p.drawLine(int(rx - 6), int(ry - 3), int(rx - 6), int(ry + 5))
        p.drawLine(int(rx - 6), int(ry + 5), int(rx), int(ry + 6))
        p.drawLine(int(rx), int(ry - 6), int(rx + 6), int(ry - 3))
        p.drawLine(int(rx + 6), int(ry - 3), int(rx + 6), int(ry + 5))
        p.drawLine(int(rx + 6), int(ry + 5), int(rx), int(ry + 6))
        p.restore()

        # 사진 번역 — 카메라
        ph_col = QColor(120, 220, 200)
        if self._hover_pht:
            ph_col = ph_col.lighter(130)
        ax, ay = PHT_BTN.center().x(), PHT_BTN.center().y()
        p.save()
        p.translate(ax, ay)
        p.scale(1.35, 1.35)
        p.translate(-ax, -ay)
        p.setPen(QPen(ph_col, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(ax - 7, ay - 4.5, 14, 10.5), 2.5, 2.5)
        p.drawEllipse(QPointF(ax, ay + 0.7), 3.1, 3.1)
        p.drawLine(int(ax - 3.5), int(ay - 4.5), int(ax - 2), int(ay - 7))
        p.drawLine(int(ax - 2), int(ay - 7), int(ax + 2), int(ay - 7))
        p.drawLine(int(ax + 2), int(ay - 7), int(ax + 3.5), int(ay - 4.5))
        p.restore()

        # 사진 설명 — 액자(산/해)
        pd_col = QColor(255, 200, 120)
        if self._hover_phd:
            pd_col = pd_col.lighter(130)
        bx, by = PHD_BTN.center().x(), PHD_BTN.center().y()
        p.save()
        p.translate(bx, by)
        p.scale(1.35, 1.35)
        p.translate(-bx, -by)
        p.setPen(QPen(pd_col, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(bx - 7, by - 6, 14, 12), 2.0, 2.0)
        p.drawLine(int(bx - 6), int(by + 4), int(bx - 2), int(by - 1))
        p.drawLine(int(bx - 2), int(by - 1), int(bx + 1.5), int(by + 2.5))
        p.drawLine(int(bx + 1.5), int(by + 2.5), int(bx + 4), int(by + 4))
        p.drawEllipse(QPointF(bx + 3.2, by - 2.6), 1.5, 1.5)
        p.restore()

        # 사진 검색 — 돋보기
        ps_col = QColor(190, 210, 255)
        if self._hover_phs:
            ps_col = ps_col.lighter(130)
        sx, sy = PHS_BTN.center().x(), PHS_BTN.center().y()
        p.save()
        p.translate(sx, sy)
        p.scale(1.3, 1.3)
        p.translate(-sx, -sy)
        p.setPen(QPen(ps_col, 1.7))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(sx - 1.2, sy - 1.2), 5.2, 5.2)
        p.drawLine(int(sx + 2.6), int(sy + 2.6), int(sx + 6.4), int(sy + 6.4))
        p.restore()

        # 아이콘 호버 툴팁
        _tips = [
            (MUTE_BTN, '음소거 해제' if self._muted else '음소거', self._hover_mute),
            (MEET_BTN, '회의록', self._hover_meet),
            (TR_BTN, '양방향 번역', self._hover_tr),
            (RD_BTN, '문서 낭독기', self._hover_rd),
            (PHT_BTN, '사진 번역', self._hover_pht),
            (PHD_BTN, '사진 설명', self._hover_phd),
            (PHS_BTN, '사진 검색', self._hover_phs),
        ]
        for _r, _name, _hov in _tips:
            if not _hov:
                continue
            p.setFont(QFont('Malgun Gothic', 8))
            _fm = p.fontMetrics()
            _tw = _fm.horizontalAdvance(_name) + 16
            _th = 20.0
            _tx = min(max(6.0, _r.center().x() - _tw / 2.0), W - _tw - 6)
            _ty = _r.top() - _th - 6
            _tip = QRectF(_tx, _ty, _tw, _th)
            p.setPen(QPen(QColor(120, 150, 175, 170), 1))
            p.setBrush(QColor(8, 13, 20, 238))
            p.drawRoundedRect(_tip, 6, 6)
            p.setPen(QColor(232, 242, 250, 240))
            p.drawText(_tip, Qt.AlignCenter, _name)

def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("MichelVoice")
    # 단일 인스턴스 — 중복 실행되면 알림이 두 번 말한다
    guard = QSharedMemory("MichelVoiceOverlay")
    if not guard.create(1):
        print("already running — exit", flush=True)
        return 0
    w = Overlay()
    w.show()
    print(f"overlay v8 up | engine:{'adopted' if w.engine.external else 'started'} "
          f"| mic:{"off" if w.mic is None else (w.mic.error or "ok")} | spk:{w.spk.error or 'ok'}", flush=True)
    auto_quit = os.environ.get("OVERLAY_AUTOQUIT", "").strip()
    if auto_quit.isdigit():
        QTimer.singleShot(int(auto_quit) * 1000, w.quit_app)
        print(f"auto-quit in {auto_quit}s", flush=True)
    sys.exit(app.exec())
    return 0


if __name__ == "__main__":
    main()
