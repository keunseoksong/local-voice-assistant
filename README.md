> 🤖 **AI 작성 문서 / AI-generated documentation**
> 이 문서는 **AI 에이전트**가 코드·로그·실측값을 근거로 작성했습니다. 내용이 실제 동작과 다르면 코드를 우선하세요.
> This README was written by an **AI agent** from the actual code and measured logs. When in doubt, trust the code.

---

# local-voice-assistant

---

# 🇰🇷 한국어

## 개요
완전 로컬 한국어 음성비서의 **클라이언트 묶음**이다. 데스크탑(Windows 노트북), 폰(PWA + 안드로이드 래퍼),
그리고 모든 클라이언트에 같은 두뇌를 주는 **브리지**로 구성된다.

| 구성 | 경로 | 포트 | 내용 |
|---|---|---|---|
| LLM 브리지 | `pc/bridge/` | `8778` | 로컬 LLM 앞단의 OpenAI 호환 파사드. 라우팅·실시간 도구(시각/날씨/검색/환율)·음악 선곡·예약·`/vector/v1`·`/music/*` |
| 데스크탑 앱 | `pc/legacy_20261111/` + `pc/patches_3540/` | — | 푸시투토크 → STT → LLM → TTS 재생, 오버레이 UI, 끼어들기(barge-in), 능동 발화 게이트 |
| 폰 PWA | `phone/pwa/` | `8790` | aiohttp 서버 + 설치형 웹앱: 토글식 푸시투토크, 진동 피드백, TTS 재생, 음악 제어 |
| 폰 앱 | `phone/android/` | — | 2개 자바 파일 WebView 래퍼. Gradle 없이 `aapt2 → javac → d8 → zipalign → apksigner` |

## 기능 한눈에

| 영역 | 기능 |
|---|---|
| **브리지(8778)** | OpenAI 호환 대화(SSE)·로봇용 `/vector/v1`·시각/날짜 즉답·날씨/환율/주가/웹검색 도구·LLM 음악 선곡·재생/가사/스트림·예약 알림·번역·이미지 처리·매트릭스 문맥 공유 |
| **데스크탑 앱** | 음성 대화·오버레이 시각화·끼어들기·능동 발화·문서 낭독(이어읽기)·회의 모드(마이크/시스템 분리)·양방향 번역(한↔중)·사진 |
| **폰 PWA(8790)** | 토글 푸시투토크·진동 피드백·사진 질문·서버 TTS 낭독·음악 제어·오프라인 캐시·토큰 보호 |
| **안드로이드** | WebView 래퍼, Gradle 없는 빌드 |

전체 목록과 API·데이터 위치는 [`docs/FEATURES.md`](docs/FEATURES.md) 참고.

## 흐름

```
 마이크/폰 ──오디오──▶ STT :8792 ──텍스트──▶ 브리지 :8778 ──▶ 로컬 LLM
      ▲                                        │
      └────── TTS :8791 ◀──── 응답 텍스트 ◀─────┘ (도구: 날씨·검색·시각·음악)
```

브리지는 의도적으로 얇다. **라우팅과 사실**(시계·날씨 API·검색 스니펫·음악 색인)만 담당하고
인격(시스템 프롬프트)은 이 저장소에 포함하지 않는다.

## 기능 상세

### 1) 음성 대화 (데스크탑)

- 오버레이 앱이 엔진(마이크 → ASR → LLM → TTS)을 켜고 끈다. 오버레이 다각형은 **내 목소리(파랑) ·
  비서 목소리(분홍) · 사고(보라)** 에 반응한다.
- **끼어들기(barge-in)**: 낭독·응답 중에 말을 걸면 그 재생을 즉시 끊고 새 턴으로 넘어간다.
- 브리지는 턴이 끝나면 대화를 매트릭스 세션 DB에 덧붙인다. 살아있는 세션은 API로 이어받을 수 없어서
  (409 permission_denied) DB append 방식을 쓴다 — 다른 채널에서 이어 말해도 문맥이 유지된다.

### 2) 사진 / 이미지

폰 PWA는 `POST /api/vision`, 데스크탑은 사진 선택기(`photo_picker.py`)로 이미지를 보낸다.
처리기는 `voice_vision.py` 하나이고 모드는 세 가지다.

| 모드 | 동작 |
|---|---|
| `translate` | tesseract(`chi_sim+chi_tra+jpn+kor+eng`)로 글자 추출 → 12B가 한국어 번역 (OCR 실패 시 비전 직접) |
| `describe` | 12B 비전이 사진 설명 |
| `search` | 12B가 핵심 키워드 추출 → Tavily 검색 → 12B가 요약 |

