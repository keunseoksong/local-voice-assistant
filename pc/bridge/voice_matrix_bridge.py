#!/usr/bin/env python3
"""음성 ↔ 매트릭스 문맥 공유 다리 + 기록.

두 가지를 한다:
1) 매트릭스 세션의 최근 대화를 시스템 메시지로 주입 (읽기)
2) 음성 턴이 끝나면 그 대화를 매트릭스 세션 DB에 기록 (쓰기)
   → 다음에 매트릭스에서 말을 걸어도 음성에서 나눈 얘기를 기억한다.

매트릭스 세션을 API로 직접 이어받는 것은 Hermes가 거부한다(409 permission_denied —
살아있는 채널 세션의 소유권 보호). 그래서 DB에 덧붙이는 방식을 쓴다.

- 입력:  OpenAI 호환 /v1/chat/completions (음성 엔진이 호출)
- 출력:  bc-250 Hermes API (/p/michel-local/v1)
"""
from __future__ import annotations

import datetime
import asyncio
import hashlib
import json
import mimetypes
import os
import pathlib
import re
import sqlite3
import time
import uuid

from aiohttp import web, ClientSession, ClientTimeout
try:  # aiohttp 3.10+
    from aiohttp.client_exceptions import ClientConnectionResetError
except ImportError:  # 구버전 호환
    class ClientConnectionResetError(ConnectionError):
        pass

import voice_schedule
import voice_direct
import voice_vision
import music_lib

LISTEN_HOST = "<BC250>"
LISTEN_PORT = 8778
TARGET = "http://<BC250>:8642/p/michel-local/v1"
DIRECT_URL = "http://127.0.0.1:5001/v1/chat/completions"   # bc-250 koboldcpp 상시 로딩(직결)
# 인격(시스템 프롬프트)은 사용자 로컬 파일에서 온다 — 이 저장소에는 포함하지 않는다.
# 모든 클라이언트(매트릭스·음성·안부)가 같은 시스템 프롬프트를 공유한다.
PERSONA_FILE = os.path.expanduser("~/.hermes/profiles/michel-local/SOUL.md")
# 클라이언트별 구분은 폐지 — 모든 클라이언트가 같은 프롬프트·리마인더를 쓴다.
# 실시간 데이터·검색이 필요한 발화만 Hermes(도구 보유)로 우회한다.
TOOL_HINT = re.compile(
    r"날씨|기온|더위|추위|비\s*와|눈\s*와|미세먼지|황사"
    r"|검색해|검색좀|알아봐|찾아봐|뉴스|속보"
    r"|환율|달러|위안|주가|시세|증시"
    r"|몇\s*시|지금\s*시간|오늘\s*날짜|며칠이야")
DIRECT_MAX_TOKENS = 2000      # 음성 답변 길이 상한(길고 풍부하게, 잘림 방지)
# 매 턴 마지막에 붙이는 스타일 리마인더 — 모델이 존댓말·짧은 답으로 흐르는 것을 막는다.
STYLE_REMINDER = (
    "답변 규칙: 한국어 반말로 짧게 답한다. 존댓말은 쓰지 않는다. "
    "길이는 8~12문장, 짧게 요약하지 말고 이어서 풀어낸다. "
    # 인격·말투의 정본은 사용자 로컬 프롬프트 파일(PERSONA_FILE)이다 — 공개 저장소에는 넣지 않는다.
    "기계·제품 설명(배터리·모드·시스템·로그)은 사용자가 물을 때만 한 번, 스스로 꺼내지 않는다. "
    "단, 사실 질문(뭐야/몇 개/어디야)만 2~3문장으로 짧게. 표·목록·이모지 도배 금지(이모지 최대 1개). "
    "날씨·검색·환율·시각은 서버가 직접 조회해 준다 — '권한이 없다·도구가 없다'는 말은 절대 하지 않는다. "
    "한국어로만 말한다 — 태국어·아랍어·일본어·키릴 문자를 섞지 않는다. "
    "\"태그 머리표([...])\", 3인칭 해설, 상담원 말투 금지."
)
TOOL_MAX_TOKENS = 250         # 도구(검색·날씨) 경로 — 짧은 음성 답변 강제
# 시각·날짜 질문은 모델 없이 즉답(결정적)
_TIME_Q = re.compile(r"몇\s*시|지금\s*시간|시간\s*좀|오늘\s*날짜|며칠이야|무슨\s*요일")
_DATE_Q = re.compile(
    r"(무슨\s*요일|요일이|요일은|무슨\s*날|날짜|며칠|몇\s*일이)"
    r"|(주말|내일|모레|글피|어제|그저께|\d+\s*일\s*(뒤|후|전)).{0,10}(언제|무슨\s*요일|요일|날짜|며칠)")
# 날씨·미세먼지 발화는 날짜 응답으로 가로채지 않는다(내일 날씨 → 예보 경로).
_WEATHER_Q = re.compile(r"날씨|기온|더위|추위|비\s*와|눈\s*와|우산|미세먼지|황사|습도")
# 시각·날짜는 "문장 전체가 정형 질문"일 때만 결정론으로 답한다(A안, 2026-11-24).
# 문장 내부 매칭을 버린 이유: "오늘은 금요일이었으면 좋겠다"·"금요일이면 좋을 텐데"·
# "내일 몇 시에 만날까"가 날짜/시각 질문으로 오인돼 감상 대신 날짜를 읊었다(실측 3건).
# 미탐(질문인데 모델로 감)은 손해가 작다 — 모델도 매 턴 시계·요일 앵커를 받는다.
_TIME_EXACT = (
    re.compile(r"^(지금|현재)?몇시(야|지|니|인가|인지|인가요|예요|에요)?(알려줘|알려|말해줘|말해)?$"),
    re.compile(r"^지금(시간|몇시)(이야|이지|인가|인지|알려줘)?$"),
    re.compile(r"^(오늘|내일|모레|글피|어제|그저께)(은|는|이|가|도)?"
               r"(무슨요일|무슨날|며칠|몇일|날짜|언제)"
               r"(이야|이지|이었어|였어|인가|인지|인가요|예요|냐|니|야|맞아|맞지)?"
               r"(알려줘|알려|말해줘|말해)?$"),
    re.compile(r"^(오늘|내일|모레|글피|어제|그저께)(은|는|이|가)?"
               r"(월|화|수|목|금|토|일)요일(이야|이지|인가|맞아|맞지)?$"),
    re.compile(r"^(무슨요일|며칠|몇일|날짜)(이야|이지|인가|인지|예요)?$"),
    re.compile(r"^(날짜|시간)(좀)?(알려줘|알려|말해줘|말해|가르쳐줘|가르쳐)$"),
    re.compile(r"^(\d{1,2}일)(뒤|후|전)(은|는)?(무슨요일|날짜|며칠|언제)(이야|이지|인가)?$"),
    re.compile(r"^(이번|다음)?주말(은|는|이|가)?(무슨요일|언제|며칠|날짜|무슨날)"
               r"(이야|이지|인가|야|인가요|예요)?(알려줘|알려|말해줘|말해)?$"),
)
TRANSLATE_URL = "http://127.0.0.1:5001/v1/chat/completions"   # bc-250 koboldcpp (로컬·무료)
PROFILE_DIR = "/home/<USER>/.hermes/profiles/michel-local"
SESSION_FILE = os.path.join(PROFILE_DIR, "voice_matrix_session.txt")
DB = os.path.join(PROFILE_DIR, "state.db")
DEFAULT_SESSION = "20261023_164702_603786f2"
_MATRIX_SID = re.compile(r"^\d{8}_\d{6}_[0-9a-f]{6,32}$")   # 매트릭스(게이트웨이) 세션 ID 꼴(해시 길이 가변)
_SESS_CACHE: tuple[str, float] | None = None
MAX_SESSION_MSGS = 5000      # 세션 크기 자체는 상한을 두지 않는다 — 주입은 최근 4건×200자로 이미 제한됨
HISTORY_MESSAGES = 4          # 주입할 최근 메시지 수 (사진 결과 턴이 최소 2교환 남게)
HISTORY_MAX_CHARS = 600       # 주입 프롬프트 폭주 방지
PER_MESSAGE_MAX_CHARS = 200   # 메시지 한 건 최대 길이
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")
_PAREN = re.compile(r"[\(（\[][^\)）\]]{0,200}[\)）\]]")
MIN_RECORD_CHARS = 2          # 이보다 짧은 발화는 기록하지 않음
REMINDERS_FILE = "/home/<USER>/.hermes/scripts/voice_reminders.json"


def matrix_session_id() -> str:
    """매트릭스 봇이 지금 쓰는 세션을 자동으로 따라간다.

    고정 ID를 쓰면 봇이 새 세션을 열었을 때(재시작·/new) 음성이 옛 세션에만 쌓여
    "기억 못 한다"가 된다. 그래서 (1) 파일 값 → (2) DB에서 가장 최근 매트릭스 세션
    (`YYYYMMDD_HHMMSS_hex` 꼴, `api-`/`local-` 제외) 순으로 고른다.
    """
    global _SESS_CACHE
    now = time.time()
    if _SESS_CACHE and now - _SESS_CACHE[1] < 5:
        return _SESS_CACHE[0]

    candidate = ""
    oversized: set[str] = set()
    if os.path.exists(DB):
        try:
            con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
            try:
                rows = con.execute(
                    "SELECT session_id, MAX(timestamp), COUNT(*) FROM messages "
                    "WHERE session_id NOT LIKE 'api-%' AND session_id NOT LIKE 'local-%' "
                    "GROUP BY session_id ORDER BY MAX(timestamp) DESC LIMIT 20").fetchall()
            finally:
                con.close()
            for sid, _last, cnt in rows:
                sid = str(sid or "")
                if not _MATRIX_SID.match(sid):
                    continue
                if int(cnt or 0) > MAX_SESSION_MSGS:
                    # 폭주한 세션(수만 토큰)은 문맥 주입에서 제외한다 — 프리필 폭발 방지.
                    oversized.add(sid)
                    continue
                candidate = sid
                break
        except sqlite3.Error:
            candidate = ""

    if not candidate:
        try:
            with open(SESSION_FILE, encoding="utf-8") as f:
                saved = f.read().strip()
        except OSError:
            saved = ""
        if saved and saved not in oversized and _MATRIX_SID.match(saved):
            candidate = saved

    if not candidate:
        # 쓸 만한 세션이 없다 → 주입·기록 생략. 새 매트릭스 세션이 생기면 자동으로 붙는다.
        _SESS_CACHE = ("", now)
        return ""

    try:
        with open(SESSION_FILE, "w", encoding="utf-8") as f:
            f.write(candidate)
    except OSError:
        pass
    _SESS_CACHE = (candidate, now)
    return candidate


