# -*- coding: utf-8 -*-
r"""양방향 번역 세션 — 단일 마이크 자동 언어감지.

흐름: 마이크 VAD → ASR(자동 언어) → 스크립트로 언어 판별(한글/한자)
      → 반대 언어로 번역(bc-250 다리 /translate) → on_pair 콜백

엔진(비서)이 꺼진 상태에서만 동작한다(ASR이 VRAM 사용).
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import queue
import re
import subprocess
import threading
import time
import urllib.request
import wave

import numpy as np
import soundcard as sc

SR = 16000
BLOCK = 512
SILENCE_BLOCKS = 30          # 1.0초
MIN_SPEECH_BLOCKS = 16       # 0.5초
SPEECH_RMS = 0.010
MAX_CHUNK_SEC = 6            # 번역은 짧게 끊어야 반응이 빠르다
ASR_PORT = 8779

HANGUL = re.compile(r"[\uac00-\ud7a3]")
HAN = re.compile(r"[\u4e00-\u9fff]")
LATIN = re.compile(r"[A-Za-z]")


def kill_stale_asr() -> int:
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
           "Where-Object {$_.CommandLine -match 'asr_server'} | "
           "ForEach-Object { Stop-Process -Id $_.ProcessId -Force; $_.ProcessId }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                           capture_output=True, text=True, timeout=60)
        return len([x for x in (r.stdout or "").split() if x.strip().isdigit()])
    except Exception:
        return 0


def _pcm_to_wav(audio: np.ndarray) -> bytes:
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes())
    return bio.getvalue()


def detect_lang(text: str) -> str:
    """한글/한자/라틴 글자 수로 언어 판별(ko/zh/en). 애매하면 ko."""
    t = text or ""
    ko = len(HANGUL.findall(t))
    zh = len(HAN.findall(t))
    en = len(LATIN.findall(t))
    if ko >= zh and ko >= en and ko > 0:
        return "ko"
    if zh >= en and zh > 0:
        return "zh"
    if en > 0:
        return "en"
    return "ko"


class TranslateSession:
    def __init__(self, root: str, cfg: dict, on_pair=None, on_status=None):
        self.root = root
        self.cfg = cfg
        self.on_pair = on_pair or (lambda p: None)
        self.on_status = on_status or (lambda s: None)
        self.level = 0.0
        self.pairs: list[dict] = []
        self.error = ""
        self.stats = {"chunks": 0, "asr_sec": 0.0, "tr_sec": 0.0}
        self._stop = threading.Event()
        self._q: queue.Queue = queue.Queue()
        self._server = None
        self._rec_thread = None
        self._asr_thread = None
        self.dir = None
        t = cfg.get("translate", {}) or {}
        self.bridge = (t.get("bridge_url") or "http://<BC250>:8778/translate").rstrip("/")
        self.pair_lang = (t.get("pair_lang") or "zh").lower()   # 한국어 ↔ (zh|en)

    # ---------- ASR 서버 ----------
    def prepare(self) -> bool:
        if self.is_prepared():
            return True
        py = os.path.join(self.root, ".venv", "Scripts", "python.exe")
        script = os.path.join(self.root, "core", "asr_server.py")
        if not os.path.exists(script):
            script = os.path.join(self.root, "asr_server.py")
        model = os.path.join(self.root, "models", "Qwen3-ASR-1.7B-hf")
        if not (os.path.exists(py) and os.path.exists(script) and os.path.isdir(model)):
            self.error = "ASR 서버 파일/모델 없음"
            return False
        if kill_stale_asr():
            time.sleep(2)
        self.on_status("ASR 준비 중…")
        log = open(os.path.join(self.root, "logs", "_asr_server.log"), "w", encoding="utf-8", errors="replace")
        self._server = subprocess.Popen(
            [py, "-u", script, "--model", model, "--port", str(ASR_PORT), "--prompt", ""],
            cwd=self.root, stdout=log, stderr=subprocess.STDOUT,
            creationflags=0x08000000 | 0x00000200, close_fds=True)
        t0 = time.time()
        while time.time() - t0 < 150:
            if self._server.poll() is not None:
                self.error = "ASR 서버가 종료됨"
                return False
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{ASR_PORT}/health", timeout=3) as r:
                    if json.loads(r.read().decode()).get("ok"):
                        return True
            except Exception:
                time.sleep(2)
        self.error = "ASR 준비 시간 초과"
        return False

    def set_pair_lang(self, lang: str):
        """한국어 ↔ 상대 언어(zh|en) 선택."""
        lang = (lang or "zh").lower()
        if lang in ("zh", "en"):
            self.pair_lang = lang

    def is_prepared(self) -> bool:
        return self._server is not None and self._server.poll() is None

    def _stop_server(self):
        if self._server and self._server.poll() is None:
            subprocess.run(f"taskkill /F /T /PID {self._server.pid}", shell=True,
                           capture_output=True, creationflags=0x08000000)
        self._server = None
        for _ in range(3):
            time.sleep(1.2)
            if not kill_stale_asr():
                return

    # ---------- 전사/번역 ----------
    def _transcribe(self, wav: bytes) -> str:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{ASR_PORT}/transcribe?language=auto",
                                         data=wav, headers={"Content-Type": "audio/wav"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return (json.loads(r.read().decode()).get("text") or "").strip()
        except Exception as exc:
            self.error = f"전사 실패: {exc}"
            return ""

    def _translate(self, text: str, target: str) -> str:
        body = json.dumps({"text": text, "target": target}).encode()
        try:
            req = urllib.request.Request(self.bridge, data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            return (d.get("translation") or "").strip()
        except Exception as exc:
            self.error = f"번역 실패: {exc}"
            return ""

    # ---------- 시작/종료 ----------
    def begin(self) -> bool:
        if not self.is_prepared():
            return False
        if self._rec_thread is not None and self._rec_thread.is_alive():
            return True
        if not self.dir:
            now = dt.datetime.now()
            self.dir = os.path.join(self.root, "translate", now.strftime("%Y-%m-%d_%H%M"))
            os.makedirs(self.dir, exist_ok=True)
        self._stop.clear()
        self._asr_thread = threading.Thread(target=self._asr_loop, daemon=True)
        self._asr_thread.start()
        self._rec_thread = threading.Thread(target=self._record_loop, daemon=True)
        self._rec_thread.start()
        self.on_status("번역 중")
        return True

    def _record_loop(self):
        max_blocks = int(MAX_CHUNK_SEC * SR / BLOCK)
        try:
            mic = sc.default_microphone()
            with mic.recorder(samplerate=SR, channels=1) as rec:
                buf: list[np.ndarray] = []
                speaking = False
                silence = 0
                while not self._stop.is_set():
                    frame = rec.record(numframes=BLOCK)
                    if frame is None or len(frame) == 0:
                        continue
                    pcm = np.clip(np.asarray(frame, dtype=np.float32).reshape(-1), -1.0, 1.0)
                    rms = float(np.sqrt(np.mean(np.square(pcm))))
                    self.level = self.level * 0.6 + min(1.0, rms * 8.0) * 0.4
                    if rms >= SPEECH_RMS:
                        speaking = True
                        silence = 0
                        buf.append(pcm)
                    elif speaking:
                        silence += 1
                        buf.append(pcm)
                        if silence >= SILENCE_BLOCKS:
                            self._push(buf)
                            buf, speaking, silence = [], False, 0
                            continue
                    if speaking and len(buf) >= max_blocks:
                        self._push(buf)
                        buf, silence = [], 0
                if buf:
                    self._push(buf)
        except Exception as exc:
            self.error = f"마이크 실패: {exc}"
        finally:
            self.level = 0.0

    def _push(self, chunks):
        if len(chunks) < MIN_SPEECH_BLOCKS:
            return
        audio = np.concatenate(chunks)
        if len(audio) < SR * 0.4:
            return
        if float(np.sqrt(np.mean(np.square(audio)))) < 0.006:
            return
        self._q.put(audio)

    def _asr_loop(self):
        while not self._stop.is_set() or not self._q.empty():
            try:
                audio = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            t0 = time.time()
            text = self._transcribe(_pcm_to_wav(audio))
            self.stats["chunks"] += 1
            self.stats["asr_sec"] += time.time() - t0
            if not text:
                continue
            src = detect_lang(text)
            target = self.pair_lang if src == "ko" else "ko"
            t1 = time.time()
            out = self._translate(text, target)
            self.stats["tr_sec"] += time.time() - t1
            pair = {"ts": dt.datetime.now().strftime("%H:%M:%S"), "src": src,
                    "target": target, "text": text, "translation": out}
            self.pairs.append(pair)
            try:
                self.on_pair(pair)
            except Exception:
                pass

    def _shutdown(self):
        self._stop.set()
        for th in (self._rec_thread, self._asr_thread):
            if th is not None and th.is_alive():
                th.join(timeout=8 if th is self._rec_thread else 300)
        self._rec_thread = self._asr_thread = None
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        self.level = 0.0
        self._stop_server()

    def abort(self):
        self._shutdown()

    def stop(self) -> dict:
        self._shutdown()
        self._save()
        return {"dir": self.dir, "pairs": len(self.pairs), "error": self.error, "stats": self.stats}

    def _save(self):
        if not self.dir:
            return
        try:
            path = os.path.join(self.dir, "translate.txt")
            with open(path, "w", encoding="utf-8") as f:
                for p in self.pairs:
                    f.write(f"[{p['ts']}] ({p['src']}) {p['text']}\n")
                    f.write(f"          ({p['target']}) {p['translation']}\n")
        except OSError as exc:
            self.error = f"저장 실패: {exc}"
