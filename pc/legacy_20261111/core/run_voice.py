# -*- coding: utf-8 -*-
r"""한국어 음성비서 런처 — HF speech-to-speech + Hermes/로컬 LLM

경로는 이 파일 위치 기준(포터블). 설정은 같은 폴더의 voice_config.json.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE) if os.path.basename(HERE).lower() == "core" else HERE
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import voice_config  # noqa: E402  (같은 폴더)

MODELS = os.path.join(ROOT, "models")
SP = os.path.join(ROOT, ".venv", "Lib", "site-packages")
EXE = os.path.join(ROOT, ".venv", "Scripts", "speech-to-speech.exe")
KEY_FILE = os.path.join(HERE, "hermes_key.txt")
_LOGDIR = os.path.join(ROOT, "logs")
os.makedirs(_LOGDIR, exist_ok=True)
LOG = os.path.join(_LOGDIR, "last-run.log")
HF_CACHE = os.path.join(MODELS, "hf_cache")

TTS_MODEL = os.path.join(MODELS, "Qwen3-TTS-12Hz-0.6B-CustomVoice")
ASR_MODEL_LOCAL = os.path.join(MODELS, "Qwen3-ASR-1.7B-hf")
WHISPER_LOCAL = os.path.join(MODELS, "faster-whisper-large-v3")
WHISPER_TURBO = os.path.join(MODELS, "faster-whisper-large-v3-turbo")


def stt_choice():
    """설정(stt.backend)에 따라 STT 선택. auto면 whisper(터보) 우선, 없으면 qwen3."""
    try:
        cfg = voice_config.load() or {}
    except Exception:
        cfg = {}
    st = (cfg.get("stt") or {})
    want = (st.get("backend") or "auto").strip().lower()
    compute = (st.get("compute_type") or "int8_float16")

    asr_st = os.path.join(ASR_MODEL_LOCAL, "model.safetensors")
    asr_ok = (os.path.exists(asr_st) and os.path.getsize(asr_st) > 3_500_000_000
              and os.path.exists(os.path.join(ASR_MODEL_LOCAL, "tokenizer_config.json")))

    whisper_dir = None
    wbin = os.path.join(WHISPER_LOCAL, "model.bin")
    if os.path.exists(wbin) and os.path.getsize(wbin) > 800_000_000:
        whisper_dir = WHISPER_LOCAL
    else:
        tbin = os.path.join(WHISPER_TURBO, "model.bin")
        if os.path.exists(tbin) and os.path.getsize(tbin) > 400_000_000:
            whisper_dir = WHISPER_TURBO

    qwen_args = ["--stt", "qwen3-asr",
                 "--qwen3_asr_model_name", ASR_MODEL_LOCAL,
                 "--qwen3_asr_device", "cuda",
                 "--qwen3_asr_language", "Korean",
                 "--qwen3_asr_prompt", "한국어 대화."]

    def whisper_args():
        return ["--stt", "faster-whisper",
                "--faster_whisper_stt_model_name", whisper_dir,
                "--faster_whisper_stt_device", "cuda",
                "--faster_whisper_stt_compute_type", compute,
                "--faster_whisper_stt_gen_language", "ko",
                "--faster_whisper_stt_gen_beam_size", str(st.get("beam_size", 1))]

    if want == "whisper" and whisper_dir:
        return whisper_args()
    if want == "qwen3" and asr_ok:
        return qwen_args
    # auto: 실측(2026-11-07) qwen3-asr가 더 빠름(RTF 3.0 vs whisper-large-v3 2.1) → qwen3 우선
    if asr_ok:
        return qwen_args
    if whisper_dir:
        return whisper_args()
    return ["--stt", "faster-whisper",
            "--faster_whisper_stt_model_name", "large-v3-turbo",
            "--faster_whisper_stt_device", "cuda",
            "--faster_whisper_stt_compute_type", "float16",
            "--faster_whisper_stt_gen_language", "ko"]


def tool_paths():
    p = os.path.join(ROOT, "tools", "sox")
    return [p] if os.path.isdir(p) else []


def cuda_paths():
    c = [os.path.join(SP, "nvidia", p, "bin") for p in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc")]
    c.append(os.path.join(SP, "torch", "lib"))
    return [p for p in c if os.path.isdir(p)]


def build_argv(key, cfg):
    b, v = cfg["backend"], cfg["voice"]
    a = [EXE, "local"] + stt_choice() + [
        "--smart_turn", "false",
        "--speech_pad_ms", "250",        # 종료 판정 지연 단축(기본 500ms)
        "--thresh", str(v.get("vad_threshold", 0.7)),   # VAD speech confidence (0.6 -> 0.7: car engine noise treated as silence)
        "--llm_backend", "chat-completions",
        "--model_name", b["model"] or "hermes-agent",
        "--responses_api_base_url", b["base_url"],
        "--responses_api_api_key", key,
        "--responses_api_stream",
        "--enable_lang_prompt",
        "--tts", "qwen3",
        "--qwen3_tts_backend", "torch",
        "--qwen3_tts_model_name", TTS_MODEL,
        "--qwen3_tts_device", "cuda",
        "--qwen3_tts_dtype", "float32",
        "--qwen3_tts_speaker", v["tts_speaker"],
        "--qwen3_tts_language", v["language"],
        "--qwen3_tts_max_new_tokens", str(v["max_new_tokens"]),
        "--no_qwen3_tts_non_streaming_mode",
        "--local_audio_interrupt_response", "true",
        "--local_audio_echo_cancellation", "true" if (v.get("echo_cancellation", True) and not v.get("pin_devices", False)) else "false",
        "--local_audio_playback_buffer_ms", "300",
        "--port", "8775",
    ]
    # 장치를 지정하지 않으면 엔진이 Windows 기본 장치를 쓴다(포터블)
    pin = bool(v.get("pin_devices", False))
    mic = (v.get("mic_device") or "").strip() if pin else ""
    spk = (v.get("speaker_device") or "").strip() if pin else ""
    def _dev_key(name):
        """괄호 안 장치명(영문)을 매칭 키로 — 한글 접두사 차이를 피한다."""
        import re as _re
        m = _re.search(r"\(([^)]+)\)", name or "")
        return (m.group(1) if m else (name or "")).strip().lower()

    def _dev_index(name, want_input):
        key = _dev_key(name)
        try:
            import sounddevice as sd
            for i, d in enumerate(sd.query_devices()):
                ch = d["max_input_channels"] if want_input else d["max_output_channels"]
                if ch > 0 and key and key in str(d["name"]).lower():
                    return i
        except Exception:
            pass
        return None
    if mic:
        idx = _dev_index(mic, True)
        if idx is not None:
            a += ["--local_audio_input_device", str(idx)]
    if spk:
        idx = _dev_index(spk, False)
        if idx is not None:
            a += ["--local_audio_output_device", str(idx)]
    return a


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    cfg = voice_config.load()
    base_url = cfg["backend"]["base_url"]
    if not os.path.exists(EXE):
        print("[FAIL] venv not found:", EXE)
        return 1
    key = cfg["backend"].get("api_key", "").strip()
    if not key:
        try:
            key = open(KEY_FILE, encoding="utf-8").read().strip()
        except OSError:
            key = ""

    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(tool_paths() + cuda_paths() + [env.get("PATH", "")])
    env["HF_HOME"] = HF_CACHE
    env["HF_ENDPOINT"] = "https://hf-mirror.com"
    env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    os.makedirs(HF_CACHE, exist_ok=True)

    asr_st = os.path.join(ASR_MODEL_LOCAL, "model.safetensors")
    asr_ok = (os.path.exists(asr_st) and os.path.getsize(asr_st) > 3_500_000_000
              and os.path.exists(os.path.join(ASR_MODEL_LOCAL, "tokenizer_config.json")))
    print("STT:", "qwen3-asr 1.7B" if asr_ok else "whisper large-v3-turbo")
    print("Backend:", base_url, "| model:", cfg["backend"]["model"], flush=True)
    print("LLM API checking...", flush=True)
    try:
        req = urllib.request.Request(base_url + "/models",
                                     headers={"Authorization": "Bearer " + key})
        resp = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "replace"))
        if not resp.get("data"):
            raise RuntimeError("no models listed")
    except Exception as e:
        print("[FAIL] LLM API:", e)
        return 1
    print("[OK] LLM API connected", flush=True)
    print("Loading models on GPU...", flush=True)

    argv = build_argv(key, cfg)
    start = time.time()
    with open(LOG, "w", encoding="utf-8", errors="replace") as logf:
        logf.write("ARGS: " + " ".join(a if a != key else "<key>" for a in argv) + "\n")
        logf.flush()
        _si = subprocess.STARTUPINFO()
        _si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        _si.wShowWindow = 7          # SW_SHOWMINNOACTIVE (최소화)
        p = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, bufsize=1,
                             universal_newlines=True, encoding="utf-8", errors="replace",
                             startupinfo=_si, creationflags=0x00000010)
        for line in p.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            logf.write("[%7.2fs] %s" % (time.time() - start, line))
            logf.flush()
        p.wait()
    print("\n[exit] code", p.returncode)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
