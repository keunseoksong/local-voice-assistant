# 음성비서 문제 이력 — 발화 중단(barge-in) · 파편 헛소리

2026-12-05 · 3540 `D:\Ai_Model\MichelVoice_Portable` · 작성: 작업 에이전트(검증 완료)

> 이 문서는 **클라이언트(3540 음성비서 = MichelVoice 엔진 + 오버레이)** 쪽 기록이다.
> TTS 서버(2080ti 8791/8792) 수정은 그 박스의 `TTS-문제이력.md` 참고.

---

## 0. 한 줄 요약

"발화 중 끼어들어도 안 끊긴다"의 절반은 **이쪽 책임**이었다.
① 엔진의 `/control` 문(8776)이 `--tts openai` 모드에서 **아예 열리지 않아** 오버레이의 중단 명령이 조용히 사라졌고,
② 문장 분할이 만든 **1~2글자 파편**을 TTS로 보내 8~10초 헛소리가 났다.

---

## 1. 구조 (누가 무엇을 하나)

| 프로세스/문 | 포트 | 역할 |
|---|---|---|
| MichelVoice 엔진 (HF s2s `local`) | 8775 | OpenAI 호환 API(스텁) · 파이프라인 본체 |
| 같은 프로세스의 `local_speak` | **8776** | `/speak`(로컬 TTS) · **`/control`(재생 즉시 중단)** |
| 오디오 자식 프로세스 | – | 실제 사운드 장치 콜백 · 재생 버퍼 소유 |
| 오버레이(`voice_overlay.py`) | – | 화면·텍스트 입력·낭독. 텍스트 답변은 **plain** TTS 요청 |
| 2080ti TTS 서버 | 8791 | sohee 음성 합성(원격) |

**중요**: 텍스트 입력은 오버레이 → (bc-250 브리지 8778) → 답변 텍스트 → 오버레이 `TextSpeaker` → **2080ti 8791(plain)**
음성 대화는 엔진이 직접 **2080ti 8791(stream)** 을 호출한다.
그래서 "텍스트로 끼어들기"는 엔진의 재생을 **외부에서 끊어줘야** 한다 → `/control`.

---

## 2. 증상 → 원인

| 증상 | 원인 | 처방 |
|---|---|---|
| 텍스트로 끼어들어도 이전 발화가 계속 재생 | `_engine_flush()`가 `http://127.0.0.1:8776/control`을 때리는데 **8776이 열려 있지 않음**. 예외는 `except: pass`로 삼켜져 흔적도 없음 | 엔진이 `/control` 문을 **상시** 열도록 수정 |
| 끊긴 뒤 이상한 말(8~10초) | `TextSpeaker`가 1~2글자 파편(`'이,'`, `''`)을 그대로 TTS로 보냄 | 의미 글자 2개 미만은 다음 조각과 병합 |

### 왜 8776이 안 열렸나

`local_speak.start_speak_server()`는 **로컬 TTS 핸들러가 준비될 때만** 호출된다.
현재 엔진은 `--tts openai`(TTS를 2080ti에 위임)라 로컬 핸들러가 없어 → 서버 미기동 → `/control` 연결 거부.

---

## 3. 수정 1 — `/control`(8776) 상시 개방

파일: `src\speech_to_speech\api\openai_realtime\audio_client.py`
(재생 프록시를 `local_speak`에 등록하는 `_AudioWorker.__init__` 안)

```python
try:      # 서버(부모 프로세스)에서 재생 버퍼를 비울 수 있게 등록
    import os as _os
    from speech_to_speech.TTS import local_speak as _ls
    _ls.register_playback(self.playback)
    # ▼ 추가: --tts openai 에서도 /control(재생 즉시 중단) 문을 연다
    try:
        _ls.start_speak_server(None)
    except Exception as _se:
        print(f"[audio] control server skip: {_se}", flush=True)
    print(f"[audio] playback registered pid={_os.getpid()}", flush=True)
```

기동 로그에 아래가 보이면 성공:

```
[audio] playback registered pid=<엔진PID>
local_speak: http://127.0.0.1:8776/speak 기동
```

> `/speak`는 핸들러가 없어 500이지만, 이 경로는 아무도 쓰지 않는다(낭독은 2080ti 8791 사용).

---

## 4. 수정 2 — 문장 파편 병합

파일: `overlay\app\voice_overlay.py` · 클래스 `TextSpeaker`

