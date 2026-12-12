# 완료 보고 — TTS 버스트(barge-in) 끊김·헛소리·GPU 사망 (2026-12-05)

대상: 2080ti `VoiceServer`(TTS 8791 / STT 8792) + 3540 음성비서(MichelVoice / HF s2s)

## 1. 최종 결과

| 항목 | 이전 | 지금 |
|---|---|---|
| 끼어들기 반응 | 3.3~6.8초 대기, 이전 발화 계속 | **0.31~0.82초**, 이전 발화 즉시 무음 |
| 끊긴 뒤 잔여 발화 | 최대 11초(2문장) 겹침 | **없음**(재생 큐 flush + 페이싱) |
| 1~2글자 파편 | 8~10초 헛소리 | **차단**(병합 + skip) |
| CUDA 사망 시 | 영구 500(좀비, VRAM 점유) | **프로세스 자기 재시작**(10분 3회 제한) |
| 8776 `/control` | 연결 거부(조용히 실패) | **상시 개방** `{"playback":"cleared"}` |

## 2. 원인이 5겹이었다

1. **07:52:49 GPU TDR 리셋** (`nvlddmkm id=14` + `id=153 ×4`) → CUDA 컨텍스트 파괴 → TTS·STT 동시 사망(복구 불가, 재시작만)
2. 중단 시 제너레이터를 **동기화 없이 닫아** 그래프/KV 버퍼 오염 → **이전 대화 재생** + 첫 청크 0.5s→6.77s
3. 클라이언트가 **TTS 연결을 닫지 않음** (서버 `[aborted]` 0건, 엔진 `cancelled` 0건)
4. TTS가 재생보다 1.4배 빨라 **엔진 큐에 ~11초 적체** (RTF 0.69로 36초 답변을 25초에 전송)
5. 텍스트 답변은 **plain 요청**인데 취소 규칙을 stream 에만 적용 / `_engine_flush()`가 **죽은 8776**을 때림

## 3. 수정 내역

### 2080ti `tts_http_server.py` (최종 exe 83,412,230 B · 08:56:28)
- 중단/완료 시 `torch.cuda.synchronize()`
- **모든 요청 최신 우선(epoch)** — stream/plain 구분 없음
- **생성 중 청크 경계 중단** + **전송 전 취소 확인**
- `CHUNK_SIZE 8→4` (0.64s→0.32s)
- **페이싱** `TTS_PACE_LEAD=0.5초` — 클라이언트 큐 적체 방지(핵심)
- 의미 글자가 없는 입력은 204 `skip (no meaningful chars)`
- 로그: `req kind=… epoch=…`, `stream break (superseded before send)`, `[aborted]`

### 2080ti `voice_server.py`
- `_fatal_restart()` — CUDA 치명 오류 시 자기 재시작(10분 3회 초과 시 중단)

### 3540 `src/…/api/openai_realtime/audio_client.py`
- 재생 프록시 등록 시 `local_speak.start_speak_server(None)` → **`--tts openai`에서도 8776 `/control` 상시 개방**

### 3540 `overlay/app/voice_overlay.py`
- `TextSpeaker.feed()` — 의미 글자 2개 미만 조각은 **다음 조각과 병합**(짧은 대답은 `finish()`에서 보존)

## 4. 검증 (실측 로그)

```
req kind=stream epoch=3 len=113 '가만히 서서 원하는 대…'
stream ERROR ConnectionAbortedError: [WinError 10053] …        ← 클라이언트가 끊음
stream 113 chars -> 2.24s audio (first 0.31s, chunks 7, RTF 0.91) [aborted]
req kind=stream epoch=2 len=95 → total 18.43s, RTF 0.98         ← 페이싱(재생 속도 일치)
POST 8776/control {"action":"cancel"} → {"ok":true,"cleared":{"playback":"cleared"}}
```

## 5. 남은 관찰 포인트

- **TDR 재발 감시**: `nvlddmkm id=14` + `id=153 … TDR occurred` 가 또 나오면 카드 쪽(GPU1, 개조·TDR 이력) 문제.
  그때는 트레이 → GPU 선택 → **GPU 0**으로 옮겨 판별. (`taskkill`로 인한 `153`은 정상 — XML 문구가 `Error occurred`)
- 서버는 이제 죽어도 스스로 살아나지만, **3회/10분**을 넘으면 멈춘다(로그 `자동 재시작 중단`).
- 빌드 절차: `D:\TTS_STT_Server\source\build_exe.bat` 하나로 끝. **빌드 전 VoiceServer.exe 종료 필수**.

## 6. 백업

- 2080ti: `source\tts_http_server.py.bak_*`, `voice_server.py.bak_*`, `source\build_exe.bat.bak_venvpath_*`
- 3540: `audio_client.py.bak_control8776_20261205_084616`, `voice_overlay.py.bak_frag_20261205_085348`
- 지식: 스킬 `local-voice-gateway/references/tts-bargein-abort.md`