def recent_history() -> list[tuple[str, str, float]]:
    """(role, text, timestamp) 목록 — 최근 메시지부터 역순 조회 후 정순 정렬."""
    sid = matrix_session_id()
    if not os.path.exists(DB):
        return []
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        try:
            rows = list(con.execute(
                "SELECT role, content, timestamp FROM messages WHERE session_id = ? "
                "AND role IN ('user','assistant') AND content IS NOT NULL "
                "ORDER BY rowid DESC LIMIT ?", (sid, HISTORY_MESSAGES)))
        finally:
            con.close()
    except sqlite3.Error:
        return []
    out: list[tuple[str, str, float]] = []
    budget = HISTORY_MAX_CHARS
    # 최신부터 채운다 — 오래된 긴 메시지가 예산을 다 먹고 최신 발화가 잘리는 것을 막는다.
    for role, text, ts in rows:
        text = str(text or "").strip()
        if not text:
            continue
        if len(text) > PER_MESSAGE_MAX_CHARS:
            text = text[:PER_MESSAGE_MAX_CHARS] + "…"
        if len(text) > budget:
            text = text[:budget]
        budget -= len(text)
        out.append((role, text, float(ts or 0.0)))
        if budget <= 0:
            break
    return list(reversed(out))


# ── 이상한 문자 필터 ─────────────────────────────────────────────────────────
# 모델이 가끔 태국어·아랍어 같은 다른 문자를 섞어 낸다(실측: "ตอนนี้ 배터리도 꽉 찼고").
# 그대로 두면 지난 대화 주입 → 모방 → 낭독까지 오염이 이어진다.
# 허용: 한글·한자·라틴·그리스·숫자·문장부호·공백. 금지: 그 밖의 문자권 + 제로폭/제어.
_FOREIGN_RE = re.compile(
    "[" 
    "\u0e00-\u0eff"      # 태국·라오
    "\u1000-\u109f"      # 미얀마
    "\u1780-\u17ff"      # 크메르
    "\u0f00-\u0fff"      # 티베트
    "\u0590-\u05ff"      # 히브리
    "\u0600-\u06ff"      # 아랍
    "\u0700-\u074f"      # 시리아
    "\u0780-\u07bf"      # 타나
    "\u0900-\u097f"      # 데바나가리
    "\u0980-\u09ff"      # 벵골
    "\u0a00-\u0aff"      # 구르무키
    "\u0a80-\u0aff"      # 구자라트
    "\u0b00-\u0b7f"      # 오리야
    "\u0b80-\u0bff"      # 타밀
    "\u0c00-\u0c7f"      # 텔루구
    "\u0c80-\u0cff"      # 칸나다
    "\u0d00-\u0d7f"      # 말라얄람
    "\u0d80-\u0dff"      # 싱할라
    "\u1200-\u137f"      # 에티오피아
    "\u0530-\u058f"      # 아르메니아
    "\u0400-\u052f"      # 키릴(러시아어)
    "\u10a0-\u10ff"      # 조지아
    "\u3040-\u30ff"      # 히라가나·가타카나
    "\u31f0-\u31ff"      # 가타카나 확장
    "\uff66-\uff9f"      # 반각 가타카나
    "\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff"   # 제로폭·방향 제어
    "\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f"    # 제어문자(개행·탭 제외)
    "]"
)


_VOICE_TAG = re.compile(r"\[\s*로컬\s*\]\s*")
_VOICE_TOOL = re.compile(r"\[\s*\w+\s*\{[^}]*\}\s*\]\s*")


def _strip_voice_markup(text: str) -> str:
    """음성 출력에서 태그·도구 호출 텍스트를 걷어낸다 — TTS가 대괄호를 낭독하지 않게.

    SOUL.md 한 파일을 음성·매트릭스가 공유하므로 매트릭스용 태그가 음성에도 붙는다.
    스트림 델타가 글자 단위로 쪼개지면 일부는 놓치므로, 프롬프트(리마인더)에서도
    태그를 쓰지 말라고 지시한다(이중 방어).
    """
    if not text:
        return text
    return _VOICE_TOOL.sub("", _VOICE_TAG.sub("", text))


def _strip_foreign(text: str, strip_edges: bool = True) -> str:
    """다른 문자권 문자를 걷어내고 남은 공백을 정리한다. 스트림 청크는 가장자리 공백을 보존한다."""
    if not text:
        return ""
    cleaned = _FOREIGN_RE.sub(" ", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r" +\n", "\n", cleaned)
    return cleaned.strip() if strip_edges else cleaned


class _StreamTextFilter:
    """상류 텍스트를 걸러서 흘려보낸다 — 실시간 음성 낭독까지 오염을 막는다.

    SSE는 빈 줄로 이벤트가 끝나므로 **완성된 이벤트 단위**로만 손댄다(JSON·UTF-8이
    조각나지 않는다). 해석에 실패하면 원본을 그대로 통과시킨다 — 필터가 스트림을
    끊는 일이 없어야 한다. 경계가 오래 안 보이면(비정상 상류) 원본을 흘려보낸다.
    """

    MAX_HOLD = 8192

    def __init__(self) -> None:
        self.buf = b""
        self.stream = False

    def feed(self, chunk: bytes) -> bytes:
        self.buf += chunk
        if not self.stream and b"data:" in self.buf:
            self.stream = True
        out = bytearray()
        while True:
            idx = self.buf.find(b"\n\n")
            if idx == -1:
                break
            event, self.buf = self.buf[: idx + 2], self.buf[idx + 2:]
            out += self._event(event)
        if len(self.buf) > self.MAX_HOLD:      # 비정상 상류 — 원본 그대로 흘린다
            out += self.buf
            self.buf = b""
        return bytes(out)

    def flush(self) -> bytes:
        rest, self.buf = self.buf, b""
        if not rest:
            return b""
        return self._event(rest) if self.stream else self._json(rest)

    def _event(self, event: bytes) -> bytes:
        lines = []
        for line in event.split(b"\n"):
            if line.startswith(b"data:"):
                head = b"data:"
                payload = line[5:].lstrip()
                if not payload or payload.strip() == b"[DONE]":
                    lines.append(line)
                else:
                    lines.append(head + b" " + self._json(payload))
            else:
                lines.append(line)
        return b"\n".join(lines)

    def _json(self, payload: bytes) -> bytes:
        try:
            obj = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return payload
        if not self._walk(obj):
            return payload
        return json.dumps(obj, ensure_ascii=False).encode("utf-8")

    def _walk(self, node) -> bool:
        changed = False
        if isinstance(node, dict):
            for key, val in list(node.items()):
                if isinstance(val, str) and key in ("content", "text", "reasoning_content"):
                    new = _strip_voice_markup(_strip_foreign(val, strip_edges=False))
                    if new != val:
                        node[key] = new
                        changed = True
                elif isinstance(val, (dict, list)):
                    changed = self._walk(val) or changed
        elif isinstance(node, list):
            for item in node:
                changed = self._walk(item) or changed
        return changed


def _load_persona_note() -> str:
    """(문서용) 필터는 프롬프트가 아니라 코드에서 걸린다."""
    return "스트림·기록·주입 3중 필터"


def _sanitize(text: str) -> str:
    """주입용 이전 대화 정리 — 이모지·괄호 지문(무대 지시)을 걷어낸다.

    그대로 넣으면 모델이 그 화법(이모지 도배·'흐읍…! …?')을 그대로 따라한다.
    """
    text = _PAREN.sub(" ", text or "")
    text = _EMOJI.sub("", text)
    text = _strip_foreign(text)
    return re.sub(r"\s+", " ", text).strip()


_WEEKDAY = ("월", "화", "수", "목", "금", "토", "일")
# ── 날짜·요일·상대날짜 ───────────────────────────────────────────────────────
# "내일 무슨 요일이야"를 "오늘 요일"로 답하던 버그를 고친다. 모델에게 계산을
# 시키지 않고 브리지가 대상 날짜를 직접 구해 문장을 만든다(틀릴 여지를 없앤다).
_DAY_OFFSETS = (("그저께", -2), ("그제", -2), ("어제", -1), ("오늘", 0),
                ("내일", 1), ("모레", 2), ("글피", 3))
_DAY_LABEL = {1: "내일", 2: "모레", 3: "글피", -1: "어제", -2: "그저께"}


def _target_day(text: str, now: datetime.datetime) -> int:
    """발화가 가리키는 날짜 오프셋(일). 못 찾으면 0(오늘)."""
    off = 0
    for kw, o in _DAY_OFFSETS:
        if kw in text:
            off = o
            break
    m = re.search(r"(\d+)\s*일\s*(뒤|후|전)", text)
    if m:
        n = int(m.group(1))
        off = -n if m.group(2) == "전" else n
    if "주말" in text and off == 0:
        wd = now.weekday()                      # 월=0 … 토=5, 일=6
        off = (5 - wd) % 7 if wd <= 5 else 6    # 다가오는 토요일
    return off


def _josa(word: str, with_batchim: str, without: str) -> str:
    """받침 유무에 맞는 조사를 고른다('내일은' / '모레는')."""
    if not word:
        return without
    ch = word[-1]
    if "가" <= ch <= "힣":
        return with_batchim if (ord(ch) - 0xAC00) % 28 else without
    return without


def _human_date(d: datetime.datetime) -> str:
    return f"{d.year}년 {d.month}월 {d.day}일 {_WEEKDAY[d.weekday()]}요일"


def _norm_q(text: str) -> str:
    """공백·문장부호를 걷어낸 비교용 문자열(음성 STT는 물음표가 없을 때가 많다)."""
    return re.sub(r"[\s?？!！.,~…]+", "", text or "")


