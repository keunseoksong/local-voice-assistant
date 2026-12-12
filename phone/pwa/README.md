# 음성 PWA (폰 클라이언트)

폰 브라우저에서 **말로 비서와 대화**하는 앱. 음성인식·합성은 **폰 안에서** 돌고,
두뇌(페르소나·기억·예약·검색)는 bc-250의 기존 브리지를 그대로 쓴다.

## 접속

```
https://<FUNNEL_HOST>/voice/
```

- 폰이 **테일스케일에 연결돼 있어야** 열린다.
- 크롬 ⋮ → **홈 화면에 추가** → 아이콘으로 실행 (주소창 없는 앱처럼 뜬다).
- 한국어 TTS가 없는 폰이면 낭독만 빠지고 글자 대화는 그대로 된다.

## 외부 접속 (테일스케일 없이 · VPN 병행 가능)

안드로이드는 VPN 슬롯이 하나라 **판다VPN과 테일스케일이 동시에 못 뜬다**. 그래서 퍼널로
같은 주소를 인터넷에 공개했다(폰은 앱 없이 브라우저만).

```
https://<FUNNEL_HOST>/voice/#k=<토큰>
```

> ⚠️ **모델은 집에서(WiFi + 테일스케일) 한 번만 받아둘 것.**
> 공개 경로는 실측 **17 KB/s**라 394MB면 6시간 걸리고, 진행률이 0%에서 멈춘 것처럼 보인다.
> 같은 주소(오리진)라서 한 번 받으면 **캐시가 공유**돼 밖에서는 즉시 동작한다.
> 캐시가 날아갔으면 VPN 켜고 `…/voice/?src=hf`(HuggingFace에서 직접).

- **토큰**은 `token.txt`(600)에 있다. 주소의 `#k=`로 한 번 열면 폰 localStorage에 저장되고,
  이후에는 주소만 열어도 된다(해시는 서버 로그에 안 남는다).
- 토큰이 없으면 페이지는 열리지만 **API 호출은 401**. 호출 제한은 IP당 10분/120회.
- **토큰 교체**: `rm token.txt && systemctl --user restart voice-pwa` → 새 토큰이 생기므로
  새 링크(`#k=새토큰`)로 다시 열면 된다(옛 토큰 즉시 무효).
