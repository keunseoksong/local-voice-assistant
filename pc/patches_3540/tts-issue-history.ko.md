# TTS 서버 문제 이력 — 끊김(barge-in) · 헛소리 · GPU 사망

2026-12-05 · 2080ti `D:\TTS_STT_Server` · 작성: 작업 에이전트(검증 완료)

> 이 문서는 **서버(8791/8792) 쪽**에서 무엇이 왜 고쳐졌는지 기록한다.
> 클라이언트(3540 음성비서) 쪽 수정은 그 폴더의 `음성비서-문제이력.md` 참고.

---

## 0. 한 줄 요약

발화 중 끼어들기(barge-in)가 안 되던 문제는 **①클라이언트가 연결을 안 닫고 ②서버가 재생보다 빠르게 보내 큐에 11초가 쌓이며 ③취소 규칙이 스트림에만 걸려 있었기 때문**이다.
그 과정에서 **GPU TDR 리셋**으로 CUDA 컨텍스트가 죽어 TTS·STT가 동시에 영구 500이 되는 사고도 함께 잡았다.

---

## 1. 증상 → 원인

| 증상 | 진짜 원인 | 처방 |
|---|---|---|
| TTS가 갑자기 전부 500 `cudaErrorUnknown`, STT도 같이 죽음 | **GPU TDR 리셋** (`nvlddmkm id=14` + `id=153 "TDR occurred on GPUID"`). 리셋은 장치의 모든 CUDA 컨텍스트를 파괴 → **프로세스 안에서 복구 불가** | 중단 시 `torch.cuda.synchronize()`, 치명 오류 시 프로세스 자기 재시작 |
| 발화 중 끼어들어도 이전 발화가 계속 남 | ① 클라이언트가 TTS 연결을 닫지 않는다(서버 `[aborted]` 0건) ② TTS가 재생보다 1.4배 빨라 **클라이언트 큐에 최대 11초(2문장) 적체** ③ 텍스트 답변은 `plain` 요청인데 취소를 `stream`에만 걸었다 | **모든 요청 최신 우선(epoch)** + 생성 중 중단 + **페이싱** |
| 끊긴 뒤 1~2글자 조각이 8~10초 헛소리 | 문장 분할 파편을 그대로 합성 (`len=1`→10.88초, `len=2 '이,'`→2.32초) | 의미 글자 없으면 **204 skip** (클라이언트에서도 병합) |
| 중단 직후 **이전 대화가 다시 재생** | 그래프 제너레이터를 sync 없이 닫아 정적 KV/그래프 버퍼가 오염 | `gen.close()` 뒤 `torch.cuda.synchronize()` |

### 사고 타임라인(실측)

```
07:07  서버 기동 ({"gpu": 1}) → 45분간 정상 (50회 성공, RTF 0.70)
07:52:49  nvlddmkm id=14 (그래픽 예외)
07:52:49~50  id=153 ×4  UCodeReset → Resetting → Reset → Restarting TDR (GPUID:600)
07:52 이후  모든 요청 AcceleratorError: CUDA error: unknown error (12회)
             · GPU1에 4,135 MiB 고아(compute-apps 목록엔 없음)
             · STT도 실제 음성에서 "CUDA failed with error unknown error"
```

---

## 2. 서버 코드에서 바뀐 것

### 2-1. 중단 시 동기화 (`tts_http_server.py` · `stream_synth`)

```python
finally:
    try:
        gen.close()
    except Exception:
        pass
    _cuda_sync()          # ← 추가: torch.cuda.synchronize()
```

이유: 소비자가 끊기면 `yield` 지점에서 제너레이터가 닫히는데, 그 순간 직전 CUDA 그래프 replay가 아직 스트리밍 중이다.
동기화 없이 락을 놓으면 다음 요청이 **같은 정적 KV 버퍼**를 물려받아 이전 문장이 섞여 나오고, 결국 GPU가 멈춘다.

### 2-2. 최신 우선(epoch) — **모든 요청**이 대상

```python
# 요청 진입부 (do_POST)
_epoch_id, _cancel = _new_stream_request()   # stream/plain 구분 없이 epoch 증가
```

- 스트리밍이든 비스트림이든 **가장 최근 요청이 이긴다.**
- 오버레이(텍스트 입력) 답변은 `plain`으로 오기 때문에, `stream`에서만 epoch를 올리면 **엔진 발화를 못 끊는다**(실측 혼동 1회).

### 2-3. 생성 중에도 끊고, 보내기 전에 확인

```python
for item in gen:
    if cancel.is_set() or epoch != _current_epoch():
        print("[tts] stream break (superseded before send)"); break
    chunk, sr = _chunk_bytes(item, sr)
    if chunk:
        yield chunk
        ...
    if cancel.is_set() or epoch != _current_epoch():
        print("[tts] stream break (superseded mid-generation)"); break
```

### 2-4. 페이싱 — **이번 문제의 핵심**

