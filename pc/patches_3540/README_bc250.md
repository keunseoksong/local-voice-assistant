# bc-250 — 음성비서/비서 시스템 사본

백업 일시: 2026-12-05 09:09 (bc-250에서 전송)
이 폴더는 **집 bc-250(리눅스/Bazzite)** 쪽 구성요소만 담고 있다.
같은 상위 폴더(`H:\AI_Models\MichelVoice_BackUP`)에 다른 두 박스의 백업이 함께 있다.

```
H:\AI_Models\MichelVoice_BackUP\
    bc250\                           ← 이 폴더 (bc-250: 두뇌·브리지·폰PWA·음악·문서)
    TTS_STT_Server_backup\            (2080ti: TTS 8791 / STT 8792 실행본, 8.7 GB)
    BUILD TOOL\                      (재빌드용 Python 3.12 venv — 여러 앱 공용, 7.4 GB)
    MichelVoice_Portable_backup\      (3540: 음성비서 앱 통째, 1.4 GB)
    Vector_Wire_pod_Portable_backup\  (3540: Vector 로봇 wire-pod, 141.8 MB)
    MichelVoice_Android_App_backup\   (폰 앱 패키지)
    Stackchan 준비\                   (StackChan xiaozhi 펌웨어·프로토콜·핸드오프)
    MIGRATION.md                     (전체 이식 기술문서 — 먼저 읽을 것)
```

---

## 1. 이 시스템이 어떻게 돌아가나 (포트·역할)

```
[폰 PWA]  <FUNNEL>/voice/   (bc-250:8790, Tailscale Funnel)
     │  STT/TTS는 폰 안에서(브라우저) 또는 원격 서버 사용
     ▼
[bc-250] voice_pwa/server.py ── 프록시 ──► voice_matrix_bridge.py  (8778)
     │                                        ├─ 결정론 라우터: 시각·예약·음악·날씨·환율
     │                                        ├─ 비서 페르소나 + 로컬 LLM(koboldcpp 5001)
     │                                        └─ /music/* (곡 선택·재생 지시·상태)
     ├─ 콘솔/매트릭스  : 9119 대시보드, 매트릭스 봇
     └─ 음악 라이브러리: ~/음악(m4a/mp3) + music_lib.py → music.db(색인)
                │
                ▼
[2080ti] VoiceServer.exe : TTS 8791(sohee) · STT 8792(whisper) · GPU1
[3540]   MichelVoice.exe : 음성비서 엔진(HF s2s, 8775) + 오버레이 + /control(8776)
```

- **두뇌는 bc-250**(브리지·페르소나·라우터), **귀/입은 2080ti**(STT/TTS), **화면·마이크는 3540/폰**.
- bc-250에는 오디오 장치가 없다 → 곡 재생은 **요청한 기기**(폰 PWA / 3540)가 한다.

---

## 2. 파일 역할

| 파일 | 역할 |
|---|---|
| `scripts/voice_matrix_bridge.py` | **핵심**. 8778 브리지. 결정론 라우터(시각·예약·음악·날씨·환율·검색), 비서 페르소나 로드, 스트림 중계, 음악 오너 라우팅 |
| `scripts/voice_direct.py` | 결정론 응답/직결 처리 보조 모듈 |
| `scripts/music_lib.py` + `music.db` | 음악 라이브러리 색인(스캔·검색·저장). `music.db`는 재생성 가능 |
| `scripts/voice_schedule.py` / `voice_reminders.json` | 말로 하는 예약 알림 |
| `scripts/voice_vision.py` | 사진 입력(비전) 경로 |
| `scripts/win3540.py` | 클라이언트 박스 Blender 소켓(9877, 테일넷) 원격 실행 클라이언트 — 3540 수정·조회에 사용 |
| `scripts/sync_voice_bundle.py` 등 | 음성 번들(3540 정본) 동기화 도구 |
| `voice_pwa/server.py` | 폰 PWA 서버(정적 + `/api/*` 프록시). 8790 |
| `voice_pwa/static/index.html` | 폰 UI(마이크 토글·진동·음악 위젯) |
| `voice_pwa/static/music.js` | 폰 음악 재생·볼륨 덕킹 |
| `voice_pwa/static/sw.js` | 서비스워커. **UI 변경 시 CACHE 버전(michel-voice-vNN)을 올려야 폰에 반영** |
| `voice_pwa/README.md` | PWA 자체 설명 |
| `skills/local-voice-gateway/` | **운영 지식 정본**(SKILL.md + references 42편). 음성 스택·PWA·음악·패키징·barge-in 함정 |
| `docs/` | 2026-12-05 작업 보고서(문제이력 2편 + 완료보고 + 중복실행 핸드오프) |

---

## 3. 일부러 넣지 않은 것

| 제외 | 이유 |
|---|---|
| `voice_pwa/token.txt`, `.hermes/scripts/secrets.env` | **비밀값**. 백업본에 넣지 않는다(복원 후 새로 발급/복사) |
| `voice_pwa/voice_log.jsonl` | 개인 대화 로그(데이터) |
| `voice_pwa/static/apk/`, `static/dl/` (133MB) | 배포용 바이너리·다운로드 캐시(다른 백업/원본에서 복구) |
| `*.bak_*`, `__pycache__` | 중간 산출물 |
| `~/음악` 라이브러리 | 미디어 데이터(별도 보관). `music.db`만 있으면 재스캔 가능 |

