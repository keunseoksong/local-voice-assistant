# Models

| Role | Model | Source | Notes |
|---|---|---|---|
| STT | `faster-whisper-large-v3-turbo` | https://huggingface.co/Systran/faster-whisper-large-v3-turbo | `:8792` (voice-server repo) |
| TTS | `Qwen3-TTS-12Hz-0.6B-CustomVoice` | https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice | `:8791`, speaker `sohee` |
| LLM | any OpenAI-compatible local model | e.g. koboldcpp, Strata, llama.cpp | bridge forwards to it; model id configurable |
| Phone STT/TTS (optional, on-device) | Web Speech API / browser TTS | built into Chrome | PWA falls back to on-device voices |

The bridge does not load models itself — it is a router in front of the LLM server.
