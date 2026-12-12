# -*- coding: utf-8 -*-
"""음성비서 공통 설정 — 앱(오버레이)과 엔진 런처가 함께 읽는다.

설정 파일: 앱 폴더 최상위의 voice_config.json (포터블과 같은 위치)
"""
import json
import os

ROOT = os.path.dirname(os.path.abspath(__file__))          # ...\SpeechToSpeech
CONFIG_PATH = os.path.join(ROOT, "voice_config.json")

DEFAULTS = {
    "backend": {
        "preset": "hermes_bridge",
        "base_url": "http://<BC250>:8778/v1",
        "api_key": "",
        "model": "hermes-agent",
    },
    "voice": {
        "tts_speaker": "sohee",
        "language": "korean",
        "max_new_tokens": 4096,
        "mic_device": "",          # 빈 값 = Windows 기본 마이크
        "speaker_device": "",      # 빈 값 = Windows 기본 스피커
        "echo_cancellation": True, # 블루투스/이어폰이면 False 권장
        "pin_devices": False,      # True = 위 장치로 고정(기본은 Windows 기본 장치)
    },
    "engine": {
        "auto_restart": True,
        "restart_limit": 3,
    },
}

# (표시 이름, base_url, model)
PRESETS = [
    ("Hermes bc-250 (음성 다리·매트릭스 문맥)", "http://<BC250>:8778/v1", "hermes-agent"),
    ("Hermes bc-250 (직결)", "http://<BC250>:8642/p/michel-local/v1", "hermes-agent"),
    ("2080ti Strata", "http://<GPU2080>:8080/v1", "qwen3.8-flash-next-iq3_s"),
    ("3540 PolyStrata", "http://<LAPTOP3540>:8090/v1", "gemma4"),
    ("KoboldCpp 로컬", "http://127.0.0.1:5001/v1", "koboldcpp"),
    ("직접 입력", "", ""),
]

TTS_SPEAKERS = ["sohee", "vivian", "serena", "ono_anna", "aiden", "dylan", "eric", "ryan", "uncle_fu"]
LANGUAGES = ["korean", "english", "chinese", "japanese"]


def _merge(base: dict, incoming: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in (incoming or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def load() -> dict:
    """설정을 읽는다. 파일이 없거나 깨졌으면 기본값."""
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                return _merge(DEFAULTS, json.load(f))
        except (OSError, json.JSONDecodeError):
            pass
    return json.loads(json.dumps(DEFAULTS))


def save(cfg: dict) -> bool:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def preset_for(url: str) -> str:
    for name, u, _m in PRESETS:
        if u and u == url:
            return name
    return PRESETS[-1][0]
