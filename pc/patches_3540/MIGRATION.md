# 음성비서(비서) 시스템 — 구조 및 이식 기술문서

작성 2026-12-05 · 대상 독자: **이 시스템을 다른 하드웨어/다른 장소로 옮기려는 AI 에이전트(또는 사람)**
원칙: 이 문서의 명령은 그대로 실행 가능해야 한다. 값이 확실하지 않으면 **추측하지 말고 그 박스에서 확인**한다.

---

## 0. 이 문서를 읽는 에이전트에게 — 작업 규칙

1. **순서를 지켜라**: 4장(결정) → 5장(단계별 이식) → 6장(하드코딩 값 교체) → 7장(의존성) → 9장(검증).
2. **삭제 금지**: 지우지 말고 **휴지통**으로 보낸다(Windows: `Microsoft.VisualBasic.FileIO.FileSystem::DeleteFile(...,'SendToRecycleBin')`, 리눅스: `gio trash`).
3. **상태 변경 전 보고**: 서비스 재시작·프로세스 종료·빌드는 실행 전에 사용자에게 알린다. 최종 실행·테스트는 사용자가 한다.
4. **한 파일 = 한 실행 경로**: 래퍼 exe·대체 스크립트를 새로 만들지 않는다.
5. **검증 없이 "됐다"고 하지 않는다**: 각 단계의 `검증` 명령 출력을 근거로 보고한다.
6. **비밀값은 백업에 없다**: `secrets.env`, `voice_pwa/token.txt`, API 키는 이전 대상에서 **새로 발급/복사**한다.
7. 한글 파일명은 tar 로 옮기면 깨진다(`Invalid empty pathname` 실측) → **scp/zip** 을 쓴다.

---

### 주소 표기 규칙 (중요)

이 문서는 **IP 주소를 쓰지 않는다.** 다른 컴퓨터로 옮기면 주소가 반드시 바뀌고,
문서에 박아둔 숫자는 그 순간 거짓이 된다. 대신 **역할 이름**으로만 적는다.

| 표기 | 뜻 | 어디서 확인하나 |
|---|---|---|
| `<BC>` | 두뇌 박스(bc-250 역할)의 테일넷 주소 | 그 박스에서 `tailscale ip -4` |
| `<GPU>` | TTS/STT 서버 박스(2080ti 역할)의 테일넷 주소 | 같음 |
| `<CLIENT>` | 음성 클라이언트 박스(3540 역할)의 테일넷 주소 | 같음 |
| `<FUNNEL>` | 폰이 접속하는 공개 HTTPS 이름 | `tailscale serve status` |
| `127.0.0.1` | **그 박스 자신** (박스가 바뀌어도 변하지 않음) | – |

이전 작업의 첫 단계는 항상 **각 박스의 새 주소를 확인해 표로 적어두는 것**이다.

## 1. 시스템 개요

```
┌────────────────────┐        ┌──────────────────────────┐        ┌─────────────────────┐
│  폰 (안드로이드)    │        │  bc-250 (Bazzite 리눅스)  │        │ 2080ti (Windows GPU) │
│  PWA  voice/       │ HTTPS  │  두뇌·브리지·음악·매트릭스 │ HTTP   │ TTS 8791 / STT 8792  │
│  https://<funnel>  │───────►│  8778 브리지              │───────►│ (sohee / whisper)    │
└────────────────────┘  Funnel│  8790 PWA 프록시          │ tailnet│ GPU1 (22GB 개조)     │
                              │  5001 koboldcpp(Gemma 12B)│        └─────────────────────┘
                              └───────────▲──────────────┘
                                          │ HTTP (음성 대화 턴)
                              ┌───────────┴──────────────┐
                              │ 3540 (Windows 11 노트북)  │
                              │ MichelVoice.exe 엔진 8775 │
                              │  /control 8776 · 오버레이 │
                              │  마이크·스피커·화면       │
                              └──────────────────────────┘
```

| 박스 | OS / 자원 | 하는 일 | 핵심 포트 |
|---|---|---|---|
| **bc-250** (두뇌 박스) | Bazzite(불변), PS5 APU·Vulkan | 브리지(라우터+페르소나), PWA 서버, 음악 색인, koboldcpp 로컬 LLM, 매트릭스/안부 크론 | 8778 · 8790 · 5001 · 9119 · 8642 |
| **2080ti** (GPU 서버 박스) | Windows, RTX2080Ti 22GB×2 | TTS(Qwen3-TTS sohee) · STT(faster-whisper) · 영상/이미지(ComfyUI, 별개) | 8791 · 8792 |
| **3540** (음성 클라이언트 박스) | Windows 11, eGPU 2080Ti 11GB | 음성비서 엔진(HF speech-to-speech) + 오버레이 UI + 낭독/회의/번역 | 8775 · 8776 |
| **폰** | 안드로이드 | PWA로 대화·음악. STT/TTS는 폰 내장 또는 원격 | – |

