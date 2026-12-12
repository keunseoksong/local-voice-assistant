# -*- coding: utf-8 -*-
"""음악 지목 매칭(한글 발음 ↔ 영문 제목) + 브리지 지목 우선/전체목록 폴백."""
import os
import shutil
import time

STAMP = time.strftime("%Y-%m-%d_%H-%M-%S")
BK = os.path.expanduser("~/AI/hermes_backup/" + STAMP)
os.makedirs(BK, exist_ok=True)

LIB = os.path.expanduser("~/.hermes/scripts/music_lib.py")
BR = os.path.expanduser("~/.hermes/scripts/voice_matrix_bridge.py")
for p in (LIB, BR):
    shutil.copy2(p, os.path.join(BK, os.path.basename(p)))
print("백업:", BK)

# ────────────────────────── music_lib.py ──────────────────────────
lib = open(LIB, encoding="utf-8").read()
assert "def find_by_name" not in lib, "이미 적용됨"

NEW_FUNCS = '''
# ── 이름 지목 매칭 (한글 발음 ↔ 영문 제목) ────────────────────────────
_CHO_R = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j",
          "jj", "ch", "k", "t", "p", "h"]
_JUNG_R = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae",
           "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
_JONG_R = ["", "k", "k", "ks", "n", "nj", "nh", "t", "l", "lk", "lm", "lb",
           "ls", "lt", "lp", "lh", "m", "p", "ps", "t", "t", "ng", "t", "t",
           "k", "t", "p", "t"]


def romanize_hangul(text: str) -> str:
    """한글을 대략적인 로마자로 바꾼다(골든 → goldeun). 매칭용 근사치."""
    out = []
    for ch in text or "":
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            cho, jung, jong = code // 588, (code % 588) // 28, code % 28
            out.append(_CHO_R[cho] + _JUNG_R[jung] + _JONG_R[jong])
        else:
            out.append(ch)
    return "".join(out)


def _skeleton(text: str) -> str:
    """모음·공백·기호를 지운 자음 골격. 골든→gldn, Golden→gldn."""
    s = romanize_hangul(text or "").lower()
    return re.sub(r"[aeiou]", "", re.sub(r"[^a-z]", "", s))


_STOP = {
    "틀어", "틀어줘", "틀어봐", "재생", "들려줘", "들려", "듣고", "듣자", "음악",
    "노래", "곡", "하나", "좀", "해줘", "줘", "please", "play", "music", "song",
    "그거", "이거", "저거", "다시", "지금", "으로", "부터",
}


def name_query_words(query: str) -> list:
    """명령어·추임새를 뺀 '지목 의심' 단어 목록."""
    words = re.findall(r"[가-힣A-Za-z0-9']{2,}", query or "")
    return [w for w in words if w.lower() not in _STOP]


def find_by_name(query: str, limit: int = 3) -> list:
    """제목·가수로 곡을 찾는다. 한글 발음도 영문 제목과 맞춰본다.

    반환: [{'id','path','title','artist','genre','mood','score'}] (점수 내림차순)
    """
    q = (query or "").strip()
    if not q:
        return []
    words = name_query_words(q)
    if not words:
        return []
    ql = q.lower()
    con = connect()
    rows = con.execute(
        "SELECT id, path, title, artist, genre, mood FROM tracks").fetchall()
    con.close()

    hits = []
    for rid, path, title, artist, genre, mood in rows:
        t = (title or "").lower()
        a = (artist or "").lower()
        t_sk, a_sk = _skeleton(title or ""), _skeleton(artist or "")
        score = 0.0
        if t and t in ql:
            score += 12
        if a and a in ql:
            score += 8
        for w in words:
            wl = w.lower()
            if wl in t:
                score += 6
            elif wl in a:
                score += 4
            w_sk = _skeleton(w)
            if len(w_sk) >= 3:
                if w_sk == t_sk:
                    score += 14          # 골든 → Golden
                elif w_sk in t_sk:
                    score += 7
                elif w_sk == a_sk:
                    score += 10
        if score > 0:
            hits.append({"id": rid, "path": path, "title": title or Path(path).stem,
                         "artist": artist or "", "genre": genre or "",
                         "mood": mood, "score": round(score, 2)})
    hits.sort(key=lambda x: x["score"], reverse=True)
    return hits[:limit]


def mark_played(rid: int) -> None:
    """지목 재생도 재생 기록에 남긴다(최근 회피·통계용)."""
    try:
        con = connect()
        con.execute("UPDATE tracks SET last_played=?, play_count=play_count+1"
                    " WHERE id=?", (time.time(), rid))
        con.commit()
        con.close()
    except sqlite3.Error:
        pass


'''