```python
CHUNK_SIZE = int(os.environ.get("TTS_CHUNK_SIZE", "4"))      # 0.32초 단위
PACE_LEAD  = float(os.environ.get("TTS_PACE_LEAD", "0.5"))   # 재생보다 앞서는 한도

_sent_s += len(chunk) / 2.0 / float(sr or 24000)
_lead = _sent_s - (time.time() - _t_send)
if _lead > PACE_LEAD:
    time.sleep(min(0.25, _lead - PACE_LEAD + 0.05))
```

생성이 재생보다 빠르면(RTF 0.7) 클라이언트 큐에 수십 초가 쌓여, 서버가 끊어도 **이미 받은 오디오가 계속 재생**된다.
lead 0.5초로 묶으면 클라이언트 큐가 1초를 못 넘어 끊김이 즉시 들린다. 생성 속도는 그대로이고 **전송만 늦춘다**.

### 2-5. 문장부호만 있는 입력 차단

```python
if not re.sub(r"[^0-9A-Za-z가-힣]", "", str(text)):
    print("[tts] skip (no meaningful chars) %r" % str(text)[:12], flush=True)
    return self._send(204, b"", "audio/pcm")
```

### 2-6. CUDA 치명 오류 → 자기 재시작 (`voice_server.py`)

```python
_FATAL_TIMES = []

def _fatal_restart():
    """죽은 컨텍스트는 복구 불가. 재시작만이 답(10분 3회 제한으로 부팅 루프 방지)."""
    now = time.time()
    _FATAL_TIMES[:] = [t for t in _FATAL_TIMES if now - t < 600]
    _FATAL_TIMES.append(now)
    if len(_FATAL_TIMES) > 3:
        print("[srv] CUDA 치명 오류 3회 초과 — 자동 재시작 중단(수동 점검 필요)", flush=True)
        os._exit(9)
    print("[srv] CUDA 치명 오류 — 프로세스 재시작", flush=True)
    _restart(_gpu_arg())
```

`_run_tts()`에서 훅 등록: `m.set_fatal_hook(_fatal_restart)`

---

## 3. 로그 읽는 법 (`logs\tts_live.log`)

| 줄 | 의미 |
|---|---|
| `req kind=stream epoch=7 len=113 '가만히 서서 …'` | 스트리밍 요청 도착(엔진 음성 답변). epoch가 올라가면 새 발화 |
| `req kind=plain epoch=8 len=26 '…'` | 비스트림 요청(오버레이 텍스트 답변·낭독) |
| `stream break (superseded before send)` | 새 요청이 와서 **보내기 전에** 중단(가장 빠른 경로) |
| `stream break (superseded mid-generation)` | 생성 도중 청크 경계에서 중단 |
| `stream 113 chars -> 2.24s audio (… chunks 7, RTF 0.91) [aborted]` | 클라이언트가 연결을 끊음(정상 동작) |
| `skip (no meaningful chars)` | 문장부호·공백뿐이라 합성하지 않음 |
| `FATAL … CUDA` → `[srv] CUDA 치명 오류 — 프로세스 재시작` | 컨텍스트 사망 → 자동 재시작 |

정상 기준: 끼어들기 시 `break` 또는 `[aborted]`가 **1초 안에** 찍히고, 새 요청 첫 청크가 **0.3~0.9초**에 나온다.

---

## 4. 환경변수

| 변수 | 기본 | 설명 |
|---|---|---|
| `TTS_PORT` | 8791 | TTS 포트 |
| `STT_PORT` | 8792 | STT 포트 |
| `TTS_SPEAKER` / `TTS_LANG` | sohee / korean | 기본 음성·언어 |
| `TTS_CHUNK_SIZE` | **4** | 스트리밍 오디오 단위(프레임). 8이면 0.64초 → 반응이 느려짐 |
| `TTS_PACE_LEAD` | **0.5** | 재생보다 앞서 보내는 한도(초). 0이면 최대한 빨리(큐 적체 위험) |
| `STT_DEVICE` / `STT_COMPUTE` | cuda / int8_float16 | STT 백엔드 |

`voice_server.json`의 `{"gpu": N}` 로 사용 GPU를 기억한다(트레이 → GPU 선택).

---

## 5. 자체 검증 (끼어들기 재현)

서버만 켜 둔 상태에서, 긴 스트림 A를 띄우고 2.5초 뒤 B를 보낸다.

```bat
:: a.json = {"input":"<긴 문장>","voice":"sohee","language":"english","stream":true}
start "" curl.exe -s -m 120 -o NUL -X POST --data-binary @a.json http://127.0.0.1:8791/v1/audio/speech_stream
timeout /t 2 >nul
curl.exe -s -m 120 -o NUL -X POST --data-binary @b.json http://127.0.0.1:8791/v1/audio/speech_stream
```

기대 로그:

```
req kind=stream epoch=1 len=208 '…'
req kind=stream epoch=2 len=27  '…'      ← 2.5초 뒤
stream break (superseded before send)
stream 208 chars -> 3.84s audio (chunks 6)   ← 원래 ~20초짜리가 짧게 잘림
stream 27 chars -> 2.80s audio (first 0.82s) ← 새 요청 첫 청크 1초 이내
```

---

## 6. 빌드·배포