---

> 주소는 이전할 때 바뀌므로 IP를 적지 않는다. `<BC>`·`<GPU>`·`<CLIENT>`·`<FUNNEL>` 표기 설명은 같은 폴더의 `..\MIGRATION.md` 1장 참고.

## 4. 복원 절차 (bc-250)

1. 스크립트 복사
   ```bash
   cp bc250/scripts/*.py ~/.hermes/scripts/
   cp bc250/scripts/voice_reminders.json ~/.hermes/scripts/
   cp bc250/scripts/music.db ~/.hermes/scripts/     # 없으면 music_lib.py로 재스캔
   ```
2. PWA 복사
   ```bash
   cp -r bc250/voice_pwa ~/.hermes/scripts/voice_pwa
   # token.txt 는 새로 만들고, systemd/user 서비스에서 8790 포트로 기동
   ```
3. 비밀값 복원: `~/.hermes/scripts/secrets.env`(별도 보관) — 없으면 브리지가 외부 API 호출에서 실패
4. 기동·확인
   ```bash
   curl -s http://127.0.0.1:8778/music/now        # 브리지 살아있나
   curl -s http://127.0.0.1:8790/ | head -3       # PWA
   ```
5. 스킬 복사(에이전트가 같은 지식으로 작업하게)
   ```bash
   cp -r bc250/skills/local-voice-gateway ~/.hermes/skills/mlops/
   ```

---

## 5. 이 백업 시점의 상태(중요)

- **barge-in 즉시 중단** 문제는 2026-12-05에 3박스 협동으로 해결됨. 관련 내용은 `docs/TTS-문제이력.md`, `docs/음성비서-문제이력.md`와
  `skills/local-voice-gateway/references/tts-bargein-abort.md` 참고.
  - 2080ti: 모든 TTS 요청 **최신 우선(epoch)** + **페이싱(lead 0.5s)** + 청크 4 + CUDA 치명오류 자기재시작
  - 3540: 엔진 **8776 `/control`** 상시 개방(`start_speak_server(None)`) + 문장 파편 병합
- 브리지(8778)는 **로컬 LLM(koboldcpp 5001)** 을 두뇌로 쓴다. 모델·서버는 이 백업에 없다.
- 폰 PWA UI를 고쳤다면 `static/sw.js`의 `CACHE` 문자열을 올리고 폰에서 새로고침 2회.

---

## 6. 무결성 목록 (파일 / 크기 / md5 앞 10자리)

