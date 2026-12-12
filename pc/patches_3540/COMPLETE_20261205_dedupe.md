# 완료 보고 — 중복 실행 방지 이식 + music_client 통합 (3540)

작성 2026-12-05 07:5x (bc-250) · 대상 3540 (Windows 11, 회사 노트북)

## 1. 결과 요약

| 항목 | 이전 | 이후 |
|---|---|---|
| MichelVoice.exe | 90,263,416 B (12-05 04:42) | **95,773,698 B (12-05 07:43:06)** |
| VectorPod.exe(트레이) | 8,626,688 B (12-05 04:00) | **8,627,712 B (12-05 07:22:17)** |
| chipper.exe | 52,041,993 B | **wire-pod\chipper\VectorPod.exe** 52,041,993 B (이름만 변경) |
| VPN 예외 | 2개 (VectorPod.exe + chipper.exe) | **1개 (VectorPod.exe)** |

## 2. 무엇을 바꿨나

### MichelVoice (`D:\Ai_Model\_cleanup_20261204\SpeechToSpeech\michel_voice.py`)
- `_single_instance()` 추가 — `Global\MichelVoice_3540` 뮤텍스, **Local 폴백 없음**, 30초 재시도,
  중복이면 `already running - exit` 한 줄만 남기고 `return 0`(MessageBox 없음).
- **가드는 기본(오버레이) 모드에서만** 호출한다. 이 exe 는 자기 자신을 `--reader`·`--music-client`·
  `--engine-launcher`·`local|realtime|serve`·`--multiprocessing-fork` 로 재실행하므로, 진입점 맨 앞에
  걸면 자식이 전부 막혀 앱이 반쪽만 뜬다.
- **music_client 통합**: `--music-client` 모드가 `import music_client` 로 돈다(외부 .py 불필요).
  `MICHEL_ROOT` 로 logs/·pid 위치를 exe 폴더에 고정. 포터블 루트의 `music_client.py` 는 휴지통으로 보냄
  (사본은 `Portable\source\music_client.py`).
- `_start_music_client()` 는 같은 exe 를 `--music-client` 로 재실행만 한다(외부 .py 탐색 제거).

### music_client.py
- `ROOT = os.environ.get("MICHEL_ROOT") or os.path.dirname(os.path.abspath(__file__))`
  — 모듈로 import 되면 `__file__` 이 `_internal` 을 가리켜 logs/ 위치가 틀어지는 문제 방지.

### VectorPod (`source\tray\main.go`)
- `alreadyRunning("Global\VectorPod_3540")` — `main()` 첫 줄, systray 생성 전. Go 표준 syscall 만 사용.
- `chipper.exe` → `VectorPod.exe` 호출 경로 변경(실행 파일 이름 통일).
- 웹UI 안내문 "VPN 예외 2개" → **1개**. `appVersion = vector-pod-2026.12.05b`.
- README.txt 4·5절도 1개 기준으로 수정.

### 빌드/배포
- `build_light5.bat` 에 `--hidden-import music_client` 추가.
- `_assemble_portable.py` 에서 루트 `music_client.py` 복사 제거.
- `Portable\source\` 최신화: michel_voice.py 7,135 B · music_client.py 11,763 B · core 8 · src 178 ·
  overlay/app 76 · assets 3 · requirements_build.txt **131개** · README_SOURCE.txt 2,993 B.

## 3. 검증(에이전트 수행 — 실행·테스트는 운영자)

| 검증 | 결과 |
|---|---|
| 파이썬 가드 크로스프로세스(A 45초 유지, B 재시도) | **A=True(wait 0.0s) / B=False(wait 30.0s)** |
| Go 가드 크로스프로세스(미니 probe.exe 로 사전 검증) | **A=false / B=true** (183 감지) |
| 빌드 분석에 music_client 포함 | `Analysis-00.toc` 에 `music_client` 등록 확인 |
| 실행 소스 일치(포터블 vs 빌드 트리) | voice_overlay.py·run_voice.py·s2s_pipeline.py **md5 동일** |
| 휴지통 정리 | 포터블 루트 music_client.py, 임시 `_tmp_mutex` 제거(복원 가능) |

## 4. 운영자 확인할 것 (권장 순서)

1. **단일 실행** — MichelVoice 단축아이콘 1회 → 오버레이 1개, 프로세스 1개.
2. **중복** — 실행 중 단축아이콘 재실행 → 창이 하나만, 프로세스 여전히 1개
   (두 번째는 **30초 뒤 조용히 종료** — 화면에 아무것도 안 뜨는 게 정상).
3. **음악** — "음악 틀어줘" → 재생되는지(모듈 통합 확인). 안 되면 `logs\music_client.log` 확인.
4. **엔진** — 말을 걸어 TTS/STT 정상인지(자식 모드가 막히지 않았는지 확인).
5. **VectorPod** — 실행 중 재실행 → 트레이 아이콘 1개. 종료 시 `VectorPod.exe`(chipper) 함께 종료.
6. **VPN 예외** — `VectorPod.exe` 하나만 등록된 상태로 로봇 대화 확인.

## 5. 남은 정리(선택)

- 2080ti `D:\TTS_STT_Server` 런타임 전용 정리(핸드오프 4절)는 이번에 손대지 않았다.
- `voice_overlay.py` 안의 옛 `msvcrt` 락 가드는 그대로 두었다(진입점 뮤텍스가 1차, 그쪽은 소스 직접 실행용 2차).
