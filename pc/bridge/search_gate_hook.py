#!/home/<USER>/.hermes/hermes-agent/venv/bin/python3
"""pre_llm_call 셸 훅 — '검색' 단어가 있으면 모델 판단 없이 웹검색 결과를 문맥에 주입한다.

요구사항(2026-12-05): 음성·Vector·Matrix·데스크탑 어느 경로로 오더라도 '인터넷'·'검색'
단어가 있으면 무조건 검색. 음성 경로는 voice_matrix_bridge 가 맡고, 이 훅은 Hermes
에이전트 경로(Matrix·데스크탑·API 8642)를 담당한다. 판정·조회 로직은 voice_direct 한 곳만 쓴다.

입력(stdin): {"hook_event_name": "pre_llm_call", "user_message": ..., "extra": {...}, ...}
출력(stdout): {"context": "[웹검색 결과] ..."}  ← 사용자 메시지 앞에 붙는다.
실패하면 아무것도 출력하지 않는다(fail-open) — 대화를 막지 않는다.

주의: 셸 훅 payload 는 이벤트별 인자를 `extra` 에 넣는다. 최상위 user_message 도 함께 본다.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import os
import sys

SCRIPTS = os.path.expanduser("~/.hermes/scripts")
sys.path.insert(0, SCRIPTS)

LOG = os.path.expanduser("~/.hermes/logs/search_gate.log")
MAX_CONTEXT = 1400


def _log(line: str) -> None:
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{_dt.datetime.now().isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def main() -> int:
    try:
        raw = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 0
    if not isinstance(raw, dict):
        return 0

    extra = raw.get("extra") if isinstance(raw.get("extra"), dict) else {}
    msg = (raw.get("user_message") or extra.get("user_message") or "").strip()
    platform = raw.get("platform") or extra.get("platform") or "?"
    if not msg:
        return 0

    try:
        import voice_direct
    except Exception as exc:                     # import 실패는 대화를 막지 않는다
        _log(f"import-fail {type(exc).__name__}: {exc}")
        return 0
    if not voice_direct.force_search(msg):
        return 0

    request = (f"'{msg[:40]}'")
    try:
        data = asyncio.run(voice_direct.fetch_for(msg, intent="search"))
    except Exception as exc:
        _log(f"{platform} err {type(exc).__name__}: {exc} {request}")
        return 0
    if not data:
        return 0

    if data.get("ok"):
        block = data.get("block") or ""
        header = ("[웹검색 완료 — 아래 결과에 있는 내용만 근거로 답한다. "
                  "결과에 없는 수치·가격·날짜는 지어내지 말고, 부족하면 부족하다고 말한다. "
                  "출처 규칙(필수): 각 줄 ' · 출처 사이트이름'의 이름을 문장 안에 한 번 넣고, 대괄호·괄호·점(.)은 쓰지 않는다. "
                  "출처를 지어내지 않는다.]\n")
        _log(f"{platform} search ok src={data.get('source')} {data.get('ms')}ms {request}")
    else:
        block = ("웹검색이 실패했다. '찾았다·확인했다'고 말하지 말고, 추측으로 값·가격·수치를 "
                 "만들지도 마라. \"지금 조회가 안 됐어, 잠시 뒤에 다시 물어봐줘\"라고만 짧게 말한다. "
                 "검색·도구·권한이 없다는 말은 하지 마라(조회는 서버가 직접 한다).")
        header = ""
        _log(f"{platform} search fail src={data.get('source')} {request}")

    ctx = (header + block)[:MAX_CONTEXT]
    print(json.dumps({"context": ctx}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