ANCHOR = "def line_for(track: dict) -> str:"
assert ANCHOR in lib
lib = lib.replace(ANCHOR, NEW_FUNCS + ANCHOR, 1)
open(LIB, "w", encoding="utf-8").write(lib)
print("music_lib.py 패치 완료")

# ────────────────────── voice_matrix_bridge.py ──────────────────────
br = open(BR, encoding="utf-8").read()
assert "full: bool = False" not in br, "이미 적용됨"

OLD_SIG = "async def _llm_pick(user_text: str, weather, base: dict):"
NEW_SIG = "async def _llm_pick(user_text: str, weather, base: dict, full: bool = False):"
assert OLD_SIG in br
br = br.replace(OLD_SIG, NEW_SIG, 1)

OLD_ROWS = '''        rows = con.execute(
            "SELECT id, title, artist, mood, genre FROM tracks ORDER BY RANDOM() LIMIT 14"
        ).fetchall()'''
NEW_ROWS = '''        if full:      # 지목 의심: 라이브러리 전체를 후보로(한글 발음 → 영문 제목 해석)
            rows = con.execute(
                "SELECT id, title, artist, mood, genre FROM tracks ORDER BY title"
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT id, title, artist, mood, genre FROM tracks ORDER BY RANDOM() LIMIT 14"
            ).fetchall()'''
assert OLD_ROWS in br
br = br.replace(OLD_ROWS, NEW_ROWS, 1)

OLD_PROMPT = '''        "요청의 분위기(예: 눈, 비, 새벽, 신남, 잔잔함)와 시간대를 함께 고려해 가장 어울리는 번호 하나를 골라라. "'''
NEW_PROMPT = '''        ("사용자가 곡 제목이나 가수를 지목했다면(한글 발음이어도) 그 곡을 최우선으로 골라라. "
         if full else
         "요청의 분위기(예: 눈, 비, 새벽, 신남, 잔잔함)와 시간대를 함께 고려해 가장 어울리는 번호 하나를 골라라. ")'''
assert OLD_PROMPT in br
br = br.replace(OLD_PROMPT, NEW_PROMPT, 1)

OLD_TO = 'async with ClientSession(timeout=ClientTimeout(total=12)) as cs:'
NEW_TO = 'async with ClientSession(timeout=ClientTimeout(total=(25 if full else 12))) as cs:'
assert OLD_TO in br
br = br.replace(OLD_TO, NEW_TO, 1)

OLD_FLOW = '''    weather = await _music_weather()
    base = music_lib.pick(query=user_text, weather=weather)
    if not base:
        return "음악 폴더가 비어 있어. ~/음악에 곡을 넣어두면 시간대랑 날씨 맞춰서 골라줄게."
    track, why = await _llm_pick(user_text, weather, base)'''
NEW_FLOW = '''    weather = await _music_weather()

    # 1) 제목·가수 지목이면 LLM 없이 그 곡을 바로 튼다(한글 발음도 매칭).
    named = music_lib.find_by_name(user_text)
    if named:
        track = dict(named[0])
        music_lib.mark_played(track["id"])
        who = (" — %s" % track["artist"]) if track.get("artist") else ""
        line = f"응, {track['title']}{who}. 이거 틀었어."
        hold = _speech_seconds(line)
        _music_payload(track, hold=hold)
        print(f"music-chat: {action} named id={track['id']} score={track.get('score')} "
              f"title={track['title']!r}", flush=True)
        return line

    base = music_lib.pick(query=user_text, weather=weather)
    if not base:
        return "음악 폴더가 비어 있어. ~/음악에 곡을 넣어두면 시간대랑 날씨 맞춰서 골라줄게."
    # 2) 지목 의심 단어가 남아 있으면 라이브러리 전체를 후보로 넘겨 LLM 이 해석하게 한다.
    full = bool(music_lib.name_query_words(user_text))
    track, why = await _llm_pick(user_text, weather, base, full=full)'''
assert OLD_FLOW in br
br = br.replace(OLD_FLOW, NEW_FLOW, 1)

open(BR, "w", encoding="utf-8").write(br)
print("voice_matrix_bridge.py 패치 완료")
