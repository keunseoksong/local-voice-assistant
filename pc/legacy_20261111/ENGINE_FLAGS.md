# 엔진 실행 인자 (현재값)

`core\run_voice.py`의 `build_argv()`가 만든다. 값 일부는 `core\voice_config.json`에서 온다.

```
speech-to-speech.exe local
  --stt qwen3-asr --qwen3_asr_model_name <models/Qwen3-ASR-1.7B-hf> --qwen3_asr_device cuda
    --qwen3_asr_language Korean --qwen3_asr_prompt "한국어 대화."
  --smart_turn false
  --speech_pad_ms 250               # 종료 판정 지연 단축(기본 500)
  --thresh <voice.vad_threshold>    # VAD 확신 임계 ★ 2026-11-11 추가(기본 0.6 → 0.7)
  --llm_backend chat-completions --model_name hermes-agent
    --responses_api_base_url http://<BC250>:8778/v1
    --responses_api_api_key <key> --responses_api_stream --enable_lang_prompt
  --tts qwen3 --qwen3_tts_backend torch --qwen3_tts_model_name <models/Qwen3-TTS-...-CustomVoice>
    --qwen3_tts_device cuda --qwen3_tts_dtype float32 --qwen3_tts_speaker sohee
    --qwen3_tts_language korean --qwen3_tts_max_new_tokens 4096
    --no_qwen3_tts_non_streaming_mode
  --local_audio_interrupt_response true
  --local_audio_echo_cancellation true
  --local_audio_playback_buffer_ms 300
  --port 8775
```

## 의미(지우면 깨지는 것)
- `--qwen3_tts_dtype float32` — sm_75(2080Ti)에서 fp16은 **CUDA assert**로 워밍업만 죽는다
- `--no_qwen3_tts_non_streaming_mode` — 기본 True면 문장 전체를 합성한 뒤 재생 → "말이 느리다" 체감
- `--local_audio_interrupt_response true` — 말로 끊기(barge-in)
- `--local_audio_echo_cancellation true` — 스피커→마이크 에코로 자기 답변이 잘리는 것 방지
- `--smart_turn false` — smart-turn 모델을 받으러 허브에 접속하다 멈추는 문제 회피
- `--thresh` — **차량 엔진 소음**에서 턴 종료가 안 되던 문제. 0.7로 올려 저음을 '무음'으로.
  조용한 말을 놓치면 0.65, 여전히 안 끊기면 0.75 (변경은 `voice_config.json` 한 줄, 앱 재시작 필요)

## 장치 고정
`voice.pin_devices`가 false면 Windows 기본 장치 사용(=AEC가 WASAPI를 자동으로 잡음).
특정 장치를 고정하면 AEC가 깨져 엔진이 로드 중 멈출 수 있다.
