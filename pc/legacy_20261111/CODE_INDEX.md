# CODE_INDEX (현재 상태 기준)

해시는 이 백업 안 파일에서 계산한 값(sha256 앞 16자). 실행본과 대조용으로 쓴다.

## 3540 앱 + 엔진 패치
| 파일 | 바이트 | sha256(16) |
|---|---|---|
| `Start-VoiceAssistant.bat` | 385 | `5bb353af6f620908` |
| `run_voice.py` | 9,409 | `190485f00366f26b` |
| `launcher.py` | 675 | `251c7b4252241163` |
| `voice_config.py` | 2,772 | `48b0cb24d6973ab3` |
| `asr_server.py` | 5,894 | `c8436d90ac051008` |
| `voice_config.json` | 943 | `8ecdcced11f8b0ec` |
| `voice_overlay.py` | 111,375 | `9f0721d33b2b7ae1` |
| `meeting.py` | 17,780 | `f3fee12e89eb56c7` |
| `meeting_ui.py` | 12,184 | `5968c6e9c5f942a8` |
| `translate.py` | 11,098 | `f8a94e9556956b45` |
| `translate_ui.py` | 10,794 | `11579c09f79b1ddd` |
| `reader.py` | 21,982 | `6cbe1d0f763fdc81` |
| `reader_ui.py` | 22,357 | `0d2d30c318f1d948` |
| `photo_picker.py` | 8,587 | `0108e6a4a9e4cd52` |
| `local_speak.py` | 10,900 | `fd4cb4beb2065f17` |
| `qwen3_tts_handler.py` | 46,235 | `0c77c5dd6596772f` |
| `lm_output_processor.py` | 15,081 | `605cba2102df79b2` |

## bc-250 (두뇌·폰 PWA)
| 파일 | 바이트 | sha256(16) |
|---|---|---|
| `voice_matrix_bridge.py` | 34,623 | `192eacbc4d7c6757` |
| `voice_direct.py` | 17,819 | `dfb3fc19b69ca4c6` |
| `voice_vision.py` | 9,418 | `d51ec99016db5a25` |
| `voice_schedule.py` | 4,998 | `51d5c3d362ab78bd` |
| `michel_voice_persona.txt` | 999 | `c9771c41d2589c11` |
| `michel_voice_persona_public.txt` | 877 | `9bd161ea18ad24ec` |
| `SOUL_michel-local.md` | 6,361 | `a5f4627b20a301c5` |
| `config_michel-local.yaml` | 3,680 | `793997396b71ce55` |
| `server.py` | 17,137 | `297c521f52415eb9` |
| `index.html` | 47,311 | `798ea5efc4e4590f` |

## 엔진 패치 확인
`src\speech_to_speech\`는 editable 설치라 **패키지 업데이트 시 덮어써질 수 있다**.
업데이트 후 아래 3개 파일이 이 백업과 같은지 확인하고, 다르면 되돌린다.
- `TTS/local_speak.py` (TTS 락·취소·재생버퍼)
- `TTS/qwen3_tts_handler.py` (`start_speak_server` 호출)
- `LLM/lm_output_processor.py` (TTS 전 태그·괄호 제거)
