# -*- coding: utf-8 -*-
"""music_play 에도 지목 매칭 추가 — 벡터(chipper) 경로까지 커버."""
import os
import shutil
import time

BR = os.path.expanduser("~/.hermes/scripts/voice_matrix_bridge.py")
BK = os.path.expanduser("~/AI/hermes_backup/" + time.strftime("%Y-%m-%d_%H-%M-%S"))
os.makedirs(BK, exist_ok=True)
shutil.copy2(BR, os.path.join(BK, os.path.basename(BR)))
print("백업:", BK)

src = open(BR, encoding="utf-8").read()
assert "play(named)" not in src, "이미 적용됨"

OLD = '''    query = str(body.get("query") or request.query.get("q") or "")
    want_weather = body.get("weather", True) is not False
    weather = await _music_weather() if want_weather else None
    track = music_lib.pick(query=query, weather=weather)
    if not track:'''

NEW = '''    query = str(body.get("query") or request.query.get("q") or "")
    want_weather = body.get("weather", True) is not False
    weather = await _music_weather() if want_weather else None

    # 1) 제목·가수 지목(한글 발음 포함) → LLM 없이 그 곡을 바로 튼다.
    #    벡터(chipper)는 /music/play?query=... 로 들어오므로 여기서 처리해야 적용된다.
    if query.strip():
        named = music_lib.find_by_name(query)
        if named:
            track = dict(named[0])
            music_lib.mark_played(track["id"])
            print(f"music: play(named) id={track['id']} {track['title']!r} "
                  f"q={query!r} score={track.get('score')}", flush=True)
            return web.json_response(_music_payload(track))

    track = music_lib.pick(query=query, weather=weather)
    # 2) 지목 의심 단어가 남아 있으면 라이브러리 전체를 후보로 LLM 해석(골든→Golden 등).
    if track and query.strip() and music_lib.name_query_words(query):
        try:
            alt, _why = await _llm_pick(query, weather, track, full=True)
            if alt and alt.get("id"):
                track = alt
        except Exception as exc:                       # noqa: BLE001
            print(f"music: llm-named skipped {type(exc).__name__}", flush=True)
    if not track:'''

assert OLD in src
src = src.replace(OLD, NEW, 1)
open(BR, "w", encoding="utf-8").write(src)
print("music_play 패치 완료")
