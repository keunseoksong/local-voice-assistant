# local-voice-assistant

The client side of a fully local Korean voice assistant: **desktop (Windows laptop)**, **phone (PWA +
Android wrapper)**, and the **bridge** that gives every client the same brain.

| Piece | Path | Port | What |
|---|---|---|---|
| LLM bridge | `pc/bridge/` | `8778` | OpenAI-compatible facade in front of a local LLM: persona-less routing, live tools (time/weather/search/fx), music picking, reminders, `/vector/v1` for robots, `/music/*` for the library |
| Desktop app | `pc/legacy_20261111/` + `pc/patches_3540/` | — | SpeechToSpeech loop: push-to-talk, STT, LLM, TTS playback, overlay UI, barge-in, proactive gate |
| Phone PWA | `phone/pwa/` | `8790` | aiohttp server + installable web app: push-to-talk toggle, vibration feedback, TTS playback, music controls |
| Phone app | `phone/android/` | — | 2-file WebView wrapper built without Gradle (`aapt2 -> javac -> d8 -> zipalign -> apksigner`) |

## Flow

```
 mic / phone ──audio──▶ STT :8792 ──text──▶ bridge :8778 ──▶ local LLM
      ▲                                        │
      └────── TTS :8791 ◀──── reply text ◀──────┘ (tools: weather, search, time, music)
```

The bridge is deliberately thin: it owns *routing and facts* (clock, weather API, search snippets,
music index), not personality. Persona/system prompt files are **not** part of this repository.

## Desktop app (work laptop) — why partly snapshot
The live build of the desktop app lives on the operator's work machine and is not reachable from the
other boxes, so this repo carries:

- `pc/legacy_20261111/` — the last complete source snapshot (`overlay/`, `core/`, `engine_patches/`,
  architecture + lesson docs),
- `pc/patches_3540/` — the script/patch set that has been applied on top since then (build scripts,
  intent cleanup, music patches, migration notes).

Together they reconstruct the app; they are not a git history of it.

## Ports summary

| Port | Service |
|---|---|
| 8778 | LLM bridge (this repo) |
| 8790 | phone PWA server (this repo) |
| 8791 / 8792 | TTS / STT (see [`local-voice-server`](https://github.com/keunseoksong/local-voice-server)) |

## Not included
API keys, tokens (`token.txt`), TLS/cert material, personal IPs/hostnames (shown as `<BC250>`,
`<GPU2080>`, `<FUNNEL_HOST>`), persona prompts, audio recordings, model weights, built exe/apk.

## Related repositories
- [`local-voice-server`](https://github.com/keunseoksong/local-voice-server) — TTS/STT
- [`stackchan-korean-robot`](https://github.com/keunseoksong/stackchan-korean-robot) — robot front end on the same bridge
- [`vector-korean-wirepod`](https://github.com/keunseoksong/vector-korean-wirepod) — desktop robot on the same stack

Agent guide: [`docs/AGENT.md`](docs/AGENT.md) · Models: [`docs/MODELS.md`](docs/MODELS.md)