### 데이터 경로 3개 (외우면 디버깅이 쉽다)

1. **폰 음성**: 폰 마이크 → (폰 안 STT 또는 8792) → 8778 브리지 → 5001 LLM/TTS 8791 → 폰 스피커
2. **3540 음성**: 마이크 → 엔진(8775)이 8792 STT·8778 LLM·8791 TTS를 직접 호출 → 스피커 재생
3. **텍스트/매트릭스**: 오버레이 입력 → 8778 브리지 → 답변 스트림 → 오버레이 `TextSpeaker` → 8791 (문장 단위)

---

## 2. 백업 인벤토리 (`H:\AI_Models\MichelVoice_BackUP`) — 2026-12-05 09:0x 동기화본

| 폴더 | 크기 · 파일수 | 무엇이 들어 있나 | 실행에 필요? |
|---|---|---|---|
| `bc250\` | 1.3 MB · 75 | 두뇌 스크립트·PWA·스킬·문서·`music.db` (+`README_bc250.md`) | **필요** |
| `TTS_STT_Server_backup\` | 8,748 MB · 7,895 | 2080ti 서버 **실행본만**(`VoiceServer.exe` **83,412,230 B**, 12-05 08:56 빌드) + `_internal` 4.6GB + `models` 3.9GB + `bin\ffmpeg` + `source` | **필요**(귀·입) |
| `BUILD TOOL\` | 7,652.1 MB · 51,391 | **공용 빌드 venv** — Python 3.12.14 · **131 패키지** · PyInstaller 6.22.3. 2080ti 음성서버 **와** 3540 음성비서 둘 다 이 하나로 빌드된다. `recipes\`(재빌드 레시피)·`requirements_buildtool.txt`(정본 목록)·`README.md` | 재빌드할 때만 |
| `MichelVoice_Portable_backup\` | 1,401 MB · 9,829 | 3540 음성비서 **앱 통째**(`MichelVoice.exe` 95,773,698 B, 07:43 빌드 + `_internal` 1.26GB + `core`·`src`·`overlay`·`source`) | **필요**(화면·마이크) |
| `Vector_Wire_pod_Portable_backup\` | 142.4 MB · 108 | Anki Vector 트레이+wire-pod. `VectorPod.exe` 8,627,712 B, chipper는 **`wire-pod\chipper\VectorPod.exe`로 개명**(VPN 예외 1개화). **`source\chipper-src.zip`**(605,613 B · .go 202개 · 한국어 패치본) = chipper 재빌드용 소스, **`source\WirePodInstaller-v1.2.18.exe`**(22,801,920 B) = **인증 실패 시 인증서 생성용** | 선택(로봇 쓸 때) |
| `MichelVoice_Android_App_backup\` | 0.1 MB · 2 | 폰 앱 패키지 | 선택 |
| `Stackchan 준비\` | 23.8 MB · 13 | xiaozhi 펌웨어 6종·`flash.bat`·프로토콜 명세·페르소나 (**원본 펌웨어 불가 확정**) | StackChan 구축 시 |
| `MIGRATION.md` | 20 KB | 이 문서 | – |

### 복원 = "폴더 복사" (설치·압축 해제 과정 없음)

| 백업 폴더 | 풀어놓을 위치 |
|---|---|
| `TTS_STT_Server_backup\` | `D:\TTS_STT_Server\` |
| `MichelVoice_Portable_backup\` | `D:\Ai_Model\MichelVoice_Portable\` |
| `Vector_Wire_pod_Portable_backup\` | `D:\Ai_Model\Vector_Wire_pod_Portable\` |
| `bc250\scripts\` · `bc250\voice_pwa\` | `~/.hermes/scripts\` (리눅스) |
| `BUILD TOOL\` | **옮기지 말 것.** 옮기면 아래 3곳의 절대경로를 같이 고쳐야 한다 |

### 이 백업본에 이미 반영된 수정 — 복사만 하면 적용된다

| 위치 | 확인된 마커 | 뜻 |
|---|---|---|
| `MichelVoice...\src\...\openai_realtime\audio_client.py:1286` | `_ls.start_speak_server(None)` | **8776 `/control` 상시 개방** (끼어들기 필수) |
| `MichelVoice...\overlay\app\voice_overlay.py:939` | `_carry` 병합 | 1~2글자 파편 헛소리 방지 |
| `TTS_STT_Server_backup\VoiceServer.exe` | 08:56 빌드 | 최신 우선(epoch)·페이싱·CUDA 자기재시작 포함 |
| `MichelVoice.exe` | 07:43 빌드 | **단일 인스턴스**(`Global\MichelVoice_3540`) + music_client 통합 |
| `VectorPod.exe` · `wire-pod\chipper\VectorPod.exe` | 이름 통일 | 단일 인스턴스(`Global\VectorPod_3540`), VPN 예외 1개 |

> ### ⚠ `BUILD TOOL` 을 다른 경로로 옮기면 반드시 같이 고칠 3곳 (2026-12-05 실측)
> venv는 절대경로를 박아두기 때문에 **옮기면 python.exe가 `ModuleNotFoundError: No module named 'encodings'`로 즉사**한다.
> 1. `BUILD TOOL\python\pyvenv.cfg` → `home = <BUILD TOOL>\base_python`
> 2. `BUILD TOOL\build_now.bat` → `set PY="<BUILD TOOL>\python\Scripts\python.exe"`
> 3. `D:\TTS_STT_Server\source\build_exe.bat` 7행 → `"<BUILD TOOL>\python\Scripts\python.exe"`
> (추가로 `python\Scripts\activate.bat`의 `VIRTUAL_ENV`도 확인. 검증: `python.exe -c "import torch;print(torch.__version__)"`)
>
> **uv가 만든 콘솔 런처(`Scripts\*.exe`)도 인터프리터 절대경로를 박고 있다.** 이 venv는 48개가
> `D:\Ai_Model\SpeechToSpeech\.venv\Scripts\python.exe`(없는 경로)를 가리켜 **이동 전부터 깨져 있었다.**
> 2026-12-05 조치: `pip.exe`·`pyinstaller.exe` 재생성 완료. 나머지는 필요할 때
> `python -m <모듈>` 로 호출하거나 `python -m pip install --force-reinstall --no-deps <패키지>` 로 재생성한다.
> (빌드 배치 `build_exe.bat`·`build_now.bat` 은 원래 `python.exe -m PyInstaller` 형태라 영향 없음)

> `MichelVoice_Portable_backup` 에는 **`meetings\`(회의록 5.9 MB)·`logs\`(1 MB)** 도 들어 있다(개인 데이터).
> 복사 후 지워도 실행에 지장 없다. 반대로 **`source\`는 지우지 마라** — 재빌드·수정의 기준본이다.

### 2026-12-05 빌드 환경 병합 (음성서버 + 음성비서 → 한 venv)

3540 빌드 venv(131개)와 2080 빌드 venv(123개)를 비교한 결과 **버전 충돌 0건**, 3540에만 있던 8개만 추가하면 끝이었다.

| 추가한 패키지 | 용도 |
|---|---|
| `comtypes 1.5.0` · `pycaw 20260927` | Windows COM · 음량 덕킹 |
| `PySide6_Essentials 6.12.1` · `shiboken6 6.12.1` | 오버레이 GUI |
| `soundcard 0.4.6` · `lxml 6.2.1` · `pypdf 7.2.0` · `python-docx 1.2.0` | 오디오 장치 · XML · PDF · Word 낭독 |

검증(실측): `torch 2.11.0+cu128` cuda **True** · `transformers 5.18.0` · `faster_whisper 1.2.1` · `faster_qwen3_tts 0.5.4` ·
`PySide6`·`pycaw`·`comtypes`·`docx`·`pypdf`·`soundcard` **전부 import OK** · PyInstaller **6.22.3**.

재빌드 레시피는 `BUILD TOOL\recipes\` 에 있다:
- `michelvoice\` — `build_light5.bat`(venv 경로를 `..\..\python\Scripts\python.exe`로 수정) · `_assemble_portable.py` · `michel_voice.py` · `music_client.py` · `README.txt`
- `wirepod\README.txt` — **Go 빌드**(이 venv 무관). chipper 소스는 `Vector_Wire_pod_Portable_backup\source\chipper-src.zip` 에 보관(2026-12-05 추출, 로컬 한국어 패치 포함)

`bc250\` 구성:
```
bc250\README_bc250.md          ← bc-250 쪽 설명·복원 절차·무결성 목록
bc250\scripts\                 voice_matrix_bridge.py(핵심) music_lib.py music.db voice_direct.py
                               voice_schedule.py voice_vision.py voice_reminders.json win3540.py
                               sync_voice_bundle.py refresh_voice_bundle.py pull_voice_bundle.py