# ── 음악 명령 판정 ───────────────────────────────────────────────────────────
# LLM 을 거치지 않는다: 곡 선택은 코드가 하고, 모델은 문장을 쓰지 않는다.
_MUSIC_STOP = re.compile(r"(음악|노래|곡).{0,6}(그만|멈춰|꺼|정지)|그만\s*틀어|음악\s*꺼")
_MUSIC_NEXT = re.compile(r"(다음\s*곡|다음곡|다른\s*곡|넘겨|스킵|skip)")
_MUSIC_PLAY = re.compile(
    r"(음악|노래|곡|뮤직).{0,12}(틀어|틀|들려|들어|들을|듣|재생|켜줘|켜|추천|골라|부탁|넣어|바꿔)"
    r"|(틀어|들려|재생)\s*줘"
    r"|음악\s*좀")


def music_intent(text: str) -> str | None:
    """'stop' | 'next' | 'play' | None."""
    if not text:
        return None
    if _MUSIC_STOP.search(text):
        return "stop"
    if _MUSIC_NEXT.search(text):
        return "next"
    if _MUSIC_PLAY.search(text):
        return "play"
    return None


async def _llm_pick(user_text: str, weather, base: dict, full: bool = False):
    """Gemma4 가 후보 중 하나를 고른다 → (track, 한줄이유|None). 실패하면 (base, None).

    정규화(pick)는 후보를 만드는 데만 쓰고, 최종 선택은 모델이 요청·시간·날씨를 함께 본다.
    """
    try:
        con = sqlite3.connect(music_lib.DB, timeout=10)
        if full:      # 지목 의심: 라이브러리 전체를 후보로(한글 발음 → 영문 제목 해석)
            rows = con.execute(
                "SELECT id, title, artist, mood, genre FROM tracks ORDER BY title"
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT id, title, artist, mood, genre FROM tracks ORDER BY RANDOM() LIMIT 14"
            ).fetchall()
        con.close()
    except sqlite3.Error:
        rows = []
    if not rows:
        return base, None
    cands = [base] + [{"id": r[0], "title": r[1], "artist": r[2], "mood": r[3], "genre": r[4]}
                      for r in rows if r[0] != base.get("id")]
    listing = "\n".join(
        "%d. %s — %s [%s/%s]" % (i, c.get("title"), c.get("artist") or "?",
                                 c.get("mood") or "?", c.get("genre") or "?")
        for i, c in enumerate(cands))
    wx = json.dumps(weather, ensure_ascii=False)[:200] if weather else "정보없음"
    if full:      # 지목 모드: 전체 라이브러리가 후보이므로 '지목 우선' 지시를 준다
        instr = ("사용자가 곡 제목이나 가수를 지목했다면(한글 발음이어도) 그 곡을 최우선으로 골라라. "
                 "지목한 곡이 없으면 요청 분위기와 시간대에 맞는 곡을 골라라. ")
    else:
        instr = ("요청의 분위기(예: 눈, 비, 새벽, 신남, 잔잔함)와 시간대를 함께 고려해 "
                 "가장 어울리는 번호 하나를 골라라. ")
    prompt = (
        "지금 %s, 날씨 %s.\n사용자 요청: %s\n\n후보:\n%s\n\n"
        + instr
        + 'JSON 외 다른 글자 없이: {"i": 번호, "line": "왜 골랐는지 한국어 한 문장, 반말, 30자 내외"}'
    ) % (time.strftime("%Y-%m-%d %H:%M"), wx, (user_text or "")[:120], listing)
    body = {"model": "gemma", "stream": False, "max_tokens": 80, "temperature": 0.6,
            "messages": [{"role": "user", "content": prompt}]}
    try:
        async with ClientSession(timeout=ClientTimeout(total=(25 if full else 12))) as cs:
            async with cs.post("http://127.0.0.1:5001/v1/chat/completions", json=body) as r:
                data = await r.json()
        txt = (data["choices"][0]["message"]["content"] or "")
        m = re.search(r'"i"\s*:\s*(\d+)', txt)
        if not m:
            return base, None
        idx = int(m.group(1))
        if not 0 <= idx < len(cands):
            return base, None
        lm = re.search(r'"line"\s*:\s*"([^"]{2,60})"', txt)
        return cands[idx], (lm.group(1).strip() if lm else None)
    except Exception as exc:                     # noqa: BLE001
        print(f"llm-pick skipped: {type(exc).__name__}", flush=True)
        return base, None


def _last_utterance(text: str) -> str:
    """마지막 발화 한 줄만 돌려준다.

    3540 s2s 클라이언트는 응답을 못 받은 사용자 발화를 개행으로 합쳐 보낸다
    (실측: '그렇게 하고 있었거든.\\n음악 틀어줘\\n…\\n뭐 해?'). 그 상태로 의도 판정을 하면
    마지막에 '뭐 해?'라고 말해도 앞의 '음악 틀어줘' 때문에 매 발화가 음악 명령으로 잡혀
    곡이 나오고 LLM 발화와 충돌한다(2026-12-05 사고).
    """
    for line in reversed((text or "").splitlines()):
        s = line.strip()
        if s:
            return s
    return (text or "").strip()


async def music_chat(action: str, user_text: str, device: str = '') -> str:
    """음악 명령 처리 → 음성으로 읽을 한 줄."""
    _NOW_MUSIC["owner"] = device or _NOW_MUSIC.get("owner", "")
    if action == "stop":
        _NOW_MUSIC["playing"] = False
        return "응, 음악 껐어."
    prev = int(_NOW_MUSIC.get("id") or 0)
    if action == "next" and prev:
        try:
            con = sqlite3.connect(music_lib.DB, timeout=10)
            con.execute("UPDATE tracks SET skip_count=skip_count+1 WHERE id=?", (prev,))
            con.commit()
            con.close()
        except sqlite3.Error:
            pass
    weather = await _music_weather()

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
    track, why = await _llm_pick(user_text, weather, base, full=full)
    who = (" — %s" % track["artist"]) if track.get("artist") else ""
    # 음악이 나오는 동안에는 음성 명령이 불가능하므로 "다음 곡이라고 해줘" 안내는 붙이지 않는다
    # (2026-12-10 변경 요청: 멘트 삭제)
    line = (f"{why} {track['title']}{who}."
            if why else music_lib.line_for(track))
    # 비서가 말을 마친 뒤 곡이 시작하도록 대사 길이만큼 재생 시각을 미룬다(두 소리가 겹치지 않게).
    hold = _speech_seconds(line)
    n_syl = len(re.sub(r"\s+", "", line))
    _music_payload(track, hold=hold)
    print(f"music-chat: {action} id={track['id']} mood={track.get('mood')} "
          f"llm={'yes' if why else 'no'} line={n_syl}음절 hold={hold}s", flush=True)
    return line


def _is_time_question(text: str) -> bool:
    """문장 전체가 정형 시각·날짜 질문인가.

    문장 안쪽은 보지 않는다 — 감상("금요일이면 좋을 텐데")을 질문으로 오인해
    날짜를 읊어버리던 사고를 구조적으로 막는다. 나머지는 모델이 시계를 보고 답한다.
    """
    if not text or _WEATHER_Q.search(text):
        return False
    t = _norm_q(text)
    return any(p.match(t) for p in _TIME_EXACT)


def _time_answer(text: str) -> str:
    """시각·날짜 질문의 결정론 답변 — 모델·도구를 거치지 않는다."""
    now = datetime.datetime.now()
    off = _target_day(text, now)
    day = now + datetime.timedelta(days=off)
    if off == 0 and not re.search(r"요일|날짜|며칠|무슨\s*날", text):
        return (f"오늘은 {_human_date(now)}이고, 지금은 {_time_bucket(now.hour)} "
                f"{now.hour}시 {now.minute}분이야.")
    if off == 0:
        return f"오늘은 {_human_date(day)}이고, 지금은 {_time_bucket(now.hour)} {now.hour}시 {now.minute}분이야."
    if "주말" in text and 0 < off <= 6:
        label = "이번 주말"
    else:
        label = _DAY_LABEL.get(off, f"{off}일 뒤" if off > 0 else f"{-off}일 전")
    return f"{label}{_josa(label, '은', '는')} {_human_date(day)}이야."


def _ago(ts: float) -> str:
    """지금으로부터의 경과를 사람 말로. timestamp가 없으면 빈 문자열."""
    if not ts:
        return ""
    m = int((time.time() - ts) / 60)
    if m < 2:
        return "방금"
    if m < 60:
        return f"{m}분 전"
    if m < 24 * 60:
        return f"{m // 60}시간 {m % 60}분 전"
    return f"{m // (24 * 60)}일 전"


def _time_bucket(h: int) -> str:
    if 6 <= h < 11:
        return "아침"
    if 11 <= h < 14:
        return "점심때"
    if 14 <= h < 18:
        return "오후"
    if 18 <= h < 22:
        return "저녁"
    if 22 <= h < 24:
        return "밤"
    return "새벽"


def _now_hint() -> str:
    """매 턴 맨 끝(가장 잘 먹히는 위치)에 붙는 시각 한 줄."""
    now = datetime.datetime.now()
    ye = (now - datetime.timedelta(days=1)).weekday()
    tm = (now + datetime.timedelta(days=1)).weekday()
    return (f"지금 시각: {now:%Y-%m-%d}({_WEEKDAY[now.weekday()]}) {now:%H:%M} — "
            f"{_time_bucket(now.hour)}. 오늘은 {_WEEKDAY[now.weekday()]}요일, "
            f"내일은 {_WEEKDAY[tm]}요일, 어제는 {_WEEKDAY[ye]}요일. "
            "날짜·요일·상대 날짜는 이 값을 그대로 쓰고 계산해서 지어내지 않는다. "
            "인사·식사·일정은 이 시각 기준으로 말하고, 시각 자체를 매번 입에 올리지는 않는다.")