```bat
:: 1) 반드시 먼저 종료 (실행 중이면 exe 덮어쓰기 실패)
taskkill /F /IM VoiceServer.exe
:: 2) 빌드 (HDD 2.5~3분, onedir)
D:\TTS_STT_Server\source\build_exe.bat
:: 3) 확인
type D:\TTS_STT_Server\logs\build.log | findstr "[build] rc="
```

- 빌드 venv: `H:\AI_Models\TTS_STT_Server_backup\BUILD TOOL\python` (배치에 절대경로로 고정)
- `build\work`를 지운 채 빌드하면 `warn-*.txt FileNotFoundError` → 배치는 `mkdir build\work`를 먼저 한다
- 세션과 분리하려면: `schtasks /create /tn VoiceServerBuild /tr "cmd /c <bat>" /sc once /st 23:59 /it /rl HIGHEST` → `/run` → 로그 폴링 → `/delete`
- **`taskkill /F`로 실행 중인 서버를 끄면 `nvlddmkm 153` 이벤트가 찍힌다** — 종료 부작용이다.
  진짜 TDR은 XML 문구가 `TDR occurred on GPUID`이고 `id=14`가 함께 찍힌다.

---

## 7. 롤백

같은 폴더에 백업이 남아 있다(시각별).

| 파일 | 백업 |
|---|---|
| `source\tts_http_server.py` | `.bak_abortfix_*`, `.bak_epoch_*`, `.bak_epochmid_*`, `.bak_allbump_*`, `.bak_overlap_*`, `.bak_pace_*`, `.bak_nofrag_*` |
| `source\voice_server.py` | `.bak_abortfix_*` |
| `source\build_exe.bat` | `.bak_venvpath_*` |

되돌릴 때: 원하는 `.bak_*`을 원본 이름으로 복사 → 재빌드.

---

## 8. 재발 시 확인 순서

1. `logs\tts_live.log` — `break`/`[aborted]`가 찍히는가 (서버는 손뗐는가)
2. `nvlddmkm` 이벤트 — `id=14` + `TDR occurred` 조합인가 (=카드 문제)
   ```powershell
   Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='nvlddmkm'; StartTime=(Get-Date).AddHours(-6)} |
     ForEach-Object { $_.TimeCreated.ToString('HH:mm:ss') + ' id=' + $_.Id }
   ```
3. TDR이 또 나면 **트레이 → GPU 선택 → GPU 0**으로 옮겨 판별
   (GPU1 = 06:00.0, 개조 22GB·TDR 이력 / GPU0 = 01:00.0, 이력 없음)
4. CUDA 사망 후 500이 계속되면 **재시작만이 답** — 이제 자동이지만 3회/10분 초과 시 멈춘다


---

## 2026-12-12 — TDR 재발 · 행(hang) 좀비 · 와치독 v6

### 증상 3종
| 증상 | 정체 |
|---|---|
| TTS·게임이 **동시에** 죽고 `dwm` 재시작 | **TDR** — GPU1 1860MHz(순정)에서 `nvlddmkm 14/153`(GPUID:600) |
| 프로세스는 살아있는데 `/health` 무응답·VRAM 4,053MiB | **행(hang)** — CUDA `illegal instruction` 후 커널 대기 |
| 자동 재시작 코드는 `already running - exit`만 반복 | 부모가 뮤텍스를 쥔 채 남아 자식 재시도 30초 < 부모 정리 4분 |

### 실측 타임라인
```
11:56 최초 보고 → 13:30:06 FATAL(epoch=277) → 13:59:27 → 14:14:35
15:03:05 TDR: nvlddmkm 14 + 153×4, dwm 재시작, 게임 프로세스 소멸
         GPU1 1860MHz 151W(91%) → P0 1350MHz 59W(0%) 10초 정지
16:10:51 행: health 무응답, VRAM 4,053MiB
16:31:26 nvidia-smi --gpu-reset -i 1 성공 → VRAM 0MiB, 좀비는 16:32:2x 소멸
16:45:52 행 재발 → 16:48:49 리셋 → 16:49:2x 좀비 소멸 → 16:49:30 와치독 기동
```

### 처방
1. **빌드 패치**: `_cuda_sync(timeout)`, `FATAL-TRACE`(트레이스백 보존), `os._exit(9)`, **로그 절단→회전**(`tts_live.<stamp>.log`).
2. **와치독 v6**: 5초 간격, `health 2회 실패` → `taskkill /F` → (실패 시) `nvidia-smi --gpu-reset -i 1` → 소멸 확인 후 기동. 로그 없음.
3. **클럭**: GPU1 1560~1650MHz(언더볼트) 유지 — 순정은 TDR로 게임까지 죽인다.
4. **확인 포인트**: 정상 시 `/health` 200 · GPU1 VRAM ≈1.6GB(로딩 후 4GB대) · 프로세스 1개만 · 8791/8792 동일 PID 점유.

### 배제된 가설(재조사 금지)
언더볼트(순정에서 재발) · PSU(250W/850W) · 발열(49°C) · PCIe(WHEA 0) · HAGS(Off) ·
서버·클라이언트 코드(모델 단독 실행에서도 재현) · 요청 겹침(겹침 0건) · STT 간섭(전사 0건).
