# -*- coding: utf-8 -*-
r"""회의 모드 v4 — 마이크/시스템 소리를 '따로' 전사(믹싱 제거) + 낮은 지연 + 확실한 종료.

저장: meetings\<날짜_시각>\{audio.wav(마이크), system.wav(시스템), transcript.txt, minutes.md, meta.json}
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import queue
import subprocess
import threading
import time
import urllib.request
import wave

import numpy as np
import soundcard as sc

SR = 16000
BLOCK = 512
SILENCE_BLOCKS = 30          # ~1.0초
MIN_SPEECH_BLOCKS = 20       # 0.64초 이상만 문장으로 인정(짧은 잡음 차단)
SPEECH_RMS_MIC = 0.010
SPEECH_RMS_SYS = 0.006       # 시스템 소리는 작게 깔려도 잡도록
MAX_CHUNK_SEC = 8
ASR_PORT = 8779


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


class _Down:
    """고정 샘플레이트 스트림을 16k로 내리는 어댑터(상태 유지 FIR).

    * WASAPI 루프백은 16k 요청에 엉뚱한 데이터를 준다(전사 환각) → 48k로 받는다.
    * 블록마다 FIR을 새로 걸면 경계에서 끊겨(clicks) 전사가 망가진다
      → 필터 상태와 데시메이션 위상을 블록 간에 이어준다.
    """

    def __init__(self, rec, factor: int):
        self.rec = rec
        self.factor = max(1, int(factor))
        self._h = _lowpass_taps(self.factor)
        self._state = np.zeros(self._h.size - 1, dtype=np.float32)
        self._count = 0

    def record(self, numframes: int = 512):
        data = self.rec.record(numframes=numframes * self.factor)
        if data is None or len(data) == 0:
            return data
        if getattr(data, "ndim", 1) > 1:
            data = data.mean(axis=1)
        x = np.asarray(data, dtype=np.float32)
        if self.factor == 1:
            return x
        x = np.concatenate([self._state, x])
        if x.size < self._h.size:
            self._state = x
            return np.zeros(0, dtype=np.float32)
        y = np.convolve(x, self._h, mode="valid")
        self._state = x[-(self._h.size - 1):]
        start = (-self._count) % self.factor
        out = y[start::self.factor]
        self._count += y.size
        return out.astype(np.float32)


def _lowpass_taps(factor: int, taps: int = 63) -> np.ndarray:
    """factor 배 데시메이션용 안티앨리어스 FIR(창 함수 적용 sinc)."""
    f0 = 0.5 / factor * 0.92          # 새 나이퀴스트의 92%까지만 통과
    n = np.arange(taps) - (taps - 1) / 2.0
    h = 2 * f0 * np.sinc(2 * f0 * n)
    h *= np.hamming(taps)
    return h / np.sum(h)


def _decimate(a: np.ndarray, h: np.ndarray, factor: int) -> np.ndarray:
    if a.size < h.size:
        return a[::factor].astype(np.float32)
    y = np.convolve(a, h, mode="same")
    return y[::factor].astype(np.float32)


def _pcm_to_wav(audio: np.ndarray) -> bytes:
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes())
    return bio.getvalue()


class MeetingSession:
    def __init__(self, root: str, cfg: dict, on_text=None, on_status=None):
        self.root = root
        self.cfg = cfg
        self.on_text = on_text or (lambda t: None)
        self.on_status = on_status or (lambda s: None)
        self.dir = None
        self.transcript: list[str] = []
        self.level = 0.0
        self.include_system_audio = bool(cfg.get("meeting", {}).get("include_system_audio", False))
        self.mark_system = bool(cfg.get("meeting", {}).get("mark_system_lines", False))
        self.stats = {"chunks": 0, "asr_sec": 0.0, "audio_sec": 0.0, "sys_chunks": 0}
        self._stop = threading.Event()
        self._q: queue.Queue = queue.Queue()
        self._server = None
        self._recorder_thread = None
        self._asr_thread = None
        self._sys_thread = None
        self.started_at = None
        self.error = ""

    # ---------- ASR 서버 ----------
    def _start_server(self) -> bool:
        py = os.path.join(self.root, ".venv", "Scripts", "python.exe")
        script = os.path.join(self.root, "core", "asr_server.py")
        if not os.path.exists(script):
            script = os.path.join(self.root, "asr_server.py")
        model = os.path.join(self.root, "models", "faster-whisper-large-v3-turbo")
        if not (os.path.exists(py) and os.path.exists(script) and os.path.isdir(model)):
            self.error = "ASR 서버 파일/모델을 찾을 수 없음"
            return False
        if kill_stale_asr():
            time.sleep(2)
        log = open(os.path.join(self.root, "logs", "_asr_server.log"), "w", encoding="utf-8", errors="replace")
        self._server = subprocess.Popen(
            [py, "-u", script, "--model", model, "--port", str(ASR_PORT), "--prompt", "", "--compute-type", "int8_float16", "--beam", "1"],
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
        self.error = "ASR 서버 준비 시간 초과"
        return False

    def _stop_server(self):
        if self._server and self._server.poll() is None:
            subprocess.run(f"taskkill /F /T /PID {self._server.pid}", shell=True,
                           capture_output=True, creationflags=0x08000000)
        self._server = None
        for _ in range(3):
            time.sleep(1.2)
            if not kill_stale_asr():
                return

    def _transcribe(self, wav_bytes: bytes) -> str:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{ASR_PORT}/transcribe", data=wav_bytes,
                                         headers={"Content-Type": "audio/wav"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return (json.loads(r.read().decode()).get("text") or "").strip()
        except Exception as exc:
            self.error = f"전사 실패: {exc}"
            return ""

    # ---------- 준비/시작 ----------
    def prepare(self) -> bool:
        if self.is_prepared():
            return True
        self.on_status("회의 ASR 준비 중…")
        return self._start_server()

    def is_prepared(self) -> bool:
        return self._server is not None and self._server.poll() is None

    def begin(self) -> bool:
        if not self.is_prepared():
            return False
        if self._recorder_thread is not None and self._recorder_thread.is_alive():
            return True
        try:
            self.include_system_audio = bool(self.cfg.get("meeting", {}).get("include_system_audio", False))
        except Exception:
            pass
        if not self.dir:
            now = dt.datetime.now()
            self.dir = os.path.join(self.root, "meetings", now.strftime("%Y-%m-%d_%H%M"))
            os.makedirs(self.dir, exist_ok=True)
            self.started_at = now
        self._stop.clear()
        self._asr_thread = threading.Thread(target=self._asr_loop, daemon=True)
        self._asr_thread.start()
        if self.include_system_audio:
            self._start_sys()
        self._recorder_thread = threading.Thread(target=self._record_loop, daemon=True)
        self._recorder_thread.start()
        self.on_status("회의 기록 중")
        return True

    def start(self) -> bool:
        return self.prepare() and self.begin()

    def _start_sys(self):
        if self._sys_thread is not None and self._sys_thread.is_alive():
            return
        self._sys_thread = threading.Thread(target=self._sys_loop, daemon=True)
        self._sys_thread.start()

    def set_system_audio(self, val: bool):
        self.include_system_audio = bool(val)
        if val and self._recorder_thread is not None and self._recorder_thread.is_alive():
            self._start_sys()

    def abort(self):
        self._shutdown()

    # ---------- 캡처(공통 VAD) ----------
    def _capture(self, rec, wav_path: str, tag: str):
        thr = SPEECH_RMS_SYS if tag == "sys" else SPEECH_RMS_MIC
        max_blocks = int(MAX_CHUNK_SEC * SR / BLOCK)
        master = wave.open(wav_path, "wb")
        master.setnchannels(1)
        master.setsampwidth(2)
        master.setframerate(SR)
        try:
            buf: list[np.ndarray] = []
            speaking = False
            silence = 0
            while not self._stop.is_set():
                frame = rec.record(numframes=BLOCK)
                if frame is None or len(frame) == 0:
                    continue
                if getattr(frame, "ndim", 1) > 1:
                    frame = frame.mean(axis=1)
                pcm = np.clip(np.asarray(frame, dtype=np.float32).reshape(-1), -1.0, 1.0)
                if pcm.size == 0:
                    continue
                master.writeframes((pcm * 32767).astype(np.int16).tobytes())
                rms = float(np.sqrt(np.mean(np.square(pcm))))
                if tag == "mic":
                    self.level = self.level * 0.6 + min(1.0, rms * 8.0) * 0.4
                if rms >= thr:
                    speaking = True
                    silence = 0
                    buf.append(pcm)
                elif speaking:
                    silence += 1
                    buf.append(pcm)
                    if silence >= SILENCE_BLOCKS:
                        self._push(buf, tag)
                        buf, speaking, silence = [], False, 0
                        continue
                if speaking and len(buf) >= max_blocks:
                    self._push(buf, tag)
                    buf, silence = [], 0
            if buf:
                self._push(buf, tag)
        finally:
            if tag == "mic":
                self.level = 0.0
            try:
                master.close()
            except Exception:
                pass

    def _record_loop(self):
        try:
            mic = sc.default_microphone()
            with mic.recorder(samplerate=SR, channels=1) as rec:
                self._capture(rec, os.path.join(self.dir, "audio.wav"), "mic")
        except Exception as exc:
            self.error = f"마이크 실패: {exc}"
            self.level = 0.0

    def _sys_loop(self):
        try:
            spk = sc.default_speaker()
            lb = sc.get_microphone(id=str(spk.name), include_loopback=True)
            rate = int(getattr(spk, "samplerate", 48000) or 48000)
            if rate % SR:
                rate = 48000
            with lb.recorder(samplerate=rate, channels=2) as rec:
                self._capture(_Down(rec, rate // SR), os.path.join(self.dir, "system.wav"), "sys")
        except Exception as exc:
            self.error = f"시스템 소리 실패: {exc}"

    def _push(self, chunks, tag: str):
        if len(chunks) < MIN_SPEECH_BLOCKS:
            return
        audio = np.concatenate(chunks)
        if len(audio) < SR * 0.4:
            return
        # 무음/잡음 덩어리는 보내지 않는다(모델이 프롬프트를 읽어버리는 환각 방지)
        thr = 0.004 if tag == "sys" else 0.006
        if float(np.sqrt(np.mean(np.square(audio)))) < thr:
            return
        self._q.put((tag, audio))

    def _asr_loop(self):
        while not self._stop.is_set() or not self._q.empty():
            try:
                tag, audio = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            t0 = time.time()
            text = self._transcribe(_pcm_to_wav(audio))
            self.stats["chunks"] += 1
            self.stats["asr_sec"] += time.time() - t0
            self.stats["audio_sec"] += len(audio) / SR
            if tag == "sys":
                self.stats["sys_chunks"] += 1
            if text:
                prefix = "[외부] " if (tag == "sys" and self.mark_system) else ""
                line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {prefix}{text}"
                self.transcript.append(line)
                try:
                    self.on_text(line)
                except Exception:
                    pass

    # ---------- 종료 ----------
    def _shutdown(self):
        self._stop.set()
        for th, name in ((self._recorder_thread, "recorder"), (self._sys_thread, "sys"), (self._asr_thread, "asr")):
            if th is not None and th.is_alive():
                th.join(timeout=8 if name != "asr" else 300)
        self._recorder_thread = self._sys_thread = self._asr_thread = None
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        self.level = 0.0
        self._stop_server()

    def alive_threads(self) -> dict:
        return {"recorder": bool(self._recorder_thread and self._recorder_thread.is_alive()),
                "asr": bool(self._asr_thread and self._asr_thread.is_alive()),
                "sys": bool(self._sys_thread and self._sys_thread.is_alive())}

    def stop(self) -> dict:
        self._shutdown()
        minutes, err = self._summarize()
        self._save(minutes, err)
        return {"dir": self.dir, "lines": len(self.transcript), "minutes": bool(minutes),
                "error": err or self.error, "stats": self.stats}

    # ---------- 요약/저장 ----------
    def _summarize(self) -> tuple[str, str]:
        if not self.transcript:
            return "", "전사된 내용이 없음"
        text = "\n".join(self.transcript)
        if len(text) > 12000:
            text = text[:6000] + "\n…(중략)…\n" + text[-6000:]
        b = self.cfg.get("backend", {})
        base = (self.cfg.get("meeting", {}).get("summarizer_url") or b.get("base_url") or "").rstrip("/")
        key = b.get("api_key", "")
        model = self.cfg.get("meeting", {}).get("summarizer_model") or b.get("model") or "hermes-agent"
        prompt = ("너는 회의록 작성 도구다. 인사말·감상·질문·이모지를 쓰지 말고 회의록 본문만 출력한다.\n"
                  "다음은 회의 전사록이다. 아래 형식으로 한국어 회의록을 작성해라.\n"
                  "## 요약\n(3줄 이내)\n## 안건\n- \n## 논의 내용\n- \n## 결정 사항\n- \n"
                  "## 할 일\n- (담당/기한이 언급되면 함께)\n\n전사록:\n" + text)
        body = json.dumps({"model": model, "stream": False,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        try:
            req = urllib.request.Request(base + "/chat/completions", data=body,
                                         headers={"Authorization": "Bearer " + key,
                                                  "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=300) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            out = (msg.get("content") or "").strip()
            if not out:
                return "", "요약 응답이 비어 있음"
            return _clean_minutes(out), ""
        except Exception as exc:
            return "", f"요약 실패: {exc}"

    def _save(self, minutes: str, err: str):
        if not self.dir:
            return
        try:
            with open(os.path.join(self.dir, "transcript.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(self.transcript) or "(전사 없음)")
            if minutes:
                with open(os.path.join(self.dir, "minutes.md"), "w", encoding="utf-8") as f:
                    f.write(minutes)
            meta = {"started": self.started_at.isoformat(timespec="seconds") if self.started_at else "",
                    "ended": dt.datetime.now().isoformat(timespec="seconds"),
                    "lines": len(self.transcript), "minutes": bool(minutes),
                    "system_audio": self.include_system_audio,
                    "error": err or self.error, "asr": "faster-whisper-turbo", "asr_stats": self.stats}
            with open(os.path.join(self.dir, "meta.json"), "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            self.error = f"저장 실패: {exc}"


def _clean_minutes(out: str) -> str:
    import re
    out = re.split(r"\n\s*(?:\*\*\*|---|___)\s*\n", out)[0]
    keep = []
    for ln in out.splitlines():
        s = ln.strip()
        if s and re.match(r"^(운영자|필요하면|혹시|더 추가|추가로|참고로|원하면|궁금하면)", s):
            break
        keep.append(ln)
    text = "\n".join(keep).rstrip()
    text = re.sub(r"^\s*\[[^\]]{1,24}\]\s*\n?", "", text)
    text = re.sub(r"^\s*\[[^\]]{1,24}\]\s*\n?", "", text)
    text = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", text)
    return text.strip()
