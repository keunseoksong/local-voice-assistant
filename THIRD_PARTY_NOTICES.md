# Third-party notices / 서드파티 고지

This repository is released under the MIT license (see `LICENSE`) for the code we wrote.
It also contains or depends on the third-party components listed below. Their licenses apply to
their own parts, and the notices here are kept so redistributors can comply with them.

이 저장소의 **자체 작성 코드**는 MIT(아래 `LICENSE`)다. 함께 들어 있거나 의존하는 서드파티 구성요소는
아래 목록의 라이선스를 따르며, 재배포 시 고지 의무를 지킬 수 있도록 이 파일을 함께 둔다.

| Component | License | How it is used here |
|---|---|---|
| aiohttp | Apache-2.0 | runtime dependency of the bridge / PWA server |
| pystray, Pillow | LGPL-3.0 / HPND | runtime dependency of the desktop tray (not bundled) |
| PySide6 | LGPL-3.0 | runtime dependency of the desktop overlay (not bundled) |
| faster-whisper | MIT | calls the STT service (model lives in `local-voice-server`) |
| Qwen3-TTS | Apache-2.0 | calls the TTS service (model lives in `local-voice-server`) |
| Web Speech API / browser TTS | browser-provided | optional on-device path in the PWA |

Notes
- The desktop app is shipped as source (snapshot + patches); no LGPL binaries are redistributed.
  If you freeze it with PyInstaller, include the LGPL notices of the bundled libraries.
- No models or weights are included here.
