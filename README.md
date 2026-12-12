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

## 흐름

```
 마이크/폰 ──오디오──▶ STT :8792 ──텍스트──▶ 브리지 :8778 ──▶ 로컬 LLM
      ▲                                        │
      └────── TTS :8791 ◀──── 응답 텍스트 ◀─────┘ (도구: 날씨·검색·시각·음악)
```

브리지는 의도적으로 얇다. **라우팅과 사실**(시계·날씨 API·검색 스니펫·음악 색인)만 담당하고
인격(시스템 프롬프트)은 이 저장소에 포함하지 않는다.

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
