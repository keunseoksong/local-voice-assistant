# 기능 전체 목록 / Full feature list

> 🤖 AI 작성 문서 — 코드·로그를 근거로 정리했습니다. 동작이 다르면 코드를 우선하세요.

이 저장소가 담고 있는 기능을 빠짐없이 나열한다. 각 항목 끝의 표시는 **구현 위치**다.

| 표시 | 뜻 |
|---|---|
| `bridge` | `pc/bridge/voice_matrix_bridge.py` 및 그 모듈 |
| `desktop` | `pc/legacy_20261111/` (데스크탑 앱 스냅샷) + `pc/patches_3540/` |
| `pwa` | `phone/pwa/` (서버 + 정적 앱) |
| `android` | `phone/android/` |

---

## 1. 시스템 구성

```
폰(PWA/앱) ─┐
데스크탑 앱 ─┼─▶ 브리지 :8778 ─▶ 로컬 LLM (koboldcpp/Strata 등)
로봇(Vector·StackChan) ─┘        │
                                 ├─▶ STT :8792
                                 └─▶ TTS :8791     (local-voice-server)
폰 PWA 서버 :8790 ─ 정적 파일 + STT/TTS/비전/음악 프록시
```

## 2. 브리지 (`:8778`) — 모든 클라이언트의 공통 두뇌

| 기능 | 내용 | 구현 |
|---|---|---|
| OpenAI 호환 API | `GET /v1/models`, `POST /v1/chat/completions`(SSE 스트리밍) | `bridge` |
| 로봇용 짧은 답변 경로 | `/vector/v1` — Vector·StackChan이 쓰는 2~3문장 모드 | `bridge` |
| 시각·날짜 즉답 | 모델을 거치지 않고 결정적으로 답한다('몇 시야' 등) | `bridge` |
| 실시간 사실 도구 | 날씨, 환율/시세, 주가, 웹검색(Tavily) — 필요할 때만 호출 | `bridge` + `voice_direct` |
| 음악 선곡 | 후보 추림 → LLM이 문맥(시간·날씨·최근 대화)으로 고름 | `bridge` + `music_lib` |
| 음악 재생 제어 | `play/next/stop/scan`, 현재곡, LRC 가사, 원본·PCM 스트림 | `bridge` |
| 예약/알림 | `GET /reminders/due`, `POST /reminders/ack` — 음성 "10분 뒤 알려줘" | `bridge` + `voice_schedule` |
| 번역 | `POST /translate` — 텍스트 번역 전용 경로 | `bridge` + `voice_vision` |
| 이미지 처리 | `POST /vision` — translate / describe / search 3모드 | `bridge` + `voice_vision` |
| 대화 문맥 공유 | 매트릭스 세션 DB를 읽어 시스템 메시지로 주입하고, 턴 종료 시 기록 | `bridge` |
| 인격 분리 | 시스템 프롬프트는 사용자 로컬 파일 — 저장소에 없음 | `bridge` |

## 3. 데스크탑 앱

| 기능 | 내용 | 구현 |
|---|---|---|
| 음성 대화 | 오버레이에서 엔진 시작/정지, 마이크→ASR→LLM→TTS | `desktop` |
| 오버레이 표시 | 다각형이 내 목소리(파랑)·비서 목소리(분홍)·사고(보라)에 반응 | `desktop` |
| 끼어들기(barge-in) | 응답·낭독 중 말하면 즉시 끊고 새 턴 | `desktop` |
| 능동 발화 게이트 | 조용한 구간에서 먼저 말을 걸지 말지 판단 | `desktop` |
| 문서 낭독 | 추출→문장 분리→감정 태깅→이어읽기, `library/<slug>/` | `desktop` |
| 회의 모드 | 마이크/시스템 오디오 **분리** 전사, `meetings/<날짜_시각>/` | `desktop` |
| 양방향 번역 | 단일 마이크 자동 언어 감지(한↔중) | `desktop` |
| 사진 | 탐색기형 사진 선택기 → 비전 처리 | `desktop` |

## 4. 폰 PWA (`:8790`)

| 기능 | 내용 | 구현 |
|---|---|---|
| 토글 푸시투토크 | 한 번 누르면 녹음, 다시 누르면 전송 | `pwa` |
| 진동 피드백 | 녹음 시작 1회 / 전송 2회 | `pwa` |
| 화면 유지 | 녹음 중 화면 꺼짐 방지 | `pwa` |
| 사진 질문 | 촬영·선택 → 축소 → `/api/vision` | `pwa` |
| 낭독 재생 | 서버 TTS 스트리밍, 탭하면 즉시 중단 | `pwa` |
| 음악 제어 | 현재곡·다음·정지·스트리밍 | `pwa` |
| 오프라인 캐시 | 서비스 워커(네트워크 우선, 실패 시 캐시) | `pwa` |
| 토큰 보호 | `#k=<token>`으로 1회 열면 localStorage 저장, 없으면 401 | `pwa` |

## 5. 안드로이드 앱

| 기능 | 내용 | 구현 |
|---|---|---|
| WebView 래퍼 | PWA를 앱처럼 띄우고 뒤로가기·권한 처리 | `android` |
| Gradle 없는 빌드 | `aapt2 → javac → d8 → zipalign → apksigner` | `android` |

## 6. 데이터·파일 위치

```
<데스크탑 앱>\library\<slug>\source.<ext>     문서 원본 사본(낭독 라이브러리)
<데스크탑 앱>\meetings\<날짜_시각>\{audio,transcript}
~/.hermes/scripts/voice_reminders.json        예약 저장(브리지)
phone/pwa/token.txt                           PWA 접속 토큰(저장소 미포함)
```

## 7. API 한눈에

| 경로 | 메서드 | 용도 |
|---|---|---|
| `/v1/models`, `/v1/chat/completions` | GET/POST | OpenAI 호환 대화(SSE) |
| `/vector/v1/chat/completions` | POST | 로봇용 짧은 답변 |
| `/reminders/due`, `/reminders/ack` | GET/POST | 예약 조회·확인 |
| `/translate`, `/translate/health` | POST/GET | 번역 |
| `/vision` | POST | 이미지 3모드 |
| `/music/play`, `/music/next`, `/music/stop`, `/music/scan`, `/music/now` | POST/GET | 음악 제어 |
| `/music/stream/{id}`, `/music/stream_pcm/{id}`, `/music/lyrics/{id}` | GET | 오디오·가사 |
| `/api/chat`, `/api/stt`, `/api/tts`, `/api/tts_stream`, `/api/tts.mp3`, `/api/vision`, `/api/music/*` | POST/GET | PWA 프록시(:8790) |

## 8. 제약과 함정

- **STT/TTS는 이 저장소가 하지 않는다** — `local-voice-server`(`:8791`/`:8792`)를 호출만 한다.
- 폰은 녹음·VAD를 자기 안에서 하고 **글자만** 서버로 보낸다(대역폭·지연).
- 브리지는 모델을 로드하지 않는다 — 로컬 LLM 서버가 없으면 모든 클라이언트가 동시에 멍해진다.
- PWA 정적 자산은 서비스 워커가 물고 있어서, UI를 바꾸면 `sw.js`의 캐시 버전을 올려야 반영된다.
- 페르소나/시스템 프롬프트는 저장소에 없다. 없으면 브리지가 중립 기본 문구로 동작한다.