def context_message() -> dict | None:
    """최근 대화 + 현재 시각. 시각이 없으면 모델이 어제 점심 대화를 '지금'으로 읽는다."""
    now = datetime.datetime.now()
    head = (f"지금 시각: {now:%Y-%m-%d}({_WEEKDAY[now.weekday()]}) {now:%H:%M} — "
            f"{_time_bucket(now.hour)}. 오늘은 {_human_date(now)}, "
            f"내일은 {_human_date(now + datetime.timedelta(days=1))}, "
            f"어제는 {_human_date(now - datetime.timedelta(days=1))}.")
    hist = recent_history()
    lines = []
    for r, t, ts in hist:
        t = _sanitize(t)
        if len(t) < 2:
            continue
        age = _ago(ts)
        prefix = f"[{age}] " if age else ""
        lines.append(f"{prefix}{'user' if r == 'user' else 'assistant'}: {t}")
    if not lines:
        return {"role": "system", "content": (
            head + "\n규칙: 인사·식사·일정 제안은 이 시각 기준으로 한다.")}
    return {
        "role": "system",
        "content": (
            head
            + "\n아래는 지난 대화 기록이다. 대괄호의 경과 시간을 반드시 본다 — 1시간 넘은 대화는 "
              "이미 지난 일이므로 지금 벌어지는 일처럼 이어 말하지 않는다. 말투만 참고하고 "
              "이모지·과장된 감탄사는 쓰지 않는다.\n\n"
            + "\n".join(lines)
            + "\n규칙: 인사·식사·일정 제안은 '지금 시각' 기준으로 한다. 과거 대화 속 시간대"
              "(점심·아침 등)를 지금으로 착각하지 않고, 지난 대화를 방금 한 일처럼 말하지 않는다."
        ),
    }


def record_exchange(user_text: str, assistant_text: str) -> int:
    """음성 턴을 매트릭스 세션에 덧붙인다. 기록한 행 수를 돌려준다."""
    user_text = _strip_foreign((user_text or "").strip())
    assistant_text = _strip_foreign((assistant_text or "").strip())
    if len(user_text) < MIN_RECORD_CHARS and len(assistant_text) < MIN_RECORD_CHARS:
        return 0
    sid = matrix_session_id()
    if not sid:
        return 0            # 쓸 만한 매트릭스 세션이 없으면 기록하지 않는다(빈 세션 오염 방지)
    written = 0
    try:
        con = sqlite3.connect(DB, timeout=10)
        try:
            now = time.time()
            for role, text in (("user", user_text), ("assistant", assistant_text)):
                if len(text) < MIN_RECORD_CHARS:
                    continue
                cur = con.execute(
                    "INSERT INTO messages (session_id, role, content, timestamp, finish_reason,"
                    " observed, _compressed_summary, active, compacted, message_uid)"
                    " VALUES (?,?,?,?,?,0,0,1,0,?)",
                    (sid, role, text, now,
                     "stop" if role == "assistant" else None,
                     hashlib.md5(uuid.uuid4().bytes).hexdigest()))
                con.execute("UPDATE messages SET display_order = ? WHERE id = ?",
                            (cur.lastrowid, cur.lastrowid))
                written += 1
                now += 0.001
            con.commit()
        finally:
            con.close()
    except sqlite3.Error as exc:  # 기록 실패가 대화를 막지는 않는다
        print(f"record failed: {exc}", flush=True)
        return 0
    print(f"recorded {written} rows → {sid}", flush=True)
    return written


def _extract_delta(line: str) -> str:
    """SSE 'data: {...}' 한 줄에서 content 조각을 꺼낸다."""
    if not line.startswith("data:"):
        return ""
    payload = line[5:].strip()
    if not payload or payload == "[DONE]":
        return ""
    try:
        obj = json.loads(payload)
    except json.JSONDecodeError:
        return ""
    choices = obj.get("choices") or []
    if not choices:
        return ""
    return ((choices[0] or {}).get("delta") or {}).get("content") or ""


def _sched_answer(when, task: str, ok: bool, err: str = "") -> str:
    """예약 요청은 모델 대신 코드가 확실한 문장으로 답한다(환각 방지)."""
    if ok:
        return (f"[로컬] 네, {when.month}월 {when.day}일 "
                f"{when.hour:02d}시 {when.minute:02d}분에 '{task}' 알려줄게 — 예약해뒀어 ✅")
    return (f"[로컬] 미안, {when.month}월 {when.day}일 {when.hour:02d}시 "
            f"{when.minute:02d}분 예약이 실패했어. 사유: {err[:60]}")


