# 핸드오프 — 중복 실행 방지(단일 인스턴스) 이식: 3540 MichelVoice + Vector wire-pod

작성: 2026-12-05 (bc-250 세션 `20261204_191407_df86e2` 마감)
대상: **다음 세션에서 3540 두 앱을 재빌드**할 에이전트

---

## 0. 다음 세션이 할 일 (한 줄)

2080 `VoiceServer.exe`에서 **검증 끝난 단일 인스턴스 패턴**을 3540의 **① `MichelVoice.exe` ② `VectorPod.exe`(+chipper)** 에 이식하고 재빌드한다.
실행·테스트는 **운영자가 직접** 한다 — 에이전트는 빌드·배포·검증 스크립트까지만.

---

## 1. 2080에서 검증 완료된 정본 패턴 (그대로 복사해 쓸 것)

파일: `D:\TTS_STT_Server\source\voice_server.py` (2080ti)

```python
_SINGLETON_HANDLE = None


def _single_instance() -> bool:
    # --tts/--stt 단일 모드는 중복이 아니므로 통과
    if any(a.lower() in ("--tts", "--stt") for a in sys.argv[1:]):
        return True
    global _SINGLETON_HANDLE
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return True
    k32 = ctypes.windll.kernel32
    ERROR_ALREADY_EXISTS = 183
    for _ in range(60):            # 이전 인스턴스 종료 대기(최대 30초)
        h = None
        for name in (r"Global\MichelVoiceServer_8791", r"Local\MichelVoiceServer_8791"):
            try:
                h = k32.CreateMutexW(None, wintypes.BOOL(False), name)
            except Exception:
                h = None
            if h:
                break
        if not h:                  # 권한 등으로 판단 불가 → 통과
            return True
        if k32.GetLastError() == ERROR_ALREADY_EXISTS:
            k32.CloseHandle(h)
            time.sleep(0.5)
            continue
        _SINGLETON_HANDLE = h      # 핸들 유지(프로세스 종료까지)
        return True
    return False
```

호출 위치 — **torch import / 창·트레이 생성 전**, `main()` 맨 앞:

```python
def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    _install_streams()
    if not _single_instance():
        print("[srv] already running - exit", flush=True)
        return
```

### 반드시 지킬 3규칙 (이걸 어기면 2080에서 실제로 사고가 났다)