```python
def feed(self, text: str) -> None:
    t = _strip_tts_tags(text or "")
    if not t:
        return
    carry = getattr(self, "_carry", "")
    for s in re.split(r"(?<=[.!?…。！？])\s+", t):
        s = s.strip()
        if not s:
            continue
        merged = (carry + " " + s).strip() if carry else s
        # 의미 글자(한글/영숫자)가 2개 미만이면 다음 조각과 합친다
        if len(re.sub(r"[^0-9A-Za-z가-힣]", "", merged)) < 2:
            carry = merged
            continue
        carry = ""
        self._sents.put(merged)
    self._carry = carry

def finish(self) -> None:
    carry = getattr(self, "_carry", "")
    if carry and re.sub(r"[^0-9A-Za-z가-힣]", "", carry):
        self._sents.put(carry)        # 짧은 대답("응.")은 finish에서 살린다
    self._carry = ""
    self._done.set()
```

왜: `len=1` 조각이 **10.88초** 오디오로 나왔다(모델이 늘어놓음). 서버에도 같은 방어(`skip (no meaningful chars)`)가 있지만,
파편 자체를 안 보내는 쪽이 근본적이다.

---

## 5. `/control` 프로토콜

`POST http://127.0.0.1:8776/control` · JSON

| action | 하는 일 |
|---|---|
| `cancel` | **재생 버퍼 즉시 비움** + `/speak` 세대 무효화 + 파이프라인 `response.cancel` |
| `speak_cancel` | 진행/대기 중인 `/speak`만 무효화(대화 응답은 유지) |

응답 예:

```json
{"ok": true, "cleared": {"pid": 7696, "was_in_response": true,
                        "server_cancel": "ok", "playback": "cleared"}}
```

- `"playback": "cleared"` → 재생 버퍼가 **등록되어 있고 실제로 비워졌다** (정상)
- `"playback": "none"` → 재생 버퍼가 등록되지 않음(엔진이 오디오 세션을 아직 시작하지 않았거나 수정이 빠짐)

오버레이의 호출 지점: `_engine_flush()`(텍스트 전송 시), `_speak_cancel()`, `_yield_to_engine()`

---

## 6. 검증 절차

```bat
:: 1) 포트 확인 (8775 = 엔진 API, 8776 = control)
netstat -ano | findstr ":8775 :8776"

:: 2) /control 응답 확인
curl.exe -s -X POST -H "Content-Type: application/json" -d "{\"action\":\"cancel\"}" http://127.0.0.1:8776/control
:: 기대: {"ok": true, "cleared": {"pid": ..., "playback": "cleared"}}
```

앱에서: 긴 답변 재생 중 **텍스트로 끼어들기** → 즉시 무음 → 새 답변 시작.
동시에 2080ti `tts_live.log`에 `stream break (superseded before send)`가 찍혀야 한다(서버도 손을 뗀 것).

---

## 7. 역할 분담 (헷갈리기 쉬움)

| 끊는 대상 | 담당 | 수단 |
|---|---|---|
| 3540이 **이미 받아 재생 중인** 오디오 | 3540 엔진 | `/control {"action":"cancel"}` → 재생 버퍼 clear |
| 2080ti가 **아직 보내는 중인** 오디오 | 2080ti 서버 | 새 요청(epoch) → 옛 스트림 중단 + 페이싱으로 애초에 안 쌓임 |
| 음성 대화의 barge-in | 3540 엔진 | 자체 VAD(마이크로 사용자 발화 감지) |

세 가지가 함께 동작해야 "완전한 즉시 중단"이 된다.

---

## 8. 재발 시 확인 순서

1. `netstat` — 8776이 LISTENING인가 (없으면 엔진 수정이 빠졌거나 앱이 구버전)
2. `curl /control` — `"playback":"cleared"`인가 (`none`이면 재생 버퍼 등록 전)
3. 오버레이 로그 `logs\_overlay_engine.log` — `local_speak: … /speak 기동` 라인
4. 앱에서 끊겼는데도 서버가 계속 보내면 → 2080ti 쪽 `TTS-문제이력.md` 8절

---

## 9. 주의 — 재빌드 시 패치 유실 방지

`overlay\app`·`src`는 **런타임 로드**라 파일 수정만으로 반영된다(재빌드 불필요, 앱 재시작만).
그러나 **exe를 재빌드하면** 빌드 트리(`D:\Ai_Model\_cleanup_20261204\SpeechToSpeech`)의
`src\`·`overlay\app\` 사본이 포터블로 복사되므로, **그쪽에도 같은 수정이 들어 있어야** 유지된다.

- 이번 작업에서 실행본(`MichelVoice_Portable\src`, `overlay\app`)과
  빌드 트리 사본을 **동일하게 맞춰 두었다**(md5 동일 확인).
- 백업: `audio_client.py.bak_control8776_20261205_084616`, `voice_overlay.py.bak_frag_20261205_085348`
