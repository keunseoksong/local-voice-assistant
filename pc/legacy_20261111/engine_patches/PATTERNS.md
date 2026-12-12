# 엔진 패치 명세 (업데이트 대비)

엔진은 `src\`를 editable 설치로 참조한다 → 패키지를 업데이트하면 **덮어써질 수 있다**.
업데이트 후 이 표의 마커를 grep해 살아있는지 확인하고, 없으면 백업 파일로 복원한다.

## 1. `src\speech_to_speech\TTS\local_speak.py`
| 요소 | 마커 |
|---|---|
| 세대 카운터 | `_GEN` |
| 취소 예외 | `class Cancelled` |
| 세션 등록 | `def register_session` |
| 재생 버퍼 | `def flush_playback` |
| 취소(낭독만) | `def cancel_speak` |
| 취소(서버 포함) | `def cancel_response` |

## 2. `src\speech_to_speech\TTS\qwen3_tts_handler.py`
| 요소 | 마커 |
|---|---|
| 낭독 HTTP 서버 기동 | `start_speak_server(` |
| 공유 TTS 락 | `TTS_TORCH_LOCK` |

## 3. `src\speech_to_speech\LLM\lm_output_processor.py`
| 요소 | 마커 |
|---|---|
| 발화자 태그·괄호 제거(낭독 오염 방지) | `_TAG` 또는 `\[[^\]](0, 30)\]` |

## 4~5. `audio_client.py`, `websocket_router.py`
- 부모 프로세스 재생 커맨드 큐 등록(`register_playback`), 라우터 디스패처 경유 취소.

## 이번 라운드에서 추가된 것(엔진 코드 아님 — 설정·인자)
- `--thresh` (VAD 확신 임계) → `core/run_voice.py` + `core/voice_config.json`
- 오버레이 로그 이름표 제거 → `overlay/source/voice_overlay.py` `_render_log()`
