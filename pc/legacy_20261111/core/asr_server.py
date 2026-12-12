# -*- coding: utf-8 -*-
"""회의록용 ASR 서버 — faster-whisper(CT2) 전용. 127.0.0.1:8779

- POST /transcribe  (body: 16kHz mono WAV bytes) → {"text","language","seconds"}
- GET  /health      → {"ok":true,"backend":"whisper","model":"..."}

Qwen3-ASR 폴백 없음(단일 경로). VRAM ~1.5GB.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
import urllib.parse
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")

MODEL_PATH = ""
LANGUAGE = "ko"
COMPUTE_TYPE = "int8_float16"
BEAM = 1
USE_VAD = True
WHISPER = None


def load_model(model_path: str, device: str = "cuda", compute_type: str = "int8_float16") -> None:
    global WHISPER, MODEL_PATH
    from faster_whisper import WhisperModel

    dev = "cuda" if str(device).lower().startswith("cuda") else "cpu"
    WHISPER = WhisperModel(model_path, device=dev, compute_type=compute_type,
                           device_index=0, cpu_threads=2)
    MODEL_PATH = model_path
    print(f"asr whisper backend: {model_path} ({dev}/{compute_type})", flush=True)
    # 워밍업(1초 무음)
    list(WHISPER.transcribe(np.zeros(16000, dtype=np.float32), language=LANGUAGE, beam_size=BEAM)[0])
    print("warmup done", flush=True)


def normalize_peak(a: np.ndarray, target: float = 0.89) -> np.ndarray:
    """피크 정규화 — 조용한 녹음(마이크 게인 낮음·루프백 볼륨 낮음)에서
    whisper가 환각('다음 영상에서 만나요')을 뱉고 10배 느려지는 것을 막는다.
    실측: RMS 0.012 10초 오디오 10.4s → 0.63s."""
    peak = float(np.max(np.abs(a))) if len(a) else 0.0
    if peak <= 1e-6:
        return a
    return np.clip(a * (target / peak), -1.0, 1.0).astype(np.float32)


def _read_wav(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data), "rb") as w:
        ch, sw, fr = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw == 2:
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        audio = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)
    if fr != 16000 and len(audio):
        idx = np.linspace(0, len(audio) - 1, int(len(audio) * 16000 / fr))
        audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
    return np.ascontiguousarray(audio, dtype=np.float32)


def transcribe(audio: np.ndarray, language: str = "") -> str:
    if WHISPER is None:
        raise RuntimeError("model not loaded")
    lang = (language or LANGUAGE or "ko").strip() or "ko"
    audio = normalize_peak(audio)
    segs, _info = WHISPER.transcribe(
        audio, language=lang, beam_size=BEAM, vad_filter=USE_VAD,
        condition_on_previous_text=False, no_speech_threshold=0.6,
        vad_parameters={"min_silence_duration_ms": 500} if USE_VAD else None)
    return " ".join(s.text.strip() for s in segs).strip()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            self._json(200, {"ok": WHISPER is not None, "backend": "whisper",
                             "model": MODEL_PATH, "compute_type": COMPUTE_TYPE,
                             "language": LANGUAGE, "vad": USE_VAD})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/transcribe"):
            self._json(404, {"error": "not found"})
            return
        t0 = time.time()
        try:
            qs = urllib.parse.urlparse(self.path).query
            lang = urllib.parse.parse_qs(qs).get("language", [LANGUAGE])[0]
            length = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(length)
            audio = _read_wav(data)
            if len(audio) < 1600:
                self._json(200, {"text": "", "skipped": True})
                return
            text = transcribe(audio, lang)
            self._json(200, {"text": text, "language": lang,
                             "seconds": round(len(audio) / 16000, 2),
                             "ms": round((time.time() - t0) * 1000)})
        except Exception as exc:
            self._json(500, {"error": str(exc)[:200]})


def main() -> int:
    global LANGUAGE, COMPUTE_TYPE, BEAM, USE_VAD
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--port", type=int, default=8779)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--compute-type", default="int8_float16")
    ap.add_argument("--beam", type=int, default=1)
    ap.add_argument("--language", default="ko")
    ap.add_argument("--no-vad", action="store_true")
    a = ap.parse_args()
    LANGUAGE, COMPUTE_TYPE, BEAM = a.language, a.compute_type, a.beam
    USE_VAD = not a.no_vad

    load_model(a.model, a.device, a.compute_type)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"asr server on http://127.0.0.1:{a.port}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