bc250\voice_pwa\               server.py README.md static\{index.html,music.js,sw.js,manifest.json,icon-*}
bc250\skills\local-voice-gateway\   SKILL.md + references\*.md  (운영 지식 정본 42편)
bc250\docs\                    TTS-문제이력.md 음성비서-문제이력.md 완료보고 2편 핸드오프
                               dev_patch_scripts_20261205.zip (1,402,589 B — 12-05 패치 이력:
                               패치/롤백 스크립트 10종 + 이전 버전 .bak 30여 개)
```

---

## 3. 이식 전 반드시 확정할 것 (사용자에게 묻는다)

| 항목 | 선택지 | 기본 권장 |
|---|---|---|
| 박스 구성 | ①3박스 유지 ②2080ti에 음성서버+음성비서 통합 ③bc-250까지 한 대로 | **①유지**(GPU·오디오 장치가 분리되는 게 안정적) |
| GPU | 2080ti 22GB 2장 유지 / 1장 / 12GB급으로 축소 | TTS+STT 합계 **약 4.1GB**면 충분 → 12GB 카드도 가능 |
| STT를 CPU로? | 가능/불가 | **불가**(i7-12700 int8 실측 **RTF 1.76**) → GPU 유지 |
| 폰 접속 | Tailscale Funnel(공개 HTTPS) / 같은 LAN / Tailscale 전용 | Funnel 유지(중국 회선에서 간헐 끊김 감수) |
| 도메인·호스트명 | funnel 이름이 바뀌면 폰 PWA·북마크 갱신 필요 | 이전 후 새 이름 고정 |
| 음악 라이브러리 | 함께 옮길지(2.6GB) / 새로 스캔 | `music.db`만 옮기고 경로 재스캔 |

---

## 4. 이식 절차

### Phase 0 — 사전 준비 (30분)

1. 테일넷 가입·각 박스 Tailscale 설치, **IP 확인**(문서의 100.x 값이 바뀐다):
   ```bash
   tailscale ip -4          # 리눅스
   ```
   ```powershell
   tailscale ip -4          # Windows
   ```
2. 백업 검증(각 폴더 파일 수·해시):
   ```powershell
   Get-ChildItem "H:\AI_Models\MichelVoice_BackUP\bc250" -Recurse -File | Measure-Object   # 75개
   ```
3. 비밀값 준비(별도 보관): `secrets.env`(네이버 SMTP·매트릭스·각종 API 키), `voice_pwa/token.txt`, `core/hermes_key.txt`
4. 2080ti CUDA 드라이버 버전 기록(같은 계열 사용 권장): `nvidia-smi --query-gpu=driver_version --format=csv`

---

### Phase 1 — bc-250(두뇌) 이전

**전제**: 리눅스(Bazzite/Fedora계) + Vulkan 가능 GPU(없으면 CPU로도 동작하나 느림)

1. 파이썬 스크립트 배치
   ```bash
   mkdir -p ~/.hermes/scripts
   cp bc250/scripts/*.py ~/.hermes/scripts/
   cp bc250/scripts/voice_reminders.json ~/.hermes/scripts/
   cp bc250/scripts/music.db ~/.hermes/scripts/
   chmod +x ~/.hermes/scripts/win3540.py
   ```
2. **LLM(koboldcpp)** — 브리지의 두뇌. 모델 파일은 백업에 없다(별도 보관).
   ```bash
   # 예시(기존 박스 실측 구성)
   koboldcpp-linux-x64-nocuda \
     --model <모델>.gguf --mmproj <mmproj>.gguf \
     --usevulkan 0 --gpulayers 99 --contextsize 65536 --quantkv q8_0 \
     --blasbatchsize 256 --threads 6 --jinja --jinja_tools \
     --gendefaults '{"rep_pen":1.15,"rep_pen_range":1024}' \
     --port 5001 --host 0.0.0.0
   ```
   검증: `curl -s http://127.0.0.1:5001/v1/models | head -c 200`
3. **브리지(8778)** — `voice_matrix_bridge.py` 상단의 `LISTEN_HOST`를 새 테일넷 IP로 바꾼다.
   systemd user 유닛(이름 고정 권장): `~/.config/systemd/user/hermes-voice-bridge.service`
   ```ini
   [Unit]
   Description=Hermes voice <-> Matrix context bridge (8778)
   After=network-online.target
   [Service]
   ExecStart=/usr/bin/python3 %h/.hermes/scripts/voice_matrix_bridge.py
   Restart=on-failure
   Environment=PYTHONUNBUFFERED=1
   [Install]
   WantedBy=default.target
   ```
   ```bash
   systemctl --user daemon-reload && systemctl --user enable --now hermes-voice-bridge
   systemctl --user status hermes-voice-bridge --no-pager
   ```
   검증: `curl -s http://<tailnet-ip>:8778/music/now`
4. **PWA(8790)**
   ```bash
   cp -r bc250/voice_pwa ~/.hermes/scripts/voice_pwa
   echo "<새 토큰>" > ~/.hermes/scripts/voice_pwa/token.txt && chmod 600 $_
   # 유닛: voice-pwa.service → ExecStart=<python> %h/.hermes/scripts/voice_pwa/server.py
   ```
   검증: `curl -s http://127.0.0.1:8790/ | head -3`
5. **외부 노출(Tailscale Funnel)**
   ```bash
   tailscale funnel --bg --set-path /voice http://127.0.0.1:8790
   tailscale serve status
   ```
6. **음악 라이브러리**(선택): `~/음악`에 m4a/mp3 배치 후 재스캔
   ```bash
   python3 ~/.hermes/scripts/music_lib.py scan     # 또는 브리지 /music/scan
   ```

---

### Phase 2 — 2080ti(귀·입) 이전

**전제**: NVIDIA GPU(CUDA) + Windows 10/11. TTS+STT 합계 VRAM **약 4.1GB**.

1. 폴더 복원: `D:\TTS_STT_Server\` 로 `TTS_STT_Server_backup\` 내용을 푼다.
   - 필수: `VoiceServer.exe`, `_internal\`(4.6GB), `models\`(3.9GB), `bin\ffmpeg.exe`(mp3 스트리밍에 사용), `tray_icon.ico`
   - 없어도 되는 것: `build\`(빌드 잔재 — 재빌드 시 자동 생성)
2. GPU 지목: `voice_server.json`
   ```json
   { "gpu": 1 }
   ```
   (카드가 1장뿐이면 `0`. 트레이 → GPU 선택으로도 바뀐다.)
3. 첫 실행 + 모델 로드 확인
   ```powershell
   D:\TTS_STT_Server\VoiceServer.exe
   # logs\tts_live.log 에 "loaded in …", "listening 0.0.0.0:8791"
   ```
   ```powershell
   curl.exe -s http://127.0.0.1:8791/health      # {"ok":true,"sample_rate":24000,"speaker":"sohee"}
   curl.exe -s http://127.0.0.1:8792/health      # {"ok":true,"model":"faster-whisper-large-v3-turbo","device":"cuda"}
   ```
4. 자동 시작: `VoiceServer.lnk`를 `shell:startup`에 넣는다(관리자 권한 예약작업 아님 — 사용자 정책).
5. 방화벽: 테일넷 인터페이스에서 8791/8792 인바운드 허용(공인 노출 금지).
6. **재빌드가 필요할 때만**: 빌드 venv `H:\AI_Models\MichelVoice_BackUP\BUILD TOOL\python`
   ```powershell
   taskkill /F /IM VoiceServer.exe
   D:\TTS_STT_Server\source\build_exe.bat        # 로그: logs\build.log, 2.5~3분
   ```
   - `build\work`가 없으면 배치가 먼저 만든다(과거 warn-*.txt FileNotFoundError 재발 방지)
   - **빌드 venv의 `pyvenv.cfg` `home`이 `<BUILD TOOL>\base_python`을 가리킨다** → 그 폴더가 없으면 복원 필요

---

### Phase 3 — 3540(화면·마이크) 이전

**전제**: Windows 노트북 + 마이크/스피커. GPU는 선택(TTS/STT를 원격에서 받으므로 **없어도 동작**).

1. 포터블 복사: 백업 `MichelVoice_Portable_backup\` → `D:\Ai_Model\MichelVoice_Portable\` (통째 복사, 설치 없음)
   - 실행에 필요한 것: `MichelVoice.exe`, `_internal\`, `core\`, `src\`, `overlay\app\`, `assets\`, `models\`(34MB), `library\`
   - `source\`는 백업/재빌드용, 없어도 실행됨
2. **엔진 실행 인자**에서 주소 3개를 새 환경에 맞춘다(런처: `core\run_voice.py` 또는 오버레이 설정):
   ```
   --openai_stt_base_url  http://<2080ti>:8792/v1
   --tts openai --openai_tts_base_url http://<2080ti>:8791/v1 --openai_tts_voice sohee --openai_tts_language korean --openai_tts_stream true --openai_tts_response_format pcm
   --llm_backend chat-completions --responses_api_base_url http://<bc250>:8778/v1
   --local_audio_interrupt_response true --local_audio_echo_cancellation true --local_audio_playback_buffer_ms 300
   --port 8775
   ```
3. **런타임 패치 2개가 반드시 살아 있어야 한다**(없으면 barge-in이 안 된다):
   - `src\speech_to_speech\api\openai_realtime\audio_client.py` → 재생 프록시 등록 시 `local_speak.start_speak_server(None)` (8776 `/control` 상시 개방)
   - `overlay\app\voice_overlay.py` → `TextSpeaker.feed()` 에서 의미 글자 2개 미만 조각 병합
   검증:
   ```powershell
   netstat -ano | findstr ":8775 :8776"
   curl.exe -s -X POST -H "Content-Type: application/json" -d "{\"action\":\"cancel\"}" http://127.0.0.1:8776/control
   # 기대: {"ok":true,"cleared":{...,"playback":"cleared"}}
   ```
4. 단일 실행 가드: exe가 `Global\MichelVoice_3540` 뮤텍스를 잡는다(중복 실행은 30초 대기 후 조용히 종료). 기본 모드에서만 걸고 `--music-client/--reader/--engine-launcher/local` 자식은 통과.

---

### Phase 4 — 폰(PWA)

1. Funnel 주소가 바뀌면 폰 북마크/홈 아이콘 갱신: `<FUNNEL>/voice/`
2. 첫 실행 시 토큰 입력(서버 `token.txt`와 동일)
3. **UI 수정 시** `static/sw.js`의 `CACHE` 문자열(`michel-voice-vNN`)을 올리고, 폰에서 새로고침 2회(서비스워커 캐시)

---

### Phase 5 — 통합 검증 (순서대로)

| # | 시나리오 | 기대 결과 | 확인 |
|---|---|---|---|
| 1 | 2080ti TTS/STT health | 둘 다 `ok:true` | Phase 2 명령 |
| 2 | 폰에서 "지금 몇 시야" | 즉답(모델 미경유, ~0초) | 폰 화면 |
| 3 | 폰에서 날씨 질문 | 실조회 응답(~수 초) | 브리지 로그 |
| 4 | 3540 음성 대화 | 비서 목소리로 답, 첫 소리 1~3초 | `logs\last-run.log` |
| 5 | **발화 중 끼어들기(음성·텍스트)** | 1초 안에 무음, 새 답변 시작 | 2080ti `stream break/text superseded`, 3540 `/control` |
| 6 | 음악 "틀어줘" | 요청한 기기에서 재생 | `/music/now` |
| 7 | 예약 "10분 뒤 알려줘" | 지정 시각 알림 | `voice_reminders.json` |

---

## 5. 반드시 바꿔야 하는 하드코딩 값

이전하면 IP·호스트가 바뀐다. 아래를 **전부** 찾아 고친다(빠뜨리면 "연결 실패"가 조용히 난다).

| 파일 | 값 | 현재 | 새 환경 |
|---|---|---|---|
| `voice_matrix_bridge.py` | `LISTEN_HOST` / `LISTEN_PORT` | bc-250 자신의 테일넷 주소 / `8778` | 새 bc-250 주소 |
| `voice_matrix_bridge.py` | `TARGET`(LLM) | `127.0.0.1:5001` | 그대로(같은 박스면) |
| `voice_pwa/server.py` | 브리지 프록시 대상 | `bc-250주소:8778` | 새 bc-250 주소 |
| `voice_pwa/static/index.html`·`music.js` | API 경로 | 같은 출처(`/voice/api/...`) | 그대로 |
| 2080ti `voice_server.json` | `gpu` | `1` | 새 카드 인덱스 |
| 3540 엔진 인자 | `--openai_stt_base_url` / `--openai_tts_base_url` / `--responses_api_base_url` | `2080ti주소:8792` · `2080ti주소:8791` · `bc-250주소:8778` | 새 주소들 |
| 3540 `core/voice_config.json` | TTS/STT 주소 | 위와 동일 | 새 IP들 |
| Vector wire-pod `settings.json` | tts/stt/llm 주소 | 위와 동일 | (로봇 쓸 때만) |

찾는 명령:
```bash
grep -rnE "([0-9]{1,3}\.){3}[0-9]{1,3}:[0-9]+" ~/.hermes/scripts/*.py ~/.hermes/scripts/voice_pwa
```
```powershell
Select-String -Path D:\Ai_Model\MichelVoice_Portable\core\*.json,D:\Ai_Model\MichelVoice_Portable\core\*.py -Pattern "(\d{1,3}\.){3}\d{1,3}"
```

---

## 6. 의존성·버전 (실측)

| 위치 | 구성 |
|---|---|
| bc-250 | Python 3.9+ (aiohttp), koboldcpp(nocuda 빌드 + Vulkan), tailscale, systemd user units |
| 2080ti 서버 | **Python 3.12.14** · torch **2.11.0+cu128** · transformers **5.18.0 고정**(5.22는 `upsample` 충돌) · faster-whisper 1.2.1 · ctranslate2 4.8.5 · faster-qwen3-tts 0.5.4 · PyInstaller 6.22.3 |
| 3540 엔진 | Python 3.12 venv(`overlay/.venv`는 오버레이용 별도) · HF speech-to-speech 1.1.0 · PySide6 · comtypes/pycaw(음량·덕킹) |

- 2080ti 패키지 정본: `D:\TTS_STT_Server\source\requirements_locked.txt` (125개)
- **빌드 venv 정본(합집합 131개)**: `H:\AI_Models\MichelVoice_BackUP\BUILD TOOL\requirements_buildtool.txt` · 빌드 venv `H:\AI_Models\MichelVoice_BackUP\BUILD TOOL\python`
- 3540 패키지 정본: `MichelVoice_Portable\source\requirements_build.txt` (131개)
- **transformers 5.18.0 고정 이유**: 5.22+에서 `property 'upsample' has no setter`로 TTS 로드 실패. sm_75(Turing)에서 fp16은 assert → **bf16**.

---

## 7. 알려진 함정 (전부 실측 — 반복하지 말 것)

### bc-250 / 리눅스
- **`SOUL.md`는 세션 시작 시 1회만 로드** → 페르소나 수정은 새 세션에서 확인해야 반영된다.
- 브리지가 요청의 system 메시지를 **자기 페르소나로 갈아끼운다** → 클라이언트 쪽 페르소나는 사문(死文).
- 음악은 **요청한 기기에서만 재생**(bc-250에 오디오 장치 없음, `Dummy Output`).
- PWA UI 변경은 **`sw.js` CACHE 버전**을 올려야 폰에 반영(브라우저 재시작만으로는 안 됨).

### 2080ti / TTS·STT
- **TTS·STT는 한 프로세스·한 CUDA 컨텍스트**다. 하나가 죽으면 둘 다 500이 된다.
- CUDA 컨텍스트는 **프로세스 안에서 복구 불가** → 재시작만이 답(현재: 자동 재시작 3회/10분 제한).
- **무음 오디오로 STT 생존을 판정하지 마라**: VAD가 CUDA 전에 걸러 `200 + 빈 문자열`(4ms)을 준다. 실제 음성 WAV로 확인.
- **실행 중 `taskkill /F`는 `nvlddmkm 153` 이벤트를 남긴다**(종료 부작용). 진짜 TDR은 `id=14` + XML 문구 `TDR occurred on GPUID`.
- 빌드 중 exe 덮어쓰기 실패 → **반드시 먼저 종료**.
- `bin\ffmpeg.exe`는 mp3 스트리밍 경로에서 **실제로 쓰인다**(지우면 mp3만 실패).

### Vector / wire-pod
- **인증(페어링)이 실패하면 손으로 못 만든다** — BLE 핸드셰이크가 필요하기 때문.
  → 백업의 `source\WirePodInstaller-v1.2.18.exe`(22,801,920 B, md5 `1953da94…`)를 설치해 **인증만** 하고,
  `certs\cert.crt`(749 B)·`cert.key`(891 B)·`server_config.json`(223 B) + `chipper\jdocs\`·`session-certs\`를
  포터블 `wire-pod\` 로 복사한 뒤 **설치본을 언인스톨**한다(둘 다 살아 있으면 로봇이 엉뚱한 서버에 붙는다).
- **인증서를 만들 때 VPN은 끈다** — 198.18.0.0/15가 SAN에 박히면 이후 전부 실패(과거 사고).
- `chipper\apiConfig.json`의 `temp`/`top_p`가 0이면 LLM이 빈 응답을 준다(0.85/0.95로 교정 이력).
- chipper는 이름을 `VectorPod.exe`로 유지한다(VPN 예외 1개화). 재빌드 소스는 `chipper-src.zip`.

### 3540 / 음성비서
- `/control`(8776)이 안 열리면 텍스트 끼어들기가 **조용히 무효**가 된다(`except: pass`). 8775만 열려 있으면 증상이 안 보인다.
- 문장 분할 파편(1~2글자)을 TTS로 보내면 **8~10초 헛소리**가 나온다 → 병합/skip 필요.
- TTS가 재생보다 빠르면 클라이언트 큐에 수십 초가 쌓여 **끊어도 계속 재생**된다 → 서버측 페이싱(lead 0.5s)이 정답.
- Blender 소켓(9877)은 **Blender가 응답하지 않으면 15초 타임아웃**이다. 긴 작업은 분리 실행+로그 폴링.

---

## 8. 재해 복구 요약

| 손실 | 복구 |
|---|---|
| bc-250 전체 | Phase 1 (스크립트·PWA·스킬) + `secrets.env` 별도 + koboldcpp 모델 재배치 + `music.db` |
| 2080ti 서버 | Phase 2 폴더 복원(모델 포함), `voice_server.json` gpu 설정 |
| 3540 앱 | Phase 3 포터블 복사(`MichelVoice_Portable_backup`). 런타임 패치 2개는 **백업본에 이미 포함**(2장 표) |
| 폰 PWA | 서버의 `voice_pwa/`만 있으면 복구. 토큰 재입력 |
| 대화·기록 | `voice_log.jsonl`(폰), 3540 `logs\last-run.log` — **백업에 미포함**(개인정보) |

---

## 9. 이 시스템의 현재 수정 이력(요약)

### 2026-12-05 BUILD TOOL 이동 후 검증 (실측)

| 항목 | 값 |
|---|---|
| 인터프리터 | Python **3.12.14** (`sys.prefix` = 새 경로) |
| torch | **2.11.0+cu128**, `cuda.is_available()` = **True** |
| PyInstaller | **6.22.3** (`python -m`·`pyinstaller.exe` 둘 다) |
| 패키지 | **126개** (`python -m pip freeze`) |
| 고친 곳 | `pyvenv.cfg` · `BUILD TOOL\build_now.bat` · `D:\TTS_STT_Server\source\build_exe.bat` |

### 2026-12-05 (한 날에 5건)

| # | 수정 | 산출물(백업 내) |
|---|---|---|
| ① | TTS **barge-in 즉시 중단** — 서버 최신우선(epoch)·페이싱(lead 0.5s)·청크4 + 3540 `8776 /control` 개방 + 파편 병합 | `VoiceServer.exe` 83,412,230 B(08:56) · `MichelVoice.exe` 95,773,698 B(07:43) |
| ② | CUDA 치명 오류 시 **자기 재시작**(10분 3회 제한) | `TTS_STT_Server_backup\source\voice_server.py` |
| ③ | **중복 실행 방지** — `Global\MichelVoice_3540` / `Global\VectorPod_3540` 뮤텍스(30초 재시도, 조용히 종료) | 두 exe |
| ④ | **music_client exe 통합**(외부 .py 불필요, `MICHEL_ROOT`로 경로 고정) | `michel_voice.py`·`music_client.py` |
| ⑤ | **Vector chipper 이름 통일** — `chipper.exe` → `VectorPod.exe` (VPN 프로그램 예외 1개로) | `wire-pod\chipper\VectorPod.exe` 52,041,993 B |

상세: `bc250\docs\TTS-문제이력.md` · `bc250\docs\음성비서-문제이력.md` · `bc250\docs\COMPLETE_20261205_dedupe.md` ·
`bc250\skills\local-voice-gateway\references\tts-bargein-abort.md` · `...\single-instance-guard.md`
- 백업 규칙: **삭제 금지(휴지통)**, 설정 변경 전 백업 폴더(`~/AI/hermes_backup/<시각>/`), 비밀값은 백업에 넣지 않음.