- **퍼널 끄기**: `sudo tailscale funnel --bg --set-path /voice off`
- **퍼널 켜기**: `sudo tailscale funnel --bg --set-path /voice http://127.0.0.1:8790`
  (테일넷 ACL에서 Funnel 허용이 필요 — 한 번만 https://login.tailscale.com/f/funnel 에서 승인)
- 실측: 공개 인그레스 경유 왕복 **1.6초**(중국망), 퍼널 인그레스 IP 208.111.34.11 / 35.209.
- 죽은 루트 경로는 정리됨(퍼널에는 `/voice`만 공개, 루트는 404).
- 기억 주입은 **유지**(운영 방침) — 토큰이 새면 최근 매트릭스 대화 맥락이 노출될 수 있다는 것을 전제로 한다.

## 폰을 초기화했다면

서버 쪽은 아무것도 할 일이 없다. 폰에서 **위 주소를 열고 홈 화면에 추가**하면 끝.
첫 사용 때 음성인식 모델(394MB)을 한 번 받는다(진행률 표시, 약 2분).

## 사용법

- **한 번 탭 = 녹음 시작 → 다시 탭 = 전송** (진동 1회=시작, 2회=전송)
- 녹음 중 화면이 꺼지지 않고, 30초가 지나면 자동 정지
- 비서가 말하는 중에 탭하면 그 낭독은 즉시 끊긴다
- 아래 입력창에 글자로 대화해도 된다

## 모델

| 주소 | 모델 | 속도 | 비고 |
|---|---|---|---|
| (기본) | `taehu/whisper-small-komixv2-onnx` (한국어 파인튜닝) | 7.6초 | 정확도 우선, 선택 |
| `?model=base` | `onnx-community/whisper-base` | 2.4초 | 빠르지만 오인식 많음 |

- 발화 길이와 무관하게 **호출당 고정 시간**이다(whisper는 항상 30초 창으로 패딩).
- 고유명사 오인식은 모델이 아니라 **보정 사전**(`index.html`의 `FIX`)이 잡는다.
  `미체라/니체라 → 비서`. 자주 쓰는 단어는 여기에 한 줄씩 추가.

## 파일 구성

```
~/.hermes/scripts/voice_pwa/
  server.py                    aiohttp 127.0.0.1:8790 — 정적 파일 + /api/chat 프록시 + /api/log
  static/index.html            화면·녹음·음성인식·TTS 전부 (단일 파일)
  static/manifest.json, sw.js, icon-*.png
  static/models/taehu/...      한국어 파인튜닝 모델 (394MB)
  static/models/onnx-community/whisper-base   빠른 모드 (78MB)
  static/vendor/               transformers.js + ONNX Runtime wasm (22MB)
  voice_log.jsonl              폰에서 올라온 진단 기록(record→decoded→asr_raw→asr_done)

~/.config/systemd/user/voice-pwa.service     자동 시작·자동 재시작
~/.hermes/logs/voice_pwa.log                 서버 로그
```

- 테일스케일 경로: `tailscale serve --bg --set-path /voice http://127.0.0.1:8790`
  (HTTPS 인증서는 테일스케일이 자동, 폰 마이크가 열리려면 HTTPS 필수)
- 브리지(8778)·koboldcpp(5001)·Hermes(8642)는 **원래 있던 것들**이라 이 앱이 손대지 않는다.

## 운영

```bash
systemctl --user restart voice-pwa     # 재시작
systemctl --user status voice-pwa      # 상태
tail -f ~/.hermes/logs/voice_pwa.log   # 서버 로그 (chat: ttft=…)
tail -f ~/.hermes/scripts/voice_pwa/voice_log.jsonl   # 폰 쪽 기록
```

## 통째로 지우기

```bash
systemctl --user disable --now voice-pwa
rm -rf ~/.hermes/scripts/voice_pwa
rm -f ~/.config/systemd/user/voice-pwa.service && systemctl --user daemon-reload
tailscale serve --bg --set-path /voice off
```

## 목소리·노래 (실측)

- 폰은 **안드로이드 내장 한국어 TTS**를 쓴다(`한국어 대한민국`). 소희(Qwen3-TTS)는 3540 eGPU에만 있고,
  bc-250에 부하를 더하지 않기로 했으므로 **밖/집 모두 폰 목소리**가 기본이다(운영 방침). 장점: 완전 오프라인.
- **노래는 TTS로 불가능**(실측): 같은 문장을 instruct 4종으로 생성해 F0를 재보니 음역 폭 **3.3~5.6반음**
  (사람 노래는 8~12반음+) — 말투 변화 수준이고, “동요처럼” instruct는 **무instruct와 바이트 단위로 동일**했다.
- 대안은 **“시 낭독”** — 사용자가 "노래도 시라고 생각하면 들을 만하다"고 판정. 폰은 속도 0.94·음높이 소폭 상승으로 근사 가능(미적용).
- 진짜 노래가 필요하면 SVS 전용 모델(DiffSinger·YuE) 파이프라인을 2080ti에 새로 세워야 한다(별도 프로젝트).

## 문제 생기면 (증상 → 원인)

| 증상 | 원인/확인 |
|---|---|
| `음성 변환 실패: token_ids must be…` | 폰 GPU(WebGPU) 경로. 이 앱은 wasm(q8)만 쓴다 — 기기 캐시를 지우고 다시 |
| `말을 못 알아들었어` | 무음/짧은 녹음. 0.5초 더 말하고 다시 |
| `답변을 못 받았어` | bc-250 브리지(8778) 또는 테일스케일 확인 |
| `Invalid gateway API key` | 도구 경로(날씨·검색) 인증 문제. `server.py`가 `.env`의 `API_SERVER_KEY`를 붙인다 |
| 홈 화면 아이콘이 안 생김 | 구글 없는 ROM은 WebAPK 실패 → HyperOS '홈 화면 바로가기' 권한 허용, 또는 `/voice/lite` |
| 첫 사용이 느림 | 모델 394MB 다운로드(1회). 이후 캐시. 공개 경로는 17KB/s라 집(WiFi+테일스케일)에서 받을 것 |
| 화면은 뜨는데 버튼 무반응 | JS가 초반에 죽은 것. `/api/err`에 원인이 남는다(예: replaceState) |

## (미적용) 매트릭스도 밖에서 쓰고 싶을 때

지금 매트릭스 홈서버는 **conduwuit**(Podman 컨테이너, 8008, 모든 인터페이스)이고 `/voice` 퍼널과 별개다.
밖에서 Element를 쓰려면 **포트를 하나 더** 연다(Matrix는 경로 접두사를 못 씀):

```bash
sudo tailscale funnel --bg --https=8443 http://127.0.0.1:8008
# Element 홈서버 URL: https://<FUNNEL_HOST>:8443  (아이디는 @keunseok:<BC250> 그대로)
```

- 집 LAN에서는 이미 `http://<LAN_BC250>:8008`로 붙는다(테일스케일 불필요).
- **가입은 이미 닫혀 있음**(등록 API `M_UNRECOGNIZED`) — 공개해도 신규 가입은 안 된다.
- 위험: **비밀번호 로그인이 인터넷에 노출**. E2EE가 꺼져 있어 서버에 평문 저장 → 비번·토큰이 새면 대화까지 노출.
- 되돌리기: `sudo tailscale funnel --bg --https=8443 off`

자세한 함정·실측치는 `~/.hermes/skills/mlops/local-voice-gateway/references/phone-pwa-client.md`.