- **이미지는 디스크에 남기지 않는다** — 임시 파일은 즉시 삭제.
- 번역·설명에는 인격(페르소나)을 쓰지 않는다(중립 톤).
- 실패해도 예외를 던지지 않고 `{"ok": false, ...}`로 돌려줘서 음성 흐름이 끊기지 않는다.

### 3) 문서 낭독 (데스크탑)

`reader.py`가 추출·문장 분리·감정 태깅·이어읽기·합성을 맡고 `reader_ui.py`가 창을 그린다.
문서는 `library/<slug>/source.<ext>`로 사본을 남기고, 이어읽기 위치를 문장 단위로 저장한다.
드래그&드롭으로 파일을 넣을 수 있고, 같은 규약이 StackChan 낭독(`read/`)과 이어진다.

### 4) 그 외 (데스크탑)

- **회의 모드** — 마이크와 시스템 오디오를 **따로** 전사한다(믹싱 제거). 결과는
  `meetings\<날짜_시각>\{audio, transcript}`에 남는다.
- **양방향 번역** — 단일 마이크로 자동 언어 감지(한글/한자 스크립트 판별), 좌: 한국어 / 우: 中文.

### 5) 폰 PWA API

| 경로 | 용도 |
|---|---|
| `POST /api/chat` | 브리지(8778)로 프록시, SSE 그대로 전달 |
| `POST /api/stt` · `/api/tts` · `/api/tts_stream` · `/api/tts.mp3` | 로컬 STT(:8792) · TTS(:8791) 프록시 |
| `POST /api/vision` | 이미지 → `voice_vision`(translate / describe / search) |
| `GET·POST /api/music/*` · `GET /api/music/stream/*` | 브리지 음악 API 프록시 |
| `GET /api/health` · `/api/samples` | 상태 확인 · 샘플 목록 |

폰은 **녹음·VAD를 자기 안에서** 하고(MediaRecorder → 16 kHz 변환), 글자만 서버로 보낸다.
응답 낭독은 서버 TTS 스트림(`/api/tts_stream`)을 쓰고, 실패하면 브라우저 음성으로 떨어진다.

## 데스크탑 앱이 '스냅샷 + 패치'인 이유
실사용 빌드가 운영자의 회사 노트북에 있고 다른 박스에서 접근할 수 없어서, 이 저장소는
`pc/legacy_20261111/`(마지막 완전 소스: `overlay/`, `core/`, `engine_patches/`, 설계·교훈 문서)와
`pc/patches_3540/`(이후 적용된 스크립트·패치: 빌드 스크립트, 의도 정리, 음악 패치, 이관 노트)로
**재구성 가능한 형태**로 담았다. git 히스토리는 아니다.

## 포트