| 규칙 | 이유 |
|---|---|
| **재시작 자식에게 예외를 주지 말 것** | 트레이 "GPU 변경"은 새 프로세스를 띄우고 `os._exit(0)` 하는 구조. 자식에게 면제를 주면 **두 개가 동시에 뜬다**(실측). 대신 **30초 재시도**로 이전 프로세스 종료를 기다리면 자연히 1개만 남는다 |
| **`Local\` 폴백 금지** | `Global\` 뮤텍스가 이미 있어도 `Local\`로 다시 만들면 둘 다 통과한다(실측 버그). Global 생성이 `ALREADY_EXISTS`면 **즉시 거부** |
| **중복은 조용히 종료** | `MessageBoxW`로 알리면 세션마다 로그온할 때 대화상자가 뜬다. 로그 한 줄만 남기고 `return` |

### 검증 방법 (2080에서 통과한 순서)

1. 1회 실행 → 프로세스 1개, 포트 8791/8792 단일 소유
2. 실행 중 단축아이콘 재실행 → 프로세스 **여전히 1개** (두 번째 조용히 사망)
3. 트레이에서 **GPU 변경** → 재시작 후에도 **1개**, 트레이 유지
4. 음성(TTS) 정상

---

## 2. 3540 `MichelVoice.exe` (Python/PyInstaller)

| 항목 | 값 |
|---|---|
| 실행본 | `D:\Ai_Model\MichelVoice_Portable\MichelVoice.exe` — **90,263,416 B** (2026-12-05 04:42) |
| 실행 트리 | `MichelVoice_Portable\overlay\app\` (실행 코드) · `_internal`, `assets`, `core`, `library`, `models`, `logs` |
| 소스 백업 | `MichelVoice_Portable\source\` (= `README_SOURCE.txt, assets, core, music_client.py, overlay, requirements_build.txt, src`) |
| 빌드 트리 | `D:\Ai_Model\_cleanup_20261204\SpeechToSpeech\` — `.venv`, `build_light5.bat`, `_assemble_portable.py`, `michel_voice.py`, `overlay\app\*` |
| 빌드 결과 | `build_light5.bat` → DIST **136,361 files** → `_assemble_portable.py`가 Portable로 조립. exe 빌드 약 **4.5분** |

### 할 일

1. `michel_voice.py`(진입점) `main()` 맨 앞에 위 가드 삽입. 뮤텍스 이름은 **`Global\MichelVoice_3540`** 처럼 앱별로 구분.
   - `--windowed` 빌드라 `print`는 `logs\*.log`로만 간다(리다이렉트 `_install_streams` 참고).
2. 빌드 → `_assemble_portable.py`로 Portable 갱신 → **exe 크기·시각 기록**.
3. 운영자에게 "실행·테스트해 달라"고 넘김 (아래 체크리스트).

### 건드리면 안 되는 것

- **COM 크래시 대책**: `comtypes._post_coinit.unknwn.IUnknown.__del__` / `_compointer_base.__del__` 를 **no-op**으로 치환하고 `gc.collect()`를 제거한 패치가 `overlay\app` 3개 트리에 들어가 있다. 발화 중 타이핑 시 `0xc0000005` 크래시를 잡은 조치다 — 되돌리지 말 것.
- 오버레이 버튼은 **3×3 카드**(카드 전체 클릭 영역, 음악 카드는 재생/정지 토글) 상태가 최신.

### 3540 접속 방법

`~/.hermes/scripts/win3540.py` 의 `run(code, timeout=...)` — Blender 애드온 소켓 `<LAPTOP3540>:9877` 경유. **경로는 포워드 슬래시**(`D:/Ai_Model/...`)로 넘길 것(역슬래시 이중 이스케이프로 `FileNotFoundError` 났던 이력). Blender가 꺼져 있으면 소켓도 닫힌다 — 운영자에게 재실행을 요청.

---

## 3. Vector wire-pod (Go 트레이 `VectorPod.exe`)

| 항목 | 값 |
|---|---|
| 트레이 exe | `D:\Ai_Model\Vector_Wire_pod_Portable\VectorPod.exe` — **8,626,688 B** |
| 트레이 소스 | `Vector_Wire_pod_Portable\source\tray\` — `main.go`(15,030 B), `go.mod`, `app.manifest`, `pod32x32.ico`, `rsrc.syso` |
| 빌드 | `build_tray.bat` → `cd source\tray && go mod tidy && go build -ldflags="-H windowsgui -s -w" -o ..\..\VectorPod.exe .` (GOPROXY=aliyun/goproxy.cn, Go 설치됨 `C:\Program Files\Go\bin`) |
| chipper | `wire-pod\chipper\chipper.exe` — **52,041,993 B** |
| 설정 | `settings.json` (tts 8791 / stt 8792 / llm bc-250 5001) |

### 확인된 코드 구조 (`main.go`)

- `chipperDir()` = `<base>\wire-pod\chipper`
- `main.go:287` — `cmd := exec.Command(filepath.Join(dir, "chipper.exe"))` → `cmd.Start()` (자식으로 실행, `chipper.log`로 출력 리다이렉트)
- `main.go:312-317` — 종료·재시작 시 `chipper.Process.Kill()`
- `main.go:387` — 웹UI 안내문: **"VPN 예외(프로그램 단위) 2개: `VectorPod.exe`, `wire-pod\chipper\chipper.exe`"** ← 이걸 1개로 줄이는 게 이번 목표

### 할 일 (3개)

1. **트레이 단일 인스턴스** — Go에서 새 의존성 없이 `syscall`만으로:
   ```go
   var (
       k32              = syscall.NewLazyDLL("kernel32.dll")
       procCreateMutexW = k32.NewProc("CreateMutexW")
   )

   // 이미 실행 중이면 true
   func alreadyRunning(name string) bool {
       p, _ := syscall.UTF16PtrFromString(name)
       h, _, err := procCreateMutexW.Call(0, 0, uintptr(unsafe.Pointer(p)))
       if h == 0 {
           return false
       }
       if e, ok := err.(syscall.Errno); ok && e == 183 { // ERROR_ALREADY_EXISTS
           return true
       }
       return false // 핸들은 프로세스 종료까지 유지되므로 별도 보관 불필요
   }
   ```
   `main()` 첫머리에서 `if alreadyRunning("Global\\VectorPod_3540") { return }`.
2. **이름 통일** — `chipper.exe` → **`VectorPod.exe`로 rename**(복사 금지, 중복 파일 금지)하고 `exec.Command` 경로를 그에 맞춘다.
   - 목적: VPN 프로그램 예외를 **이름 하나(`VectorPod.exe`)** 로 커버.
   - 사전 확인: `wire-pod` 내부(`certs`, `vosk`, `apiConfig.json`)가 `chipper.exe` **문자열에 의존하는지** grep. 상대경로·데이터 파일이면 무관.
   - `logs\chipper.log` 파일명은 그대로 둬도 됨(경로만 다름).
3. **웹UI 문구 수정** (`main.go:387`) — "VPN 예외 2개" → **1개(`VectorPod.exe`)** 로.

### 빌드 후

- `build_tray.bat` 실행(콘솔 `pause` 있음 → 운영자가 직접 또는 원격에서 `cmd /c`로). 결과 exe 크기·시각 기록.
- 트레이 종료 시 chipper가 **같이 죽는지** 확인 (`Process.Kill()` 이미 있음 → rename 후에도 유지되는지 확인).

---

## 4. 2080 쪽 남은 정리 (선택, 이번 세션 미완료)

`D:\TTS_STT_Server` 를 **실행에 필요한 것만** 남기는 작업. 분석은 끝났고 실행만 남음.

- **유지(런타임)**: `VoiceServer.exe`, `_internal\`, `models\`(3,929 MB), `logs\`, `voice_server.json`, `tray_icon.ico`
  - `tray_icon.ico`는 코드가 `os.path.join(HOME, "tray_icon.ico")`로 직접 읽는다(`voice_server.py:177, 287`) → **필수**
- **이동/휴지통**:
  - `bin\ffmpeg.exe`(126 MB) — `voice_server.py`는 ffmpeg를 **참조하지 않음**(faster-whisper가 `_internal\av` 사용). ffmpeg 언급은 옛 스크립트 `tts_http_server.py`뿐
  - `source\` → `H:\AI_Models\TTS_STT_Server_backup\BUILD TOOL\source\`
  - `build\` → 휴지통(재빌드 시 재생성)
  - `VoiceServer.lnk` → BUILD TOOL
- **알려진 함정**: `build\`를 지운 상태에서 `build_now.bat`을 돌리면
  `FileNotFoundError: ... build\work\VoiceServer\warn-*.txt` 로 실패한다.
  → 배치 첫머리에 `if not exist "D:\TTS_STT_Server\build\work" mkdir "D:\TTS_STT_Server\build\work"` 추가할 것.
- **빌드 도구 최종 위치**: `H:\AI_Models\TTS_STT_Server_backup\BUILD TOOL\python\Scripts\python.exe`
  (`pyvenv.cfg`의 `home`을 `...\BUILD TOOL\base_python`으로 **수정 완료** — 검증: Python 3.12.14 · torch 2.11.0+cu128 · cuda True · PyInstaller 6.22.3)

---

## 5. 운영 규칙 (위반하면 작업이 반려된다)

- **exe는 1개** — 가드용 래퍼 exe 금지, 본체에 뮤텍스.
- **`.ps1` 파일 금지**, 배치도 최소화. 실행 경로는 하나만.
- **삭제 금지** → 휴지통(복원 가능)으로만.
- **파일 수정·상태 변경 전에 먼저 알린다**(서비스 재시작·프로세스 기동 포함). 실행·테스트는 운영자가 직접 하는 걸 선호.
- **3540은 Blender 소켓 하나만** 열린 통로. 새 포트·공유·릴레이 추가 금지.
- 무료/저가 우선, 불필요한 신규 설치 금지.
- 진행 보고는 **수치·경로·시각**으로. 실패는 실패로.

---

## 6. 다음 세션 시작 프롬프트 (복붙용)

> `~/AI/Ai_Programs/michel_voice_3540/HANDOFF_20261205_dedupe.md` 읽고,
> 3540 `MichelVoice.exe`와 `VectorPod.exe`(+chipper 이름 통일)에 단일 인스턴스 가드를 이식해서 재빌드해줘.
> 2080 패턴 그대로(재시작 자식 예외 금지 · Global/Local 폴백 금지 · 조용히 종료). 실행·테스트는 내가 한다.

---

## 7. Suggested skills (다음 에이전트가 먼저 로드)

- `skill_view(name='local-voice-gateway')` — 음성 스택·PWA·음악·패키징 (`references/windows-app-packaging.md` 포함)
- `skill_view(name='anki-vector-wirepod')` — wire-pod/chipper 구조·인증·언어 패치 이력
- `skill_view(name='windows-gpu-remote-ops')` — 2080/3540 원격 조작 패턴
- `skill_view(name='hermes-linux-ops')` — bc-250 쪽 상주 서비스 확인이 필요할 때
