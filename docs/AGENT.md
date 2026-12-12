# AGENT.md — orientation for an AI agent

## Components and ports
```
:8778  bridge/voice_matrix_bridge.py   (aiohttp, OpenAI-compatible: /v1, /vector/v1, /music/*)
:8790  phone/pwa/server.py             (aiohttp; proxies /api/stt, /api/tts, /api/music/*)
:8791  TTS   (local-voice-server)
:8792  STT   (local-voice-server)
```
`voice_direct.py` (tool routing: time/weather/search/fx), `voice_vision.py` (image description, neutral
tone), `voice_schedule.py` (reminders), `search_gate_hook.py` (search gating) are imported by the bridge.

## What each file owns
```
pc/bridge/voice_matrix_bridge.py   HTTP surface, session/history, prompt assembly, tool dispatch,
                                   music selection (delegates to the music library), matrix posting
pc/bridge/voice_direct.py          detect() -> which live fact a sentence needs
pc/bridge/voice_vision.py          camera frame -> short factual description
pc/bridge/voice_schedule.py        reminder store + due-time notifications
pc/pwa/server.py                   static PWA + STT/TTS/music proxy + token check (401 without token)
pc/pwa/static/index.html           push-to-talk UI, vibration (1 start / 2 send), barge-in
pc/legacy_20261111/                complete older desktop app source (overlay UI, core pipeline)
pc/patches_3540/                   scripts applied on the work laptop since the snapshot
phone/android/app/src/main/java/com/michel/voice/  WebView wrapper (MainActivity, BuildInfo)
```

## Contract other repos depend on
- `POST :8778/v1/chat/completions` — OpenAI schema; model id `michel-local` (robots use `/vector/v1`).
- `POST :8778/vector/v1/chat/completions` — short-answer variant for Vector/StackChan.
- `GET :8778/music/current`, `POST /music/{select,next,stop}`, `GET /music/stream/<file>`.
- `POST :8790/api/stt` (audio body) and `/api/tts` proxy to the voice server; `#k=<token>` seeds the
  client token into localStorage.

## Debug order
1. `curl -s :8778/health` (bridge) — if down, every client is dumb.
2. `curl -s :8792/health` / `:8791/health` — STT/TTS reachable from the bridge host.
3. Phone shows 401 -> token missing/expired (`token.txt` on the PWA host, `#k=` link).
4. Long silence before the first word -> LLM prefill/TTFT, not the bridge; check the LLM server log.

## Do not
- Do not commit `token.txt`, keys, `.env`, recordings, or any persona prompt.
- Do not switch the PWA to a different origin/port without updating `sw.js` cache version
  (the service worker pins assets; bump `CACHE` or the phone keeps old JS).