| 파일 | 크기 | md5 |
|---|---|---|
| `scripts/music.db` | 155,648 B | `ff98617892` |
| `scripts/music_lib.py` | 19,599 B | `93d25962e9` |
| `scripts/pull_voice_bundle.py` | 3,208 B | `915bbebda1` |
| `scripts/refresh_voice_bundle.py` | 12,582 B | `872da0a630` |
| `scripts/sync_voice_bundle.py` | 7,021 B | `f6563e2cc2` |
| `scripts/voice_direct.py` | 40,027 B | `40954b7cf0` |
| `scripts/voice_matrix_bridge.py` | 76,453 B | `9b749fdc4a` |
| `scripts/voice_reminders.json` | 602 B | `93dfae1d80` |
| `scripts/voice_schedule.py` | 4,998 B | `42968c76ac` |
| `scripts/voice_vision.py` | 9,418 B | `7fc582cd63` |
| `scripts/win3540.py` | 3,265 B | `f1b303a499` |
| `skills/local-voice-gateway/SKILL.md` | 118,343 B | `14540ee779` |
| `skills/local-voice-gateway/references/android-apk-wrapper.md` | 5,549 B | `aebc44fa75` |
| `skills/local-voice-gateway/references/app-lifecycle.md` | 20,152 B | `1754b1efec` |
| `skills/local-voice-gateway/references/barge-in-and-tts-serialization.md` | 35,002 B | `d02d45f406` |
| `skills/local-voice-gateway/references/direct-data-lookup.md` | 14,815 B | `312546e448` |
| `skills/local-voice-gateway/references/direct-koboldcpp-mode.md` | 25,017 B | `0a2b41557c` |
| `skills/local-voice-gateway/references/document-reader.md` | 29,356 B | `529992cafc` |
| `skills/local-voice-gateway/references/embodied-device-xiaozhi.md` | 12,215 B | `812036987a` |
| `skills/local-voice-gateway/references/embodied-split-architecture.md` | 14,052 B | `32fcf19b63` |
| `skills/local-voice-gateway/references/encoding-conversion.md` | 2,633 B | `434c9e8db5` |
| `skills/local-voice-gateway/references/external-ai-debug-handoff.md` | 5,195 B | `fb094f6521` |
| `skills/local-voice-gateway/references/hermes-session-bridge.md` | 5,936 B | `343517a0ad` |
| `skills/local-voice-gateway/references/hf-speech-to-speech.md` | 32,979 B | `4a6f1fb996` |
| `skills/local-voice-gateway/references/image-input.md` | 11,766 B | `875bdabd64` |
| `skills/local-voice-gateway/references/meeting-and-translation.md` | 26,308 B | `20dbb98430` |
| `skills/local-voice-gateway/references/music-subsystem.md` | 54,355 B | `f9d42682c6` |
| `skills/local-voice-gateway/references/overlay-buttons.md` | 8,444 B | `3ca836aa15` |
| `skills/local-voice-gateway/references/overlay-hardening.md` | 5,909 B | `84598c6a45` |
| `skills/local-voice-gateway/references/overlay-ui-pitfalls.md` | 7,350 B | `908f8304ec` |
| `skills/local-voice-gateway/references/overlay-ui.md` | 29,536 B | `e35ff99348` |
| `skills/local-voice-gateway/references/performance-triage.md` | 11,440 B | `c9df8b8d40` |
| `skills/local-voice-gateway/references/persona-consolidation.md` | 9,026 B | `2df20f06bc` |
| `skills/local-voice-gateway/references/phone-pwa-client.md` | 70,348 B | `09b705b028` |
| `skills/local-voice-gateway/references/pitfalls.md` | 35,600 B | `8d8c9b95f0` |
| `skills/local-voice-gateway/references/portable-exe-with-engine.md` | 8,543 B | `4a71114626` |
| `skills/local-voice-gateway/references/portable-venv-relocation.md` | 7,170 B | `57f8ab6929` |
| `skills/local-voice-gateway/references/proactive-gate.md` | 17,942 B | `bfa71198fe` |
| `skills/local-voice-gateway/references/reader-playback-latency.md` | 23,326 B | `787b722152` |
| `skills/local-voice-gateway/references/reader-text-prep.md` | 25,775 B | `5b139b47d3` |
| `skills/local-voice-gateway/references/reminders-and-meeting.md` | 48,497 B | `d23e9afcf6` |
| `skills/local-voice-gateway/references/remote-voice-server.md` | 3,394 B | `bd12243fea` |
| `skills/local-voice-gateway/references/robot-companion-terminals.md` | 11,215 B | `cab8d9476b` |
| `skills/local-voice-gateway/references/single-instance-guard.md` | 6,893 B | `ae0dc8886b` |
| `skills/local-voice-gateway/references/stt-backend-choice.md` | 8,565 B | `bb0dcc4997` |
| `skills/local-voice-gateway/references/tts-bargein-abort.md` | 6,291 B | `fddbad283f` |
| `skills/local-voice-gateway/references/tts-http-endpoint.md` | 15,391 B | `70388aef85` |
| `skills/local-voice-gateway/references/tts-stt-server-consolidation.md` | 8,031 B | `caffc54cc6` |
| `skills/local-voice-gateway/references/vector-wirepod-korean.md` | 11,224 B | `bb0bcf2748` |
| `skills/local-voice-gateway/references/voice-matrix-session-link.md` | 3,375 B | `285a91c1eb` |
| `skills/local-voice-gateway/references/voice-stack-backup.md` | 17,953 B | `72f3a6f6ad` |
| `skills/local-voice-gateway/references/voice-stack-portability.md` | 7,967 B | `dc06b73cca` |
| `skills/local-voice-gateway/references/vpn-mtu-tailnet.md` | 2,578 B | `7c9547a6f0` |
| `skills/local-voice-gateway/references/windows-app-packaging.md` | 14,894 B | `85028ae68c` |
| `skills/local-voice-gateway/scripts/gpu_perproc.py` | 2,692 B | `dcfedc49e2` |
| `skills/local-voice-gateway/scripts/loopback_probe.py` | 4,326 B | `3229138e2f` |
| `skills/local-voice-gateway/scripts/persona_probe.py` | 3,922 B | `8d58baf84e` |
| `skills/local-voice-gateway/scripts/reader_ab_bench.py` | 5,224 B | `e70839d367` |
| `skills/local-voice-gateway/scripts/reader_latency_probe.py` | 5,187 B | `2932d98e5f` |
| `skills/local-voice-gateway/scripts/reader_underrun_bench.py` | 4,166 B | `61a5a7d0de` |
| `skills/local-voice-gateway/scripts/vram_rtf_probe.py` | 9,827 B | `ada223c981` |
| `voice_pwa/README.md` | 7,965 B | `3a8466f15e` |
| `voice_pwa/server.py` | 26,801 B | `8ed65694d3` |
| `voice_pwa/static/icon-192.png` | 7,782 B | `1fb28cda75` |
| `voice_pwa/static/icon-512.png` | 20,461 B | `3990e28046` |
| `voice_pwa/static/index.html` | 55,426 B | `35e02ba404` |
| `voice_pwa/static/manifest.json` | 585 B | `db73ebb0f6` |
| `voice_pwa/static/music.js` | 16,206 B | `36150313dd` |
| `voice_pwa/static/sw.js` | 1,572 B | `79bc9029b5` |