async def _stream_fixed(request: web.Request, text: str) -> web.StreamResponse:
    out = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
    await out.prepare(request)
    chunk = {"id": "sched-fixed", "object": "chat.completion.chunk", "model": "michel-local",
             "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}}]}
    await out.write(b"data: " + json.dumps(chunk, ensure_ascii=False).encode() + b"\n\n")
    done = {"id": "sched-fixed", "object": "chat.completion.chunk", "model": "michel-local",
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
    await out.write(b"data: " + json.dumps(done, ensure_ascii=False).encode() + b"\n\n")
    await out.write(b"data: [DONE]\n\n")
    await out.write_eof()
    return out


VOICE_SKIP = re.compile(r"<!--\s*voice:skip\s*-->.*?<!--\s*/voice:skip\s*-->", re.S)


def load_persona() -> str:
    """SOUL.md 정본에서 음성용 프롬프트를 만든다.

    매트릭스 전용 구간(voice:skip)은 걷어낸다 — 태그 지시가 음성에 새면 koboldcpp가
    글자 단위 델타로 보내는 탓에 스트림 필터가 못 잡아 TTS가 대괄호를 낭독하고,
    프롬프트가 커져 첫 토큰도 늦어진다.
    """
    path = PERSONA_FILE
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return "너는 다정한 한국어 컴패니언 비서다. 반말로 짧게 답한다."
    return VOICE_SKIP.sub("", text).strip()


def needs_tools(text: str) -> bool:
    """실시간 데이터가 필요한 발화인지 — 판정은 voice_direct.detect() 한 곳만 쓴다.

    예전에는 브리지 TOOL_HINT와 voice_direct.detect() 두 정규식이 따로 있었고, 한쪽만
    매칭되면 데이터 없이 모델이 답해 "데이터가 없다"는 말이 나왔다(2026-11-11 지적).
    """
    return voice_direct.detect(text or "") is not None


# 정규식이 놓친 발화 중 '데이터 질문처럼 보이는' 것만 12B에게 한 번 묻는다.
# 신호: 시간어·판단 요청 어미·물음표. 잡담("안녕", "코드 왜 안 돼")에는 안 물어 0.6초를 아낀다.
# 데이터 **명사**만 신호로 본다. '오늘·내일·주말·?로 끝남'까지 넣으면 잡담 대부분이
# 분류기로 빠지고, 그 60토큰 콜이 koboldcpp 캐시를 덮어써 본 응답이 전량 재처리된다
# (2026-12-04 실측: '주말에 뭐 하지?' → 분류기 → 첫 토큰 10초 / 분류기 없이 0.5초).
_DATA_Q_RE = re.compile(
    r"날씨|기온|더위|추위|비\s*와|눈\s*와|태풍|미세먼지|황사|우산|습도|옷차림"
    r"|환율|달러|위안|엔화|주가|증시|지수|시세|최저가|최저\s*가격|가격"
    r"|검색|검섹|인터넷|웹|구글|조사|최신|뉴스|속보|기사|알아봐|찾아봐"
    r"|박스|GPU|그래픽카드|Strata|PolyStrata|ComfyUI|VRAM")
_CHAT_RE = re.compile(r"뭐\s*하고|뭐했|뭐\s*해|무슨\s*일|기분|안녕|얘기해|생각나|보고\s*싶|심심")
_CLASSIFIER_SYS = (
    "발화가 실시간 데이터 요청인지 판정한다. JSON 한 줄로만 답한다. "
    '형식: {"intent":"weather|search|rate|box|none","arg":"도시 또는 검색어"} '
    "weather=날씨·기온·비·눈·태풍·미세먼지·우산·옷차림·외출 판단, "
    "search=검색·뉴스·시세·주가·증시·지수·가격·최저가·제품 정보·쇼핑 상품(타오바오 등), "
    "box=2080ti 박스·GPU·Strata·PolyStrata·ComfyUI의 지금 상태(온도·여유·켜져 있는지) 확인, "
    "rate=환율·환전. 과거 회상·제어 요청('켜줘')·잡담·일상·코딩 질문은 none."
)


def _looks_like_data_q(text: str) -> bool:
    """데이터 질문처럼 보이는가 — 잡담('오늘 뭐 하고 있었어?')에 0.6초를 쓰지 않게 한 겹 거른다."""
    t = text or ""
    if _CHAT_RE.search(t):
        return False
    return bool(_DATA_Q_RE.search(t))


async def classify_intent(text: str) -> tuple[str, str] | None:
    """12B에게 의도만 묻는다(짧은 프롬프트, 0.6초). 실패하면 None → 평소 직결 경로."""
    body = {
        "model": "gemma", "max_tokens": 60, "temperature": 0,
        "reasoning_effort": "none",
        "messages": [{"role": "system", "content": _CLASSIFIER_SYS},
                     {"role": "user", "content": text}],
    }
    try:
        async with ClientSession(timeout=None) as cs:
            async with cs.post(DIRECT_URL, json=body, timeout=8) as r:
                d = await r.json(content_type=None)
        raw = ((d["choices"][0]["message"] or {}).get("content") or "").strip()
        obj = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        intent = str(obj.get("intent") or "none").strip().lower()
        if intent not in ("weather", "search", "rate", "box"):
            return None
        return intent, str(obj.get("arg") or "").strip()
    except Exception as exc:              # 분류 실패는 대화를 막지 않는다
        print(f"classify failed {type(exc).__name__}: {exc}", flush=True)
        return None


async def direct_chat(request: web.Request, body: dict, user_text: str,
                      extra_system: str | None = None) -> web.StreamResponse:
    """koboldcpp 직결 — 짧은 페르소나 + 최근 문맥만 실어 빠르게 답한다.

    extra_system 이 있으면 실시간 데이터 블록으로 취급해 temperature를 낮추고
    데이터에 없는 내용을 지어내지 않도록 지시한다.
    """
    all_msgs = [m for m in (body.get("messages") or [])
                if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    # ctx(context_message)가 최근 대화를 이미 담는다 — messages에도 히스토리를 넣으면
    # 같은 대화가 두 번 들어가 프롬프트가 부풀고 캐시 접두사가 깨진다.
    # 실측(2026-12-04): 히스토리 4개 → 다음 턴 6,184토큰·첫 토큰 35.6초 /
    #                   마지막 user만 → 1,672토큰·첫 토큰 0.51초(캐시 히트).
    msgs = [m for m in all_msgs if m.get("role") == "user"][-1:] or all_msgs[-1:]
    ctx = context_message()
    if extra_system:
        # 데이터 경로는 프리필을 줄이려고 짧은 페르소나만 쓴다(속도 2~4배 차이).
        sys_msgs = [{"role": "system", "content": (
            "너는 한국어 컴패니언 비서다. 반말로 사실만 2~3문장으로 답한다. "
            "잡담·되묻기 금지.")}]
        sys_msgs.append({"role": "system", "content": (
            extra_system + "\n\n위 데이터만 근거로 한국어 4~6문장. "
            "숫자·사실은 그대로 옮기고, 데이터에 없는 내용은 절대 지어내지 않는다. "
            "가격·수치·날짜는 데이터에 적힌 값만 쓴다. "
            "검색 결과에 없는 배경지식은 '찾아보니'라고 말하지 말고 생략한다. "
            "출처 규칙(필수): 검색 결과를 근거로 답했으면 사이트 이름을 문장 안에 한 번 넣는다"
            "(예: 'Artificialanalysis에 따르면'). 대괄호·괄호·도메인 점(.)은 쓰지 않는다. "
            "출처를 지어내지 않는다. "
            "성적 표현·신체 묘사·추가 제안 금지.")})
    else:
        sys_msgs = [{"role": "system", "content": load_persona()}]
    if extra_system:
        # 데이터 턴에도 시계·날짜 앵커는 넣는다(짧은 답변 지시는 위 mini 페르소나에 이미 있음).
        tail = [{"role": "system", "content": _now_hint()}]
    else:
        tail = [{"role": "system", "content": STYLE_REMINDER + "\n" + _now_hint()}]
    payload = {
        "model": "gemma",
        # 순서가 곧 캐시다: 고정(SOUL) → user → 변동(ctx·리마인더)을 뒤로.
        # ctx(시각·최근 대화)를 user 앞에 두면 접두사가 매 턴 깨져 전량 재처리된다
        # (실측 2026-12-04: ctx 앞 → 2,459토큰/7.8초 · ctx 뒤 → 94토큰/0.4초).
        "messages": (sys_msgs
                     + msgs
                     + ([ctx] if ctx else [])
                     + tail),
        "stream": bool(body.get("stream", True)),
        "max_tokens": int(body.get("max_tokens") or (700 if extra_system else DIRECT_MAX_TOKENS)),
        "temperature": 0.5 if extra_system else 0.85,
        "top_p": 0.95,
        "rep_pen": 1.15,
        "rep_pen_range": 1024,
        "reasoning_effort": "none",
    }

    t0 = time.time()
    first = None
    chunks: list[bytes] = []
    text_filter = _StreamTextFilter()
    status = 0
    async with ClientSession(timeout=None) as cs:
        async with cs.post(DIRECT_URL, json=payload) as r:
            status = r.status
            out = web.StreamResponse(status=r.status, headers={
                "Content-Type": r.headers.get("Content-Type", "text/event-stream")})
            await out.prepare(request)
            try:
                async for chunk in r.content.iter_any():
                    if first is None:
                        first = time.time() - t0
                    chunks.append(chunk)
                    await out.write(text_filter.feed(chunk))
                tail_bytes = text_filter.flush()
                if tail_bytes:
                    await out.write(tail_bytes)
            except (ConnectionResetError, ClientConnectionResetError):
                # 음성 엔진이 새 발화로 SSE를 끊는 경우 — 기록은 계속한다.
                print("direct: client disconnected mid-stream", flush=True)

    # 기록은 스트림 종료(eof)보다 먼저 — eof 실패가 기록을 막지 않게 한다.
    if status == 200 and chunks:
        blob = b"".join(chunks).decode("utf-8", "replace")
        if "data:" in blob:
            text = "".join(_extract_delta(line) for line in blob.splitlines())
        else:
            try:
                text = ((json.loads(blob).get("choices") or [{}])[0]
                        .get("message", {}).get("content") or "")
            except (json.JSONDecodeError, AttributeError, IndexError):
                text = ""
        print(f"direct: ttft={first if first is None else round(first, 2)}s "
              f"total={round(time.time() - t0, 2)}s chars={len(text)}", flush=True)
        if text.strip():
            record_exchange(user_text, text)

    try:
        await out.write_eof()
    except (ConnectionResetError, ClientConnectionResetError):
        pass
    return out


# ── Vector(chipper) 전용 경로 ──────────────────────────────────────────────
# chipper 는 system 하나에 [웹UI 페르소나 + STT 주의 + 로봇 커맨드 지시 + 대화모드 NOTE] 를
# 직접 조립해 보낸다(2026-12-05 캡처, 3,182자). 브리지가 SOUL 로 갈아끼우면 태그 규칙이
# 사라져 표정·카메라(getImage)·자동 재청취(newVoiceRequest)가 같이 죽는다.
# 그래서 이 경로는 **system passthrough** 이고, 검색 결과만 system 뒤에 덧붙인다.
VECTOR_PATH = "/vector"
VECTOR_SEARCH_HEADER = (
    "[웹검색 결과 — 아래 내용만 근거로 답한다. 수치·날짜는 적힌 값만 쓰고 없는 내용은 지어내지 않는다. "
    "출처 규칙(필수): 검색 결과를 근거로 답했으면 사이트 이름을 문장 안에 한 번 넣는다(예: 'Mouser에 따르면'). "
    "대괄호·괄호·도메인 점(.)은 쓰지 않는다. "
    "애니메이션 태그 규칙(응답 맨 앞 1회, {{playAnimationWI||…}})은 그대로 지킨다.]\n"
)


async def vector_chat(request: web.Request, body: dict, raw: bytes) -> web.StreamResponse:
    """chipper 전용 LLM 경로 — 클라이언트 system 을 보존하고 검색만 덧붙인다."""
    msgs = [m for m in (body.get("messages") or []) if isinstance(m, dict)]
    user_text = ""
    for m in reversed(msgs):
        if m.get("role") == "user":
            user_text = str(m.get("content") or "").strip()
            break
    print(f"VECTOR-REQ path={request.path} n_msgs={len(msgs)} "
          f"roles={[m.get('role') for m in msgs][-4:]} user={user_text[:50]!r}", flush=True)

    if user_text and voice_direct.force_search(user_text):
        block = None
        try:
            data = await voice_direct.fetch_for(user_text, intent="search")
        except Exception as exc:
            print(f"vector-search err {type(exc).__name__}: {exc}", flush=True)
            data = None
        if data and data.get("ok"):
            block = VECTOR_SEARCH_HEADER + (data.get("block") or "")
            print(f"vector-search: ok src={data.get('source')} {data.get('ms')}ms", flush=True)
        elif data:
            block = ("[웹검색 실패 — '찾았다'고 말하지 말고 추측으로 수치를 만들지 마라. "
                     "\"지금 조회가 안 됐어, 잠시 뒤에 다시 물어봐줘\"라고만 짧게 말한다.]")
            print(f"vector-search: fail src={data.get('source')}", flush=True)
        if block:
            idx = next((i for i, m in enumerate(msgs) if m.get("role") == "system"), None)
            if idx is None:
                msgs.insert(0, {"role": "system", "content": block})
            else:
                msgs.insert(idx + 1, {"role": "system", "content": block})

    payload = dict(body)
    payload["messages"] = msgs
    up_path = request.path_qs
    if up_path.startswith(VECTOR_PATH):
        up_path = up_path[len(VECTOR_PATH):]
    url = "http://127.0.0.1:5001" + (up_path or "/v1/chat/completions")
    body_bytes = json.dumps(payload, ensure_ascii=False).encode() if msgs else (raw or None)
    headers = {k: v for k, v in request.headers.items()
               if k.lower() not in ("host", "content-length", "connection")}

    async with ClientSession(timeout=None) as cs:
        async with cs.request(request.method, url, headers=headers, data=body_bytes) as r:
            out = web.StreamResponse(status=r.status, headers={
                "Content-Type": r.headers.get("Content-Type", "application/json")})
            await out.prepare(request)
            async for chunk in r.content.iter_any():
                await out.write(chunk)   # {{…}} 태그 포함 원본 그대로 — chipper 가 파싱한다
            await out.write_eof()
    return out


async def forward(request: web.Request) -> web.StreamResponse:
    raw = await request.read()
    try:
        body = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        body = None

    # Vector(chipper) 전용 — system passthrough. 나머지 분기보다 먼저 가로챈다.
    if request.path.startswith(VECTOR_PATH):
        return await vector_chat(request, body if isinstance(body, dict) else {}, raw)

    user_text = ""
    sched_note = None
    if isinstance(body, dict):
        msgs = body.get("messages") or []
        for m in reversed(msgs):
            if isinstance(m, dict) and m.get("role") == "user":
                user_text = (m.get("content") or "").strip()
                break
        # 예약 요청은 코드로 확실히 처리한다(모델이 '예약한 척' 하는 것 방지)
        try:
            print(f"REQLOG path={request.path} n_msgs={len(msgs)} user={user_text[:60]!r}"
                  f" roles={[m.get('role') for m in msgs][-4:]}", flush=True)
        except Exception:
            pass
        if user_text:
            try:
                hit = voice_schedule.parse(user_text)
            except Exception:
                hit = None
            if hit:
                res = voice_schedule.create_job(hit["when"], hit["task"])
                add_reminder(hit["when"], hit["task"], res.get("job", ""))
                answer = _sched_answer(hit["when"], hit["task"],
                                       bool(res.get("ok")), res.get("err", ""))
                print(f"scheduled: ok={res.get('ok')} when={hit['when']} task={hit['task']}", flush=True)
                record_exchange(user_text, answer)
                if body.get("stream"):
                    return await _stream_fixed(request, answer)
                return web.json_response({
                    "id": "sched-fixed", "object": "chat.completion", "model": "michel-local",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                })
        # 시각·날짜·요일은 모델을 거치지 않고 즉답(대상 날짜를 브리지가 계산)
        if user_text and request.path.endswith("chat/completions") and _is_time_question(user_text):
            answer = _time_answer(user_text)
            print(f"time-fixed: {answer}", flush=True)
            record_exchange(user_text, answer)
            if body.get("stream"):
                return await _stream_fixed(request, answer)
            return web.json_response({
                "id": "time-fixed", "object": "chat.completion", "model": "michel-local",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })

        # 음악 명령은 곡 선택·재생 지시까지 코드가 처리한다(LLM 미경유)
        if user_text and request.path.endswith("chat/completions"):
            # 의도·곡 지목은 마지막 발화 한 줄로만 판정한다(누적된 옛 발화가 음악 명령으로 오인되지 않게)
            last = _last_utterance(user_text)
            action = music_intent(last)
            if action:
                answer = await music_chat(action, last, _device_of(request))
                record_exchange(user_text, answer)
                if body.get("stream"):
                    return await _stream_fixed(request, answer)
                return web.json_response({
                    "id": "music-fixed", "object": "chat.completion",
                    "model": "michel-local",
                    "choices": [{"index": 0,
                                 "message": {"role": "assistant", "content": answer},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0,
                              "total_tokens": 0},
                })

        # 의도 판정: ① 정규식(0ms) ② 못 잡았고 데이터 질문처럼 보이면 12B 분류기(0.6초)
        # 툴콜 방식은 실측에서 더 나빴다(날씨 발화 2/4가 도구를 안 부름) — 2026-11-11 비교 참고.
        if (user_text and request.path.endswith("chat/completions")):
            # 무조건 검색 규칙(운영자 2026-12-05): '검색·인터넷·조사…' 가 있으면 판정을 건너뛴다.
            # 날씨·환율만 서버 API 예외(더 정확) — 확정.
            force = (voice_direct.force_search(user_text)
                     and not _WEATHER_Q.search(user_text)
                     and not voice_direct._RATE_RE.search(user_text))
            if force:
                hit = ("search", user_text)
                print(f"force-search: {user_text[:40]!r}", flush=True)
            else:
                hit = voice_direct.detect(user_text)
            if hit is None and _looks_like_data_q(user_text):
                hit = await classify_intent(user_text)
                if hit:
                    print(f"classify: intent={hit[0]} arg={hit[1][:40]!r}", flush=True)
            if hit is None:
                # 실시간 데이터가 필요 없는 발화 → koboldcpp 직결(빠름)
                return await direct_chat(request, body, user_text)

            # 데이터는 코드가 가져오고, 문장만 모델이 쓴다 → 툴콜 실패·지연 문제 제거.
            data = await voice_direct.fetch_for(user_text, intent=hit[0], arg=hit[1])
            if data is not None:
                print(f"direct-data: intent={data['intent']} ok={data['ok']} "
                      f"{data['ms']}ms src={data['source']}", flush=True)
                block = data["block"] if data["ok"] else (
                    "지금은 그 정보를 가져오지 못했다. '찾았다'·'확인했다'고 절대 말하지 말고, "
                    "추측이나 기억으로 값·가격·수치를 만들지도 마라. "
                    "\"지금 조회가 안 됐어, 잠시 뒤에 다시 물어봐줘\"라고만 짧게 말한다. "
                    "검색·도구·권한이 없다는 말은 하지 마라(조회는 서버가 직접 하며 권한 문제가 아니다).")
                return await direct_chat(request, body, user_text,
                                         extra_system="[실시간 데이터] " + block)
            return await direct_chat(request, body, user_text)

        ctx = context_message()
        prefix = [ctx] if ctx else []
        if prefix and isinstance(msgs, list):
            body["messages"] = prefix + msgs
        raw = json.dumps(body, ensure_ascii=False).encode()

    headers = {k: v for k, v in request.headers.items()
               if k.lower() not in ("host", "content-length", "connection")}
    url = TARGET + request.path_qs.split("/v1", 1)[-1]

    chunks: list[bytes] = []
    status = 0
    async with ClientSession(timeout=None) as cs:
        async with cs.request(request.method, url, headers=headers, data=raw or None) as r:
            status = r.status
            out = web.StreamResponse(status=r.status, headers={
                "Content-Type": r.headers.get("Content-Type", "application/json")})
            await out.prepare(request)
            async for chunk in r.content.iter_any():
                chunks.append(chunk)
                await out.write(chunk)
            await out.write_eof()

    # 응답이 정상일 때만 기록
    if status == 200 and chunks:
        blob = b"".join(chunks).decode("utf-8", "replace")
        assistant_text = ""
        if "data:" in blob:                      # 스트리밍
            assistant_text = "".join(_extract_delta(l) for l in blob.splitlines())
        else:                                    # 일반 JSON
            try:
                assistant_text = ((json.loads(blob).get("choices") or [{}])[0]
                                  .get("message", {}).get("content") or "")
            except (json.JSONDecodeError, AttributeError, IndexError):
                assistant_text = ""
        if assistant_text.strip():
            record_exchange(user_text, assistant_text)
    return out


def _load_reminders() -> list[dict]:
    try:
        with open(REMINDERS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return []


def _save_reminders(items: list[dict]) -> None:
    try:
        with open(REMINDERS_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    except OSError as exc:
        print(f"reminders save failed: {exc}", flush=True)


def add_reminder(when, task: str, job: str = "") -> None:
    """음성으로 읽어줄 알림 큐에 넣는다(헤르메스 cron과 별개로 동작)."""
    items = _load_reminders()
    items.append({
        "id": uuid.uuid4().hex[:10],
        "when": when.strftime("%Y-%m-%dT%H:%M:%S"),
        "task": task,
        "job": job,
        "spoken": False,
    })
    _save_reminders(items[-50:])


def due_reminders(grace_s: int = 90) -> list[dict]:
    """예약 시각이 지난(최근 grace 이내) 미발화 알림."""
    now = time.time()
    out = []
    for r in _load_reminders():
        if r.get("spoken"):
            continue
        try:
            ts = time.mktime(time.strptime(r["when"], "%Y-%m-%dT%H:%M:%S"))
        except (KeyError, ValueError):
            continue
        if now >= ts and now - ts <= grace_s + 3600:
            out.append(r)
    return out


def ack_reminder(rid: str) -> int:
    items = _load_reminders()
    n = 0
    for r in items:
        if r.get("id") == rid and not r.get("spoken"):
            r["spoken"] = True
            n += 1
    _save_reminders(items)
    return n


async def reminders_due(_r: web.Request) -> web.Response:
    return web.json_response({"due": due_reminders()})


async def reminders_ack(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}
    rid = (body or {}).get("id", "")
    return web.json_response({"acked": ack_reminder(rid)})


async def models(_r: web.Request) -> web.Response:
    return web.json_response({"object": "list", "data": [{"id": "michel-local", "object": "model"}]})


# ---------- 이미지 처리 (OCR + 12B 비전) ----------
async def vision(request: web.Request) -> web.Response:
    """폰 PWA·3540 → 이미지(base64) + mode(translate|describe|search)."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "invalid json"}, status=400)
    img = (body.get("image") or "").strip()
    mode = (body.get("mode") or "translate").strip().lower()
    if not img:
        return web.json_response({"ok": False, "error": "image required"}, status=400)
    if mode not in ("translate", "describe", "search"):
        mode = "translate"
    t0 = time.time()
    res = await voice_vision.handle(img, mode)
    print(f"vision: mode={mode} ok={res.get('ok')} via={res.get('via', '-')} "
          f"ocr={res.get('ocr_ms', '-')}ms llm={res.get('llm_ms', '-')}ms "
          f"total={res.get('ms', round((time.time() - t0) * 1000))}ms", flush=True)
    # 사진 결과를 세션에 남긴다 — 다음 대화(음성·매트릭스)에서 "그 사진" 후속 질문이 가능해진다.
    answer = (res.get("answer") or "").strip()
    if res.get("ok") and answer:
        try:
            _label = {"translate": "번역", "describe": "설명", "search": "검색"}.get(mode, mode)
            # 대괄호·괄호는 _sanitize()가 걷어내므로 라벨을 괄호 없이 남긴다.
            n = record_exchange(f"사진 {_label}", answer)
            print(f"vision: recorded {n} rows (사진 {_label})", flush=True)
        except Exception as exc:      # 기록 실패가 사진 응답을 막지는 않는다
            print(f"vision: record failed {type(exc).__name__}: {exc}", flush=True)
    return web.json_response(res, status=200 if res.get("ok") else 502)


# ---------- 번역 (로컬 koboldcpp) ----------
_TR_SYS = {
    "zh": ("You are a translator. Translate the user's text into Simplified Chinese (简体中文). "
           "Reply with ONLY the Chinese translation. Never reply in English or Korean. "
           "No greetings, no explanations, no romanization, no quotes, no emoji."),
    "ko": ("You are a translator. Translate the user's text into Korean (한국어). "
           "Reply with ONLY the Korean translation. Never reply in English or Chinese. "
           "No greetings, no explanations, no romanization, no quotes, no emoji."),
    "en": ("You are a translator. Translate the user's text into natural English. "
           "Reply with ONLY the English translation. Never reply in Korean or Chinese. "
           "No greetings, no explanations, no quotes, no emoji."),
}
_SCRIPT = {"zh": re.compile(r"[\u4e00-\u9fff]"),
           "ko": re.compile(r"[\uac00-\ud7a3]"),
           "en": re.compile(r"[A-Za-z]")}


def _clean_translation(raw: str, target: str) -> str:
    """페르소나 라벨·잡담·이모지를 걷어내고 번역문 한 줄만 남긴다."""
    raw = re.sub(r"^\s*\[[^\]]{1,24}\]\s*", "", (raw or "").strip())
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    if not lines:
        return ""
    rx = _SCRIPT.get(target)
    if rx is None:
        best = lines[0]
    else:
        best = max(lines, key=lambda l: len(rx.findall(l)))
    best = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", best).strip(' "\'')
    return best


async def translate(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}
    text = (body.get("text") or "").strip()
    target = (body.get("target") or "zh").strip().lower()
    if target not in _TR_SYS:
        return web.json_response({"error": f"unsupported target: {target}"}, status=400)
    if not text:
        return web.json_response({"translation": "", "target": target})
    payload = {
        "messages": [{"role": "system", "content": _TR_SYS[target]},
                     {"role": "user", "content": text}],
        "stream": False, "temperature": 0.2, "max_tokens": 240,
    }
    t0 = time.time()
    try:
        async with ClientSession() as sess:
            async with sess.post(TRANSLATE_URL, json=payload,
                                 timeout=__import__("aiohttp").ClientTimeout(total=30)) as r:
                data = await r.json(content_type=None)
        raw = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except Exception as exc:
        return web.json_response({"error": f"translate failed: {exc}"[:200]}, status=502)
    out = _clean_translation(raw, target)
    return web.json_response({"translation": out, "target": target,
                              "ms": round((time.time() - t0) * 1000)})


# ── 음악 ─────────────────────────────────────────────────────────────────────
# 선택 로직은 music_lib.pick() 한 곳에 둔다(시간대·날씨·요청 키워드·최근 재생 회피).
# 재생은 클라이언트가 한다 — 폰은 <audio>, 3540 앱은 받은 URL 을 로컬 재생.
_NOW_MUSIC: dict = {"id": 0, "title": "", "artist": "", "mood": "", "started": 0.0,
                    "playing": False}


_MUSIC_WX = {"ts": 0.0, "data": None}      # 음악 선택용 날씨 캐시(10분)
_MUSIC_WX_TTL = 600.0


async def _music_weather() -> dict | None:
    """날씨 블록(실패하면 None). 음악 선택 힌트로만 쓴다.

    캐시하는 이유: Funnel 경유(해외 왕복)에서 날씨 조회가 곡 선택을 6~7초 지연시켰다.
    무드 힌트일 뿐이므로 10분 캐시 + 짧은 타임아웃으로 체감 지연을 없앤다.
    """
    now = time.time()
    if now - _MUSIC_WX["ts"] < _MUSIC_WX_TTL:
        return _MUSIC_WX["data"]
    try:
        data = await asyncio.wait_for(
            voice_direct.fetch_for("날씨", intent="weather", arg="지역"), timeout=2.0)
        _MUSIC_WX.update({"ts": now, "data": data})
        return data
    except Exception as exc:                     # noqa: BLE001 — 힌트 실패는 치명적이지 않다
        print(f"music weather skipped: {type(exc).__name__}", flush=True)
        _MUSIC_WX.update({"ts": now, "data": None})   # 실패도 캐시(연속 재시도 방지)
        return None


# 음성 명령으로 고른 곡은 '비서가 말을 마친 뒤' 시작해야 두 소리가 겹치지 않는다.
# 발화는 각 기기의 로컬 TTS(폰 speechSynthesis / 3540 Qwen3-TTS)가 만들므로 브리지는 종료 시각을
# 알 수 없다 → 대사 길이로 예상 발화 시간을 추정해 play_at(절대 epoch)으로 내려준다.
# 폰은 자기 발화가 더 일찍 끝나면 그때 시작하고, 3540은 이 시각을 그대로 따른다.
# lead=1.3: 3540 엔진 로그 실측 first_audio=889~1811ms. rate=5.4: 실측 역산 5.56음절/초
# (12초 상한에 걸려 꼬리 문구에서 음악이 시작된 사고 → 상한을 20초로 풀었다.
#  상한이 다시 발화를 자르면 증상은 "대사 끝부분에서 음악이 겹친다"로 나타난다.)
_MUSIC_HOLD = {"lead": 1.3, "rate": 5.4, "min": 2.5, "max": 20.0}


def _speech_seconds(text: str) -> float:
    """한국어 TTS 예상 발화 시간(초) — 음절수/5.0 + 여유 1.5초, 2.5~11초로 자른다."""
    clean = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", text or "")
    n = len(re.sub(r"\s+", "", clean))
    c = _MUSIC_HOLD
    return round(max(c["min"], min(c["max"], c["lead"] + n / c["rate"])), 2)


def _music_payload(track: dict, playing: bool = True, hold: float = 0.0) -> dict:
    start = time.time() + max(0.0, float(hold))
    _NOW_MUSIC.update({"id": track["id"], "title": track["title"],
                       "artist": track["artist"], "mood": track["mood"],
                       "started": start, "playing": playing, "play_at": start})
    # 폰이 요청하기 전에 48k 버전을 미리 만들어 둔다 → 곡 전환 시 변환 대기(≈2.5초) 제거
    try:
        asyncio.get_running_loop().create_task(_prewarm_low(track["id"]))
    except (RuntimeError, KeyError, TypeError):
        pass
    return {"ok": True, "id": track["id"], "title": track["title"],
            "artist": track["artist"], "genre": track.get("genre", ""),
            "mood": track["mood"], "bucket": track.get("bucket", ""),
            # StackChan 머리 춤용 — 실제 곡 BPM(오프라인 분석, music.db.bpm)을 우선 쓰고
            # 없으면 energy 로 근사한다(2026-12-11: 403곡 분석 완료, 중앙 125 BPM).
            "energy": track.get("energy") or 3,
            "bpm": track.get("bpm") or 0,
            "url": f"/music/stream/{track['id']}", "play_at": round(start, 3),
            "line": music_lib.line_for(track)}


def _device_of(request) -> str:
    """phone | desk | vector. 헤더 X-Device 우선, 없으면 UA·출발 IP.

    2026-12-03: Vector(chipper, Go)가 /music/play 를 부르면 IP 로는 3540(desk)과
    구분되지 않아, 3540 음성비서가 같은 곡을 같이 재생했다. chipper 의 기본
    User-Agent(Go-http-client)로 vector 를 식별한다.
    """
    d = (request.headers.get("X-Device") or request.query.get("device") or "").strip().lower()
    if d in ("phone", "desk", "vector", "stackchan"):
        return d
    ua = (request.headers.get("User-Agent") or "")
    if "Go-http-client" in ua:
        return "vector"
    ip = request.headers.get("X-Forwarded-For") or (request.remote or "")
    if "<LAPTOP3540>" in ip:
        return "desk"
    if ip in ("127.0.0.1", "::1", "<BC250>"):
        return "phone"          # 폰은 PWA 프록시(127.0.0.1)를 거친다
    return "desk"


_NOW_LOG: dict = {}          # device → 마지막 응답 요약(로그 스팸 방지)


async def _music_now_owner(request):
    """소유자가 아닌 기기에는 playing=false 로 응답 → 이전 기기는 스스로 멈춘다.

    응답에는 항상 device(요청한 기기)·owner(지금 곡의 주인)를 함께 실어,
    어느 쪽이 왜 멈췄는지 브라우저 콘솔·서버 로그만 보고 판정할 수 있게 한다.
    """
    resp = await music_now(request)
    dev = _device_of(request)
    owner = _NOW_MUSIC.get("owner") or ""
    give = bool(owner and owner != dev)
    try:
        data = json.loads(resp.body.decode("utf-8"))
    except Exception:
        return resp
    now = time.time()
    play_at = float(data.get("play_at") or 0.0)
    waiting = bool(play_at and now < play_at)
    data["device"] = dev
    data["owner"] = owner
    data["play_at"] = round(play_at, 3)
    data["wait"] = round(max(0.0, play_at - now), 1) if waiting else 0
    if give:
        data["playing"] = False
    elif waiting and dev == "desk":
        # 3540은 자기 발화 종료를 알 수 없다 → 서버가 준 시각(play_at)까지 기다린다.
        # 폰은 playing(의도)을 그대로 받아 자기 발화가 끝나는 순간 시작한다.
        data["playing"] = False
    key = (bool(data.get("playing")), owner, data.get("id"), dev, data["wait"])
    if _NOW_LOG.get(dev) != key:        # 상태가 바뀔 때만 한 줄 남긴다(폴링 2초)
        _NOW_LOG[dev] = key
        note = " → 남의 곡이라 정지 응답" if give else (
            f" → 발화 대기 {data['wait']}s" if (waiting and dev == "desk") else "")
        print(f"music now: dev={dev} owner={owner or '-'} playing={key[0]} id={key[2]}{note}",
              flush=True)
    return web.json_response(data)


async def music_play(request: web.Request) -> web.StreamResponse:
    _NOW_MUSIC["owner"] = _device_of(request)
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    query = str(body.get("query") or request.query.get("q") or "")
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
    if not track:
        return web.json_response({
            "ok": False, "reason": "empty",
            "line": "음악 폴더가 비어 있어. ~/음악에 곡을 넣고 색인하면 바로 골라줄게."})
    payload = _music_payload(track)
    print(f"music: play id={track['id']} {track['title']!r} mood={track['mood']} "
          f"bucket={track['bucket']} score={track['score']}", flush=True)
    return web.json_response(payload)


async def music_next(request: web.Request) -> web.StreamResponse:
    prev = int(_NOW_MUSIC.get("id") or 0)
    if prev:
        try:
            con = sqlite3.connect(music_lib.DB, timeout=10)
            con.execute("UPDATE tracks SET skip_count=skip_count+1 WHERE id=?", (prev,))
            con.commit()
            con.close()
        except sqlite3.Error:
            pass
    return await music_play(request)


async def music_stop(request: web.Request) -> web.StreamResponse:
    # 정지는 '완전 폐기' — id 를 비워야 폰/3540 이 멈춘 곡을 되살리지 않는다.
    _NOW_MUSIC["playing"] = False
    _NOW_MUSIC["id"] = 0
    _NOW_MUSIC["title"] = ""
    _NOW_MUSIC["artist"] = ""
    _NOW_MUSIC["mood"] = ""
    return web.json_response({"ok": True, "playing": False, "id": 0})


async def music_now(request: web.Request) -> web.StreamResponse:
    data = dict(_NOW_MUSIC)
    data["ok"] = bool(data.get("id"))
    data["elapsed"] = round(max(0.0, time.time() - data["started"]), 1) if data.get("started") else 0
    return web.json_response(data)


async def music_scan(request: web.Request) -> web.StreamResponse:
    loop = asyncio.get_running_loop()
    stats = await loop.run_in_executor(None, music_lib.scan, False)
    print(f"music: scan {stats}", flush=True)
    return web.json_response({"ok": True, **stats})


_LYRICS_CACHE: dict = {}


def _read_lrc_from_file(path) -> str:
    """파일 태그에서 LRC(타임스탬프 가사)를 읽는다.

    프레임 이름은 파일마다 다르다: mp3 원본은 `TXXX:LYRICS`, ffmpeg 로 m4a 를 변환한
    mp3 는 `TXXX:USLT`, m4a 는 `©lyr`. 이름 대신 **타임스탬프가 가장 많은 값**을 고른다.
    """
    import re as _re

    best_text = ""
    best_score = 0

    def consider(value) -> None:
        nonlocal best_text, best_score
        text = str(value)
        score = len(_re.findall(r"\[\d{1,3}:\d{2}", text))
        if score > best_score:
            best_text, best_score = text, score

    try:
        from mutagen.id3 import ID3
        tags = ID3(str(path))
        for key in tags.keys():
            ku = key.upper()
            if ku.startswith(("APIC", "PRIV")):
                continue
            if "LYRIC" in ku or "USLT" in ku:
                consider(tags[key])
    except Exception:
        pass

    if best_score == 0:
        try:
            from mutagen.mp4 import MP4
            mp4 = MP4(str(path))
            if mp4.tags:
                for key, val in mp4.tags.items():
                    if "lyr" in str(key).lower():
                        consider(val[0] if isinstance(val, list) else val)
        except Exception:
            pass

    return best_text if best_score > 0 else ""


async def music_lyrics(request: web.Request) -> web.StreamResponse:
    """곡 id 의 타임싱크 가사(LRC)를 돌려준다. StackChan 노래방 표시용.

    캐시는 (파일 mtime, LRC) 쌍으로 보관한다 — 태그를 고치면 다음 요청에서 바로 반영된다.
    """
    try:
        tid = int(request.match_info["id"])
    except (KeyError, ValueError):
        return web.json_response({"ok": False, "error": "bad id"}, status=400)

    def _load() -> tuple:
        try:
            con = music_lib.connect()
            row = con.execute("select path from tracks where id=?", (tid,)).fetchone()
            con.close()
        except Exception:
            return 0.0, ""
        if not row:
            return 0.0, ""
        path = music_lib.MUSIC_DIR / row[0]
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        cached = _LYRICS_CACHE.get(tid)
        if cached and cached[0] == mtime:
            return cached
        return mtime, _read_lrc_from_file(path)

    loop = asyncio.get_running_loop()
    mtime, lrc = await loop.run_in_executor(None, _load)
    _LYRICS_CACHE[tid] = (mtime, lrc)
    return web.json_response({"ok": bool(lrc), "id": tid, "lrc": lrc})


_LOW_DIR = pathlib.Path.home() / ".hermes" / "cache" / "music_low"
mimetypes.add_type("audio/mp4", ".m4a")   # <audio> 가 m4a 를 재생하려면 필요
mimetypes.add_type("audio/mp4", ".mp4")


async def _low_file(tid: int, path) -> "pathlib.Path | None":
    """폰 회선용 48k 모노 m4a 를 만들어 캐시한다(첫 1회만 변환, 이후 즉시).

    128k ADTS 실시간 변환은 초당 16KB 를 요구해 느린 회선(≈13KB/s)에서
    버퍼가 영원히 차지 않는다 → 48k 모노(초당 6KB)로 낮추고 파일로 캐시한다.
    """
    out = _LOW_DIR / f"{tid}.m4a"
    try:
        if out.is_file() and out.stat().st_size > 1024:
            return out
    except OSError:
        pass
    try:
        _LOW_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    tmp = _LOW_DIR / f"{tid}.tmp.m4a"
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(path),
            "-vn", "-ac", "1", "-c:a", "aac", "-b:a", "48k",
            "-movflags", "+faststart", "-f", "mp4", str(tmp),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await proc.wait()
    except Exception as exc:  # noqa: BLE001
        print(f"music low: ffmpeg fail {tid} {exc}", flush=True)
        return None
    if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 1024:
        try:
            tmp.replace(out)
            return out
        except OSError:
            return tmp if tmp.is_file() else None
    return None


async def _prewarm_low(tid) -> None:
    """곡이 선택되면 폰이 요청하기 전에 48k 버전을 미리 변환해 둔다(전환 지연 제거)."""
    try:
        tid = int(tid)
        con = sqlite3.connect(f"file:{music_lib.DB}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()
        finally:
            con.close()
        if not row:
            return
        path = music_lib.MUSIC_DIR / row[0]
        if path.is_file():
            await _low_file(tid, path)
    except Exception as exc:                     # noqa: BLE001 — 미리보기는 실패해도 무해
        print(f"music prewarm skip {tid} {type(exc).__name__}", flush=True)


async def music_stream(request: web.Request) -> web.StreamResponse:
    try:
        tid = int(request.match_info["id"])
    except (KeyError, ValueError):
        raise web.HTTPBadRequest(text="bad id")
    con = sqlite3.connect(f"file:{music_lib.DB}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()
    finally:
        con.close()
    if not row:
        raise web.HTTPNotFound(text="no track")
    path = music_lib.MUSIC_DIR / row[0]
    if not path.is_file():
        raise web.HTTPNotFound(text="file gone")
    quality = (request.query.get("q") or "").lower()
    if quality in ("low", "aac", "1"):
        low = await _low_file(tid, path)
        if low is not None:
            # FileResponse 가 Range 요청을 처리한다 → 폰이 즉시 시작하고 시킹도 된다.
            return web.FileResponse(low, headers={"Content-Type": "audio/mp4",
                                                 "Cache-Control": "no-store"})
        return await _music_transcode(request, path)
    # FileResponse 가 Range 요청을 그대로 처리한다(폰 <audio> 시킹에 필요).
    return web.FileResponse(path, headers={"Cache-Control": "no-store"})


async def _music_transcode(request: web.Request, path) -> web.StreamResponse:
    """원격(DERP 45KB/s) 대비 저비트레이트 AAC 스트림. 브라우저 <audio>가 그대로 받는다."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
        "-vn", "-c:a", "aac", "-b:a", "128k", "-f", "adts", "pipe:1",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    resp = web.StreamResponse(headers={"Content-Type": "audio/aac",
                                       "Cache-Control": "no-store"})
    await resp.prepare(request)
    try:
        assert proc.stdout is not None
        while True:
            chunk = await proc.stdout.read(16384)
            if not chunk:
                break
            await resp.write(chunk)
    except (ConnectionResetError, ClientConnectionResetError):
        pass
    finally:
        try:
            await resp.write_eof()
        except (ConnectionResetError, ClientConnectionResetError):
            pass
        if proc.returncode is None:
            proc.kill()
        await proc.wait()

async def music_stream_pcm(request: web.Request) -> web.StreamResponse:
    """Vector 스피커용: 16kHz mono s16le PCM 스트림.

    chipper(3540)가 이걸 읽어 Vector의 ExternalAudioStreamPlayback으로 밀어넣는다.
    ffmpeg가 곡을 16k mono로 다운샘플해 파이프로 흘린다.
    """
    try:
        tid = int(request.match_info["id"])
    except (KeyError, ValueError):
        raise web.HTTPBadRequest(text="bad id")
    con = sqlite3.connect(f"file:{music_lib.DB}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT path, title, artist FROM tracks WHERE id=?", (tid,)).fetchone()
    finally:
        con.close()
    if not row:
        raise web.HTTPNotFound(text="no track")
    path = music_lib.MUSIC_DIR / row[0]
    if not path.is_file():
        raise web.HTTPNotFound(text="file gone")

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
        "-vn", "-f", "s16le", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
        "pipe:1",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    title = row[1] or ""
    artist = row[2] or ""
    resp = web.StreamResponse(headers={
        "Content-Type": "audio/L16; rate=16000; channels=1",
        "X-Sample-Rate": "16000",
        "X-Sample-Format": "s16le",
        "X-Title": title.encode("utf-8", "replace").decode("latin-1", "replace"),
        "X-Artist": artist.encode("utf-8", "replace").decode("latin-1", "replace"),
        "Cache-Control": "no-store",
    })
    dev = _device_of(request)
    await resp.prepare(request)
    print(f"music pcm: id={tid} {title!r} streaming dev={dev}", flush=True)
    try:
        assert proc.stdout is not None
        while True:
            # 다른 기기가 가져갔거나 정지되면 스트림을 닫는다.
            # (chipper/로봇은 스트림이 끝나면 재생을 멈춘다 — 폴링하지 않으므로 서버가 끊어야 한다)
            if (_NOW_MUSIC.get("id") != tid
                    or not _NOW_MUSIC.get("playing", False)
                    or _NOW_MUSIC.get("owner") not in (dev, "vector")):
                print(f"music pcm: id={tid} 중단(소유자={_NOW_MUSIC.get('owner')} "
                      f"현재id={_NOW_MUSIC.get('id')} playing={_NOW_MUSIC.get('playing')})", flush=True)
                break
            chunk = await proc.stdout.read(8192)
            if not chunk:
                break
            await resp.write(chunk)
    except (ConnectionResetError, ClientConnectionResetError):
        pass
    finally:
        try:
            await resp.write_eof()
        except Exception:
            pass
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        print(f"music pcm: id={tid} done", flush=True)

    return resp


async def _box_startup(_app: web.Application) -> None:
    """2080ti 상태 캐시 리프레셔를 브리지 시작과 함께 띄운다(첫 요청이 SSH를 기다리지 않게)."""
    try:
        voice_direct.ensure_box_refresher()
        print("box cache refresher started (60s)", flush=True)
    except Exception as exc:
        print(f"box refresher start failed: {type(exc).__name__}: {exc}", flush=True)


def main() -> None:
    app = web.Application(client_max_size=64 * 1024 * 1024)
    app.on_startup.append(_box_startup)
    app.router.add_get("/v1/models", models)
    app.router.add_get("/reminders/due", reminders_due)
    app.router.add_post("/reminders/ack", reminders_ack)
    app.router.add_post("/translate", translate)
    app.router.add_post("/vision", vision)
    app.router.add_post("/music/play", music_play)
    app.router.add_post("/music/next", music_next)
    app.router.add_post("/music/stop", music_stop)
    app.router.add_post("/music/scan", music_scan)
    app.router.add_get("/music/now", _music_now_owner)
    app.router.add_get("/music/stream/{id}", music_stream)
    app.router.add_get("/music/lyrics/{id}", music_lyrics)
    app.router.add_get("/music/stream_pcm/{id}", music_stream_pcm)
    app.router.add_get("/translate/health", lambda _r: web.json_response({"ok": True, "engine": TRANSLATE_URL}))
    app.router.add_route("*", "/v1/{tail:.*}", forward)
    # Vector(chipper) 전용 — system passthrough 경로 (forward() 가 vector_chat 으로 분기)
    app.router.add_route("*", "/vector/{tail:.*}", forward)
    print(f"voice-matrix bridge: http://{LISTEN_HOST}:{LISTEN_PORT}/v1 -> {TARGET} "
          f"(matrix session={matrix_session_id()}, history={len(recent_history())})", flush=True)
    web.run_app(app, host=LISTEN_HOST, port=LISTEN_PORT, print=None)


if __name__ == "__main__":
    main()