| 포트 | 서비스 |
|---|---|
| 8778 | LLM 브리지(이 저장소) |
| 8790 | 폰 PWA 서버(이 저장소) |
| 8791 / 8792 | TTS / STT ([`local-voice-server`](https://github.com/keunseoksong/local-voice-server)) |

## 포함하지 않는 것
API 키, 토큰(`token.txt`), 인증서, 개인 IP/호스트(→ `<BC250>`, `<GPU2080>`, `<FUNNEL_HOST>`),
페르소나 프롬프트, 녹음, 모델 가중치, 빌드 산출물(exe/apk).

---

# 🇬🇧 English

The client side of a fully local Korean voice assistant: **desktop (Windows laptop)**, **phone (PWA +
Android wrapper)**, and the **bridge** that gives every client the same brain.

| Piece | Path | Port | What |
|---|---|---|---|
| LLM bridge | `pc/bridge/` | `8778` | OpenAI-compatible facade in front of a local LLM: persona-less routing, live tools (time/weather/search/fx), music picking, reminders, `/vector/v1` for robots, `/music/*` for the library |
| Desktop app | `pc/legacy_20261111/` + `pc/patches_3540/` | — | SpeechToSpeech loop: push-to-talk, STT, LLM, TTS playback, overlay UI, barge-in, proactive gate |
| Phone PWA | `phone/pwa/` | `8790` | aiohttp server + installable web app: push-to-talk toggle, vibration feedback, TTS playback, music controls |
| Phone app | `phone/android/` | — | 2-file WebView wrapper built without Gradle (`aapt2 -> javac -> d8 -> zipalign -> apksigner`) |

### Flow

```
 mic / phone ──audio──▶ STT :8792 ──text──▶ bridge :8778 ──▶ local LLM
      ▲                                        │
      └────── TTS :8791 ◀──── reply text ◀──────┘ (tools: weather, search, time, music)
```

The bridge is deliberately thin: it owns *routing and facts* (clock, weather API, search snippets,
music index), not personality. Persona/system prompt files are **not** part of this repository.

### Feature details

#### 1) Voice conversation (desktop)

- The overlay app starts and stops the engine (mic -> ASR -> LLM -> TTS). Its polygon reacts to
  **my voice (blue) / assistant voice (pink) / thinking (purple)**.
- **Barge-in**: speaking while a reply is being read cuts that playback immediately and starts a new turn.
- When a turn ends, the bridge appends the exchange to the Matrix session DB. A live session cannot be
  taken over through the API (409 permission_denied), so the bridge writes into the DB instead — context
  survives when you continue the conversation in another channel.

#### 2) Photos / images

The phone PWA posts to `/api/vision`; the desktop uses a file picker (`photo_picker.py`).
Both end in `voice_vision.py`, which has three modes:

| Mode | What it does |
|---|---|
| `translate` | tesseract OCR (`chi_sim+chi_tra+jpn+kor+eng`) -> Korean translation by the 12B model (direct vision if OCR fails) |
| `describe` | the 12B vision model describes the photo |
| `search` | the 12B model extracts keywords -> Tavily search -> 12B summary |

- **Images never touch the disk** — temporary files are deleted immediately.
- Translation/description never use the persona prompt (neutral tone).
- Failures return `{"ok": false, ...}` instead of raising, so the voice loop keeps running.

#### 3) Document reading (desktop)

`reader.py` handles extraction, sentence splitting, emotion tagging, resume position and synthesis;
`reader_ui.py` draws the window. Documents are copied to `library/<slug>/source.<ext>` and the resume
position is stored per sentence. Drag & drop works, and the same convention continues on StackChan (`read/`).

#### 4) Other desktop modes

- **Meeting mode** — microphone and system audio are transcribed **separately** (no mixing).
  Output lands in `meetings\<date_time>\{audio, transcript}`.
- **Two-way translation** — one microphone, automatic language detection (Hangul/Hanzi script check),
  Korean on the left / Chinese on the right.

#### 5) Phone PWA API

| Route | Purpose |
|---|---|
| `POST /api/chat` | proxy to the bridge (8778), SSE passed through |
| `POST /api/stt` · `/api/tts` · `/api/tts_stream` · `/api/tts.mp3` | proxy to local STT (:8792) / TTS (:8791) |
| `POST /api/vision` | image -> `voice_vision` (translate / describe / search) |
| `GET·POST /api/music/*` · `GET /api/music/stream/*` | bridge music API proxy |
| `GET /api/health` · `/api/samples` | health / sample list |

Recording and VAD run **inside the phone** (MediaRecorder -> 16 kHz); only text goes to the server.
Replies are read with the server TTS stream (`/api/tts_stream`) and fall back to the browser voice.

### Desktop app (work laptop) — why partly snapshot
The live build of the desktop app lives on the operator's work machine and is not reachable from the
other boxes, so this repo carries:

- `pc/legacy_20261111/` — the last complete source snapshot (`overlay/`, `core/`, `engine_patches/`,
  architecture + lesson docs),
- `pc/patches_3540/` — the script/patch set that has been applied on top since then (build scripts,
  intent cleanup, music patches, migration notes).

Together they reconstruct the app; they are not a git history of it.

### Ports summary

| Port | Service |
|---|---|
| 8778 | LLM bridge (this repo) |
| 8790 | phone PWA server (this repo) |
| 8791 / 8792 | TTS / STT (see [`local-voice-server`](https://github.com/keunseoksong/local-voice-server)) |

### Not included
API keys, tokens (`token.txt`), TLS/cert material, personal IPs/hostnames (shown as `<BC250>`,
`<GPU2080>`, `<FUNNEL_HOST>`), persona prompts, audio recordings, model weights, built exe/apk.

### Related repositories
- [`local-voice-server`](https://github.com/keunseoksong/local-voice-server) — TTS/STT
- [`stackchan-korean-robot`](https://github.com/keunseoksong/stackchan-korean-robot) — robot front end on the same bridge
- [`vector-korean-wirepod`](https://github.com/keunseoksong/vector-korean-wirepod) — desktop robot on the same stack

Agent guide: [`docs/AGENT.md`](docs/AGENT.md) · Models: [`docs/MODELS.md`](docs/MODELS.md)

---

# License / 라이선스

- **Our code**: MIT — see [`LICENSE`](LICENSE).
- **Third-party components** (bundled source, runtime deps, fonts, models): see
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Each part keeps its own license; nothing here is
  GPL/AGPL, so MIT + Apache-2.0 + OFL components combine without copyleft conflict.
- **Models are not distributed** — download links only (`docs/MODELS.md`). Model licenses (Apache-2.0 for
  Qwen3-TTS, MIT for Whisper weights) apply to whoever downloads them.

자체 코드는 MIT, 서드파티는 각자의 라이선스를 따릅니다(고지는 `THIRD_PARTY_NOTICES.md`).
모델 가중치는 저장소에 포함하지 않고 링크만 제공합니다 — 가중치 라이선스는 내려받는 사람에게 적용됩니다.
