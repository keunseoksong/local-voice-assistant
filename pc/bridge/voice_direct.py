#!/usr/bin/env python3
"""음성비서용 직접 데이터 조회 — LLM/에이전트(Hermes) 경유 없이 브리지가 직접 API를 호출한다.

지원: 날씨(open-meteo, 16일 예보), 웹검색(Bing→Tavily), 환율(open.er-api.com)
설계 원칙:
  - 실패하면 예외를 올리지 않고 {"ok": False, "block": "..."} 을 돌려준다 (음성 응답이 끊기지 않게)
  - 모델에게는 사실 블록만 주고, 문장은 페르소나가 쓴다
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import os
import re
import time
import urllib.parse

from aiohttp import ClientSession

DEFAULT_CITY = "지역"
DEFAULT_LATLON = (33.3491, 120.1617)   # 지역(盐城)

WMO = {
    0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림",
    45: "안개", 48: "서리 안개",
    51: "약한 이슬비", 53: "이슬비", 55: "강한 이슬비",
    56: "어는 이슬비", 57: "강한 어는 이슬비",
    61: "약한 비", 63: "비", 65: "강한 비",
    66: "어는 비", 67: "강한 어는 비",
    71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈",
    80: "소나기", 81: "강한 소나기", 82: "매우 강한 소나기",
    85: "소낙눈", 86: "강한 소낙눈",
    95: "천둥번개", 96: "천둥번개+우박", 99: "강한 천둥번개+우박",
}

# --- 예보 소스 폴백 (중국망 실측 2026-11-13) --------------------------------
# api.open-meteo.com 은 이 네트워크에서 TCP가 막힌다(443·80 모두 SYN 무응답,
# DNS만 정상). 도시→좌표(geocoding) 호스트는 살아 있으므로 좌표는 open-meteo 로
# 얻고, 예보는 met.no(노르웨이 기상청, 키 불필요·좌표 기반·9~10일)로 내려받는다.
_MET_SYMBOL = {
    "clearsky": "맑음", "fair": "대체로 맑음", "partlycloudy": "구름 조금",
    "cloudy": "흐림", "fog": "안개",
    "lightrain": "약한 비", "rain": "비", "heavyrain": "강한 비",
    "lightrainshowers": "약한 소나기", "rainshowers": "소나기",
    "heavyrainshowers": "강한 소나기",
    "lightsleet": "약한 진눈깨비", "sleet": "진눈깨비", "heavysleet": "강한 진눈깨비",
    "lightsnow": "약한 눈", "snow": "눈", "heavysnow": "강한 눈",
    "lightsnowshowers": "약한 소낙눈", "snowshowers": "소낙눈",
    "heavysnowshowers": "강한 소낙눈",
    "rainandthunder": "비+천둥번개", "heavyrainandthunder": "강한 비+천둥번개",
    "sleetandthunder": "진눈깨비+천둥번개", "snowandthunder": "눈+천둥번개",
}
_MET_UA = "hermes-voice/1.0 (personal local assistant)"
_SRC_DOWN: dict = {}                 # 소스별 회로차단 만료 시각
_SRC_BREAK = 600.0                   # 한 번 죽은 소스는 10분간 건너뛴다

# 시간대 구분 — 자전거 출근(아침)·한낮·퇴근(저녁) 판단에 쓰는 3구간.
_SLOT_DEFS = (("아침", 6, 9), ("낮", 10, 17), ("저녁", 18, 22))


def _add_slot(store: dict, hour: int, t: float) -> None:
    """한 시각의 기온을 해당 구간의 (최저, 최고)에 반영한다."""
    for name, a, b in _SLOT_DEFS:
        if a <= hour <= b:
            cur = store.get(name)
            store[name] = (t, t) if cur is None else (min(cur[0], t), max(cur[1], t))
            return


def _slot_text(slots) -> str:
    """{'아침': (lo,hi), ...} → '(아침 12~13° 낮 16~18° 저녁 14~15°)'."""
    if not isinstance(slots, dict) or not slots:
        return ""
    parts = []
    for name, _a, _b in _SLOT_DEFS:
        v = slots.get(name)
        if not v:
            continue
        lo, hi = int(round(v[0])), int(round(v[1]))
        parts.append(f"{name} {lo}°" if lo == hi else f"{name} {lo}~{hi}°")
    return "(" + " ".join(parts) + ")" if parts else ""


def _slots_from_openmeteo(d: dict) -> None:
    """open-meteo hourly → daily['_slots'] (met.no 정규화와 같은 모양)."""
    h = d.get("hourly") or {}
    times = h.get("time") or []
    temps = h.get("temperature_2m") or []
    days = ((d.get("daily") or {}).get("time") or [])
    out: list = [{} for _ in days]
    idx = {str(x): i for i, x in enumerate(days)}
    for ts, t in zip(times, temps):
        if t is None or len(str(ts)) < 13:
            continue
        i = idx.get(str(ts)[:10])
        if i is None:
            continue
        try:
            hour = int(str(ts)[11:13])
        except ValueError:
            continue
        _add_slot(out[i], hour, float(t))
    (d.get("daily") or {})["_slots"] = out


def _down(src: str) -> bool:
    return time.time() < _SRC_DOWN.get(src, 0.0)


def _mark_down(src: str) -> None:
    _SRC_DOWN[src] = time.time() + _SRC_BREAK


def _met_sky(code) -> str:
    c = str(code or "").split("_")[0]          # clearsky_day → clearsky
    return _MET_SYMBOL.get(c, "알 수 없음")


async def _forecast_met(lat: float, lon: float) -> dict:
    """met.no 예보를 open-meteo 와 같은 모양(dict)으로 정규화한다."""
    d = await _get_json("https://api.met.no/weatherapi/locationforecast/2.0/compact",
                        {"lat": round(float(lat), 4), "lon": round(float(lon), 4)},
                        timeout=12, headers={"User-Agent": _MET_UA})
    ts = ((d.get("properties") or {}).get("timeseries") or [])
    if not ts:
        raise RuntimeError("met.no 응답 비어 있음")
    agg: dict = {}
    for p in ts:
        stamp = str(p.get("time") or "")
        if len(stamp) < 10:
            continue
        try:                                   # UTC → 로컬 날짜(Asia/Shanghai)
            local = _dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
        except ValueError:
            continue
        day = local.strftime("%Y-%m-%d")
        slot = p.get("data") or {}
        inst = (slot.get("instant") or {}).get("details") or {}
        t = inst.get("air_temperature")
        if t is None:
            continue
        a = agg.setdefault(day, {"tmax": None, "tmin": None, "sky": None,
                                 "sky_dist": 99, "pop": None, "pamt": 0.0,
                                 "slots": {}, "n": 0})
        a["tmax"] = t if a["tmax"] is None else max(a["tmax"], t)
        a["tmin"] = t if a["tmin"] is None else min(a["tmin"], t)
        a["n"] += 1
        _add_slot(a["slots"], local.hour, t)
        p1 = ((slot.get("next_1_hours") or {}).get("details") or {}).get("precipitation_amount")
        if p1 is not None:                     # 확률 필드가 없는 대신 시간당 강수량을 더해 mm 로 보여준다
            a["pamt"] += float(p1)
        n6 = slot.get("next_6_hours") or {}
        sym = ((n6.get("summary") or {}).get("symbol_code")
               or ((slot.get("next_1_hours") or {}).get("summary") or {}).get("symbol_code"))
        prob = (n6.get("details") or {}).get("probability_of_precipitation")
        if prob is not None:
            a["pop"] = prob if a["pop"] is None else max(a["pop"], prob)
        if sym:
            dist = abs(local.hour - 12)        # 낮 12시에 가장 가까운 지점을 그날 대표로
            if dist < a["sky_dist"]:
                a["sky"], a["sky_dist"] = sym, dist
    dates = [k for k in sorted(agg) if agg[k]["n"] >= 4]   # 자정 걸친 반쪽 날은 버린다
    if not dates:
        raise RuntimeError("met.no 날짜 집계 실패")
    first = (ts[0].get("data") or {})
    cur = (first.get("instant") or {}).get("details") or {}
    wind = cur.get("wind_speed")
    return {
        "current": {
            "temperature_2m": cur.get("air_temperature"),
            "apparent_temperature": None,
            "wind_speed_10m": round(float(wind) * 3.6, 1) if wind is not None else None,
            "_sky_ko": _met_sky(((first.get("next_1_hours") or {}).get("summary") or {})
                                .get("symbol_code")),
        },
        "daily": {
            "time": dates,
            "weather_code": [None for _ in dates],
            "_sky_ko": [_met_sky(agg[d]["sky"]) for d in dates],
            "temperature_2m_max": [round(agg[d]["tmax"], 1) for d in dates],
            "temperature_2m_min": [round(agg[d]["tmin"], 1) for d in dates],
            "precipitation_probability_max": [agg[d]["pop"] for d in dates],
            "precipitation_sum_mm": [round(agg[d]["pamt"], 1) for d in dates],
            "_slots": [dict(agg[d]["slots"]) for d in dates],
        },
    }



_SEARCH_STOP = re.compile(r"(검색해\s*줘|검색좀|검색|알아봐\s*줘|알아봐|찾아봐\s*줘|찾아봐|찾아\s*줘|찾아줘|뉴스|속보|좀|해줘|해\s*줘|최저가|최저\s*가격)")
_RATE_WORDS = {"달러": "USD", "위안": "CNY", "엔": "JPY", "유로": "EUR", "파운드": "GBP", "원": "KRW"}

# --- 의도 판정 어휘 -------------------------------------------------------
# 음성인식 결과는 말마다 표현이 바뀐다("비 와?", "우산 챙겨?", "내일 추울까?").
# 어간·조사까지 넣어 잡고, 못 잡으면 데이터 없이 모델이 답해버리므로 넓게 잡는 쪽이 낫다.
_WEATHER_RE = re.compile(
    r"날씨|기온|온도|예보|기상|일기"
    r"|덥|더워|더울|더운|추워|추울|추운|춥|쌀쌀|선선|포근"
    r"|비\s*[가와온올왔]|비와|비옴|비\s*오|비\s*왔|비\s*온"
    r"|눈\s*[이와온올]|눈와|눈옴|소나기|장마|태풍|폭우|폭설|우박|안개|서리"
    r"|바람|습도|미세먼지|황사|자외선|우산|겉옷|빨래"
    r"|맑|흐림|구름|결빙|빙판"
)
_RATE_RE = re.compile(r"환율|환전|달러|위안|엔화|엔\s*화|유로|파운드|원화")
_SEARCH_RE = re.compile(r"검색|검섹|검쌕|인터넷|웹\s*검색|구글|조사|알아봐|찾아봐|찾아줘|찾아\s*줘|뉴스|속보|시세|주가|증시|지수|최저가|최저\s*가격|가격|얼마인지|시가|타오바오|淘宝|쇼핑")
# 요구사항(2026-12-05): 발화에 이 단어가 있으면 의도 판정을 건너뛰고 무조건 웹검색.
# 실측 사고: 'qwen4에 대해서 인터넷을 조사해줘' → 사전에 '인터넷·조사'가 없어 detect()=None
# → 468자를 지어냈다. 날씨·환율만 서버 API 예외로 남긴다(더 정확).
FORCE_SEARCH_RE = re.compile(
    r"검색|검섹|검쌕|인터넷|웹\s*검색|구글|조사|최신\s*정보|알아봐|찾아봐")
# 날짜·군더더기 — 도시명에서 걷어낸다.
_TIME_RE = re.compile(
    r"오늘|내일|명일|모레|글피|이번|다음|담주|주말|주중|평일|낮|밤|아침|저녁|새벽|지금|현재"
    r"|[월화수목금토일]요일|\d{1,2}\s*일\s*(뒤|후)?")
_CITY_STOP = re.compile(
    r"(날씨|기온|온도|예보|기상|일기|더위|추위|미세먼지|황사|어때|어때요|어떻|알려\s*줘|알려줘|"
    r"검색|알아봐|찾아봐|비|눈|소나기|태풍|바람|습도|우산|겉옷|빨래|좀|는|은|이|가|을|를|요|"
    r"되나|될까|괜찮|어디|어떤)")
_DAY_WORDS = (("글피", 3), ("모레", 2), ("명일", 1), ("내일", 1), ("오늘", 0), ("금일", 0))
_WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")
# 도시 후보에서 걸러낼 서술어 꼬리("추울까", "챙겨야 해", "덥나") — 지명은 이렇게 끝나지 않는다.
_VERB_TAIL = re.compile(r"(까|나|해|돼|요|죠|네|다|지|야|어|와|데|래|면|서|든|음|함)$")


_GEO_CACHE: dict[str, tuple[str, float, float]] = {}
_HTML = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _clean(text: str, limit: int) -> str:
    t = _HTML.sub(" ", text or "")
    t = _WS.sub(" ", t).strip()
    return t[:limit]


def _tavily_key() -> str:
    key = os.environ.get("TAVILY_API_KEY", "")
    if key:
        return key
    for p in (os.path.expanduser("~/.hermes/scripts/secrets.env"),
              os.path.expanduser("~/.hermes/.env")):
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("TAVILY_API_KEY="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


async def _get_json(url: str, params: dict | None = None, timeout: int = 10,
                   headers: dict | None = None) -> dict:
    async with ClientSession(timeout=None) as cs:
        async with cs.get(url, params=params, timeout=timeout, headers=headers) as r:
            r.raise_for_status()
            return await r.json(content_type=None)


async def geocode(name: str) -> tuple[str, float, float]:
    """도시명 → (정식이름, lat, lon). 실패 시 지역 기본값. 성공 결과만 캐시한다.

    실패를 캐시하면 '부산'이 영원히 지역으로 굳는다(네트워크가 잠깐 느렸을 때 실제로 겪었다).
    """
    key = (name or "").strip() or DEFAULT_CITY
    if key in _GEO_CACHE:
        return _GEO_CACHE[key]
    for _ in range(2):
        try:
            d = await _get_json("https://geocoding-api.open-meteo.com/v1/search",
                                {"name": key, "count": 1, "language": "ko"}, timeout=15)
            hits = d.get("results") or []
            if hits:
                h = hits[0]
                out = ((h.get("name") or key), float(h["latitude"]), float(h["longitude"]))
                _GEO_CACHE[key] = out
                return out
            break
        except Exception:
            await asyncio.sleep(0.5)
    return (DEFAULT_CITY, DEFAULT_LATLON[0], DEFAULT_LATLON[1])


_FORECAST_CACHE: dict = {}
FORECAST_TTL = 600.0          # 같은 도시는 10분간 재사용 — 한 대화에서 반복 질문이 즉답된다


async def _forecast(lat: float, lon: float) -> tuple[dict, str]:
    """(예보 dict, 출처). open-meteo 가 막히면 met.no 로 내려간다 — 한 번 죽은 소스는 10분 건너뛴다."""
    key = (round(float(lat), 3), round(float(lon), 3))
    hit = _FORECAST_CACHE.get(key)
    if hit and time.time() - hit[0] < FORECAST_TTL:
        return hit[1], hit[2]
    err: Exception | None = None
    if not _down("open-meteo"):
        params = {
            "latitude": lat, "longitude": lon,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                     "precipitation_probability_max",
            "hourly": "temperature_2m",
            "timezone": "Asia/Shanghai", "forecast_days": 16,   # 주말·다음 주말까지 커버
        }
        try:
            d = await _get_json("https://api.open-meteo.com/v1/forecast", params, timeout=6)
            _slots_from_openmeteo(d)
            _FORECAST_CACHE[key] = (time.time(), d, "open-meteo")
            return d, "open-meteo"
        except Exception as e:              # 차단·타임아웃 → 다음 소스
            err = e
            _mark_down("open-meteo")
    if not _down("met.no"):
        try:
            d = await _forecast_met(lat, lon)
            _FORECAST_CACHE[key] = (time.time(), d, "met.no")
            return d, "met.no"
        except Exception as e:
            err = e
            _mark_down("met.no")
    raise err or RuntimeError("forecast failed")


def _weekend_pairs(dates: list[str]) -> list[list[int]]:
    """예보 날짜 목록에서 (토,일) 쌍의 인덱스를 가까운 순으로 모은다."""
    sats: list[int] = []
    for i, ds in enumerate(dates):
        try:
            d = _dt.date.fromisoformat(str(ds))
        except ValueError:
            continue
        if d.weekday() == 5:          # 토요일
            sats.append(i)
    pairs = []
    for i in sats:
        pair = [i] + ([i + 1] if i + 1 < len(dates) else [])
        pairs.append(pair)
    return pairs


def _pick_days(text: str, dates: list[str]) -> list[int]:
    """발화에서 원하는 날짜 인덱스를 고른다. 못 알아보면 [오늘, 내일]."""
    t = text or ""
    m = re.search(r"(\d{1,2})\s*일\s*(뒤|후|뒷날)", t)
    if m:
        return [int(m.group(1))]
    # 요일 지정("금요일 날씨") — 이번 주의 그 요일
    m = re.search(r"([월화수목금토일])요일", t)
    if m:
        want = _WEEKDAYS.index(m.group(1))
        for i, ds in enumerate(dates):
            try:
                if _dt.date.fromisoformat(str(ds)).weekday() == want:
                    return [i]
            except ValueError:
                continue
    if re.search(r"다음\s*주\s*말|담주\s*주\s*말|다음주말", t):
        pairs = _weekend_pairs(dates)
        if len(pairs) >= 2:
            return pairs[1]
        if pairs:
            return pairs[0]
        return []
    if "주말" in t:
        pairs = _weekend_pairs(dates)
        return pairs[0] if pairs else []
    if re.search(r"다음\s*주|담주", t):
        return [7, 8, 9]
    if re.search(r"이번\s*주", t):
        return [0, 1, 2]
    for word, off in _DAY_WORDS:
        if word in t:
            return [off]
    return [0, 1]


_GEO_EN_CACHE: dict = {}

# 검색 폴백용 확정 표기. open-meteo 지오코딩은 '지역'을 영문으로 못 찾아 EMPTY 를 돌려주고,
# 그 상태로 한국어 지명을 검색하면 엉뚱한 도시(실측: 뉴욕·인디애나폴리스)가 자신 있게 온다.
# → 확실한 영문 지명이 없으면 검색하지 않고 실패로 답한다(틀린 도시 답변보다 낫다).
_CITY_EN = {
    "지역": "Yancheng", "부산": "Busan", "서울": "Seoul", "남경": "Nanjing",
    "난징": "Nanjing", "상해": "Shanghai", "상하이": "Shanghai", "북경": "Beijing",
    "베이징": "Beijing", "대구": "Daegu", "인천": "Incheon", "광주": "Gwangju",
    "대전": "Daejeon", "울산": "Ulsan", "수원": "Suwon", "제주": "Jeju",
    "청주": "Cheongju", "전주": "Jeonju", "창원": "Changwon", "포항": "Pohang",
    "양주": "Yangzhou", "남통": "Nantong", "항주": "Hangzhou", "소주": "Suzhou",
    "무석": "Wuxi", "상주": "Changzhou", "대련": "Dalian", "심양": "Shenyang",
    "광저우": "Guangzhou", "심천": "Shenzhen", "동경": "Tokyo", "도쿄": "Tokyo",
    "오사카": "Osaka", "삿포로": "Sapporo",
}


async def _city_en(name: str) -> str:
    """검색 폴백용 정식 영문 지명. 없으면 빈 문자열(→ 검색하지 않는다)."""
    key = (name or "").strip() or DEFAULT_CITY
    if key in _CITY_EN:
        return _CITY_EN[key]
    if key in _GEO_EN_CACHE:
        return _GEO_EN_CACHE[key]
    try:
        d = await _get_json("https://geocoding-api.open-meteo.com/v1/search",
                            {"name": key, "count": 1, "language": "en"}, timeout=8)
        hits = d.get("results") or []
        if hits:
            en = str(hits[0].get("name") or "")
            if en:
                _GEO_EN_CACHE[key] = en          # 성공만 캐시
                return en
    except Exception:
        pass
    return ""


async def _weather_via_search(shown_name: str, city: str, t0: float) -> dict | None:
    """구조화 API가 전부 죽었을 때만 쓰는 최후 폴백 — 영문 지명이 확정될 때만 검색한다."""
    en = await _city_en(city or shown_name)
    if not en:
        return None                       # 지명이 불확실하면 검색하지 않는다(도시 오탐 방지)
    try:
        r = await search(f"{en} weather forecast 10 day")
    except Exception:
        return None
    if not r or not r.get("ok"):
        return None
    return {"ok": True, "intent": "weather", "source": "search",
            "block": (f"{shown_name} 날씨 — 아래 검색 결과에서 실제로 확인되는 수치만 말하고, "
                      f"날짜나 기온이 불확실하면 불확실하다고 말한다. 지어내지 않는다.\n"
                      f"{r.get('block')}"),
            "ms": int((time.time() - t0) * 1000)}


async def weather(city: str | None, text: str = "") -> dict:
    t0 = time.time()
    city = (city or "").strip() or DEFAULT_CITY
    name, lat, lon = await geocode(city)
    src = "open-meteo"
    try:
        d, src = await _forecast(lat, lon)
        cur = d.get("current") or {}
        day = d.get("daily") or {}
        dates = [str(x) for x in (day.get("time") or [])]
        codes = day.get("weather_code") or []
        sky_ko = day.get("_sky_ko") or []
        tmax = day.get("temperature_2m_max") or []
        tmin = day.get("temperature_2m_min") or []
        pops = day.get("precipitation_probability_max") or []
        sums = day.get("precipitation_sum_mm") or []
        slots = day.get("_slots") or []
        sky = cur.get("_sky_ko") or WMO.get(int(cur.get("weather_code") or -1), "알 수 없음")
        feels = cur.get("apparent_temperature")
        wind = cur.get("wind_speed_10m")
        head = f"{name} 지금 {cur.get('temperature_2m')}°C"
        if feels is not None:
            head += f"(체감 {feels}°C)"
        head += f", {sky}"
        if wind is not None:
            head += f", 바람 {wind}km/h"
        head += "."
        picks = [i for i in _pick_days(text or city, dates) if 0 <= i < len(dates)]
        if not picks:
            return {"ok": False, "intent": "weather",
                    "block": f"요청한 날짜가 예보 범위({len(dates)}일) 밖이다. "
                             f"지어내지 말고 범위 밖이라고만 말한다.",
                    "ms": int((time.time() - t0) * 1000), "source": src}
        rows = []
        for i in picks:
            ds = dates[i]
            try:
                dd = _dt.date.fromisoformat(ds)
                label = f"{dd.month}/{dd.day}({_WEEKDAYS[dd.weekday()]})"
            except ValueError:
                label = ds
            if i < len(sky_ko) and sky_ko[i]:
                w = sky_ko[i]
            else:
                w = WMO.get(int(codes[i] or -1), "알 수 없음") if i < len(codes) else "알 수 없음"
            pop = pops[i] if i < len(pops) and pops[i] is not None else None
            mm = sums[i] if i < len(sums) and sums[i] is not None else None
            if pop is not None:
                tail = f" 강수확률 {pop}%"
            elif mm is not None:
                tail = f" 강수 {mm}mm"
            else:
                tail = ""
            rows.append(f"{label} {w} 최고 {tmax[i]}° 최저 {tmin[i]}°" + tail
                        + (" " + _slot_text(slots[i]) if i < len(slots) else ""))
        block = head + " " + " / ".join(rows)
        if "(" in block:                     # 시간대 값이 붙었으면 그걸 먼저 말하게 한다
            block += " (질문이 아침·낮·저녁을 지정하면 그 구간 기온을 먼저 말한다.)"
        return {"ok": True, "intent": "weather", "block": block, "days": picks,
                "ms": int((time.time() - t0) * 1000), "source": src}
    except Exception as e:
        fell = await _weather_via_search(name, city, t0)     # 3차: 검색
        if fell:
            return fell
        return {"ok": False, "intent": "weather", "block": f"날씨 조회 실패({type(e).__name__})",
                "ms": int((time.time() - t0) * 1000), "source": src}


_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _parse_bing(html: str, limit: int = 3) -> list[dict]:
    """cn.bing.com 결과 HTML → [{title,url,content}]"""
    items: list[dict] = []
    for m in re.finditer(r'<li class="b_algo".*?</li>', html or "", re.S):
        blk = m.group(0)
        t = re.search(r'<h2[^>]*>.*?<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        snip = re.search(r'<p[^>]*>(.*?)</p>', blk, re.S)
        title = _clean(t.group(2), 100) if t else ""
        if not title:
            continue
        items.append({"title": title,
                      "url": t.group(1) if t else "",
                      "content": _clean(snip.group(1), 220) if snip else ""})
        if len(items) >= limit:
            break
    return items


async def _bing(query: str, limit: int = 3) -> list[dict]:
    async with ClientSession(timeout=None) as cs:
        async with cs.get("https://cn.bing.com/search", params={"q": query},
                          headers={"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9,ko;q=0.8"},
                          timeout=15) as r:
            r.raise_for_status()
            html = await r.text()
    return _parse_bing(html, limit)


# 3차 폴백 — 헤드리스 크롬. cn.bing 은 한국어 질의에 중국어 결과를 물어오고, aiohttp 로
# www.bing.com 을 치면 봇 차단/JS 렌더 때문에 결과가 비어 온다. 이미 설치된 크로미움의
# --dump-dom 만 쓰면 playwright 없이 5초에 한국어 결과를 받는다(실측 2026-12-05).
CHROME_BIN = os.path.expanduser("~/.hermes/tools/chromium-1254/chrome-linux64/chrome")


async def _bing_headless(query: str, limit: int = 3, attempts: int = 2) -> list[dict]:
    """www.bing.com(setlang=ko) 을 헤드리스 크롬으로 받아 파싱 — 검색 3차 폴백.

    주의(실측 2026-12-05): `&mkt=ko-KR` 을 붙이면 한국어·중국어 쿼리에서 빈 DOM(40B)만
    돌아온다. setlang=ko 만 쓴다. 간헐적으로 빈 DOM 이 오므로 1회 재시도한다.
    """
    if not os.path.exists(CHROME_BIN):
        return []
    url = "https://www.bing.com/search?q=" + urllib.parse.quote_plus(query) + "&setlang=ko"
    for attempt in range(attempts):
        proc = await asyncio.create_subprocess_exec(
            CHROME_BIN, "--headless=new", "--disable-gpu", "--no-sandbox",
            "--disable-dev-shm-usage", "--virtual-time-budget=10000",
            "--user-agent=" + _UA, "--dump-dom", url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=25)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            return []
        items = _parse_bing((out or b"").decode("utf-8", "replace"), limit)
        if items:
            return items
        if attempt + 1 < attempts:
            await asyncio.sleep(1)
    return []


# --- 검색어 생성 (로컬 12B, 실측 0.7초) ------------------------------------
# 발화를 그대로 검색하면 중국 쇼핑몰이 안 나온다('stackchan 타오바오 최저가' → 공식몰만).
# 12B가 중국어 쿼리로 바꾸면 같은 Tavily에서 타오바오 가격이 나온다(실측 2026-11-29).
KOBOLD_URL = "http://127.0.0.1:5001/v1/chat/completions"
_QUERY_SYS = (
    "발화를 검색엔진 쿼리로 바꾼다. 쿼리 한 줄만 출력한다. 설명·따옴표·접두어 없이.\n"
    "규칙: 중국 쇼핑몰(타오바오·티몰·1688·짐잉) 상품이면 중국어로 쓴다. "
    "뉴스·일반 정보는 핵심 명사만 남긴다. 최신 정보면 연도를 붙인다."
)


async def make_query(text: str, hint: str = "") -> str:
    """발화 → 검색엔진 쿼리. 실패하면 hint(없으면 원문)를 그대로 쓴다."""
    src = (hint or text or "").strip()
    utter = (text or hint or "").strip()
    if not utter:
        return src
    today = _dt.date.today().isoformat()
    body = {"model": "gemma", "max_tokens": 40, "temperature": 0,
            "reasoning_effort": "none",
            "messages": [{"role": "system",
                          "content": f"{_QUERY_SYS}\n오늘은 {today} 이다. 최신 정보를 찾을 때는 이 날짜를 기준으로 연도를 쓴다."},
                         {"role": "user", "content": utter}]}
    try:
        async with ClientSession(timeout=None) as cs:
            async with cs.post(KOBOLD_URL, json=body, timeout=12) as r:
                d = await r.json(content_type=None)
        q = ((d["choices"][0]["message"] or {}).get("content") or "").strip()
        q = q.splitlines()[0].strip().strip("\"'`").strip()
        return q or src
    except Exception:
        return src


def _domain(url: str) -> str:
    """URL → 사이트 도메인 (www. 제거)."""
    host = urllib.parse.urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


_TLD = {"com", "net", "org", "ai", "io", "co", "kr", "dev", "app", "news", "tv", "me", "info"}


def _site_name(url: str) -> str:
    """URL → TTS 가 읽기 좋은 사이트 이름 (점·하이픈 제거).

    'cnx-software.com' → 'Cnx Software' / 'instagram.com' → 'Instagram'.
    도메인을 그대로 넣으면 로봇 TTS 가 점(.)에서 문장을 끊어 'cnx-software.' 'com이랑…'
    으로 읽는다(2026-12-05 실측). 브랜드 표기(Artificial Analysis)는 기계적으로 못 만들므로
    붙여쓴 이름 그대로 두고, 지시문이 '사이트 이름만 말한다'를 강제한다.
    """
    host = _domain(url)
    if not host:
        return ""
    parts = [p for p in host.split(".") if p]
    if len(parts) >= 2 and parts[-1] in _TLD:
        parts = parts[:-1]
    name = parts[-1] if len(parts) >= 2 and parts[0] in ("www", "m", "news", "blog") else (parts[0] if parts else "")
    return " ".join(w[:1].upper() + w[1:] for w in name.replace("-", " ").replace("_", " ").split())


def _fmt_item(i: int, it: dict) -> str:
    """검색 결과 한 줄 — 출처를 '사이트 이름'으로 붙인다(음성 답변이 읽기 좋게)."""
    site = _site_name(it.get("url") or "")
    tail = f" · 출처 {site}" if site else ""
    return f"{i}) {it.get('title', '')}{tail} — {it.get('content', '')}"


async def search(query: str) -> dict:
    t0 = time.time()
    q = _SEARCH_STOP.sub(" ", query or "").strip() or (query or "").strip()
    if not q:
        return {"ok": False, "intent": "search", "block": "검색어가 비어 있음", "ms": 0, "source": "tavily"}
    # 1) Tavily 우선 — cn.bing 은 한국어 질의(주가·시세)에 중국어 결과를 물어온다.
    key = _tavily_key()
    if key:
        try:
            async with ClientSession(timeout=None) as cs:
                async with cs.post("https://api.tavily.com/search",
                                   json={"api_key": key, "query": q, "max_results": 3,
                                         "search_depth": "basic", "include_answer": True},
                                   timeout=20) as r:
                    r.raise_for_status()
                    d = await r.json(content_type=None)
            items = d.get("results") or []
            answer = _clean(d.get("answer") or "", 300)
            if items:
                lines = []
                if answer:
                    lines.append(f"요약: {answer}")
                for i, it in enumerate(items[:3], 1):
                    title = _clean(it.get("title") or "", 80)
                    body = _clean(it.get("content") or "", 160)
                    site = _site_name(it.get("url") or "")
                    tail = f" · 출처 {site}" if site else ""
                    lines.append(f"{i}) {title}{tail} — {body}")
                return {"ok": True, "intent": "search", "block": f"'{q}' 검색 결과:\n" + "\n".join(lines),
                        "ms": int((time.time() - t0) * 1000), "source": "tavily"}
        except Exception:
            pass
    # 2) Bing(cn) 폴백 — 중국망에서 접근은 쉽지만 한국어 질의 품질이 낮다.
    try:
        items = await _bing(q)
        if items:
            lines = [_fmt_item(i, it) for i, it in enumerate(items[:3], 1)]
            return {"ok": True, "intent": "search", "block": f"'{q}' 검색 결과:\n" + "\n".join(lines),
                    "ms": int((time.time() - t0) * 1000), "source": "bing"}
    except Exception:
        pass          # 예전엔 여기서 즉시 실패를 반환해 3차 폴백을 못 탔다(2026-12-05 수정)
    # 3) 헤드리스 크롬(www.bing.com, setlang=ko) — 한국어 결과가 정확. 약 5초.
    try:
        items = await _bing_headless(q)
        if items:
            lines = [_fmt_item(i, it) for i, it in enumerate(items[:3], 1)]
            return {"ok": True, "intent": "search", "block": f"'{q}' 검색 결과:\n" + "\n".join(lines),
                    "ms": int((time.time() - t0) * 1000), "source": "bing-headless"}
    except Exception:
        pass
    return {"ok": False, "intent": "search", "block": "검색 결과 없음",
            "ms": int((time.time() - t0) * 1000), "source": "tavily"}


# --- 주가·지수 직접 조회 (네이버 금융, 실측 2026-11-29) --------------------
# 검색 스니펫은 낡은 값을 물어온다(삼성전자 178,500 vs 실제 179,500).
# 네이버 폴링 API는 종가·등락률을 그대로 준다: nv=현재가, cv=등락, cr=등락률, ms=CLOSE.
_STOCK_MAP = {
    "삼성전자": "005930", "SK하이닉스": "000660", "현대차": "005380", "기아": "000270",
    "LG에너지솔루션": "373220", "삼성바이오로직스": "207940", "삼성SDI": "006400",
    "LG화학": "051910", "포스코홀딩스": "005490", "현대모비스": "012330",
    "KB금융": "105560", "신한지주": "055550", "하나금융지주": "086790",
    "카카오": "035720", "네이버": "035420", "LG전자": "066570", "삼성물산": "028260",
    "두산에너빌리티": "034020", "한화에어로스페이스": "012450", "HD현대중공업": "329180",
    "크래프톤": "259960", "엔씨소프트": "036570", "넷마블": "251270", "하이브": "352820",
    "에코프로비엠": "247540", "에코프로": "086520", "알테오젠": "196170",
    "셀트리온": "068270", "한국전력": "015760", "SK텔레콤": "017670", "KT": "030200",
}
_INDEX_MAP = {"코스피": "KOSPI", "코스닥": "KOSDAQ"}


def _quote_targets(text: str) -> list[tuple[str, str, bool]]:
    """발화 → [(표시명, 쿼리키, 지수여부)]. 긴 이름부터 매칭해 'SK'/'SK하이닉스' 충돌을 막는다."""
    tl = (text or "").replace(" ", "").lower()
    hits: list[tuple[str, str, bool]] = []
    for name in sorted(_STOCK_MAP, key=len, reverse=True):
        low = name.lower()
        if low in tl:
            hits.append((name, f"SERVICE_ITEM:{_STOCK_MAP[name]}", False))
            tl = tl.replace(low, "")
            if len(hits) >= 3:
                break
    for name, code in _INDEX_MAP.items():
        if name in (text or ""):
            hits.append((name.upper(), f"SERVICE_INDEX:{code}", True))
    return hits[:3]


async def quote(text: str) -> dict | None:
    """주가·지수면 네이버 금융에서 직접 읽는다. 대상이 없으면 None(→ 검색 폴백)."""
    targets = _quote_targets(text)
    if not targets:
        return None
    t0 = time.time()
    parts: list[str] = []
    for name, key, is_index in targets:
        try:
            d = await _get_json("https://polling.finance.naver.com/api/realtime",
                                params={"query": key}, timeout=10)
            datas = ((d.get("result") or {}).get("areas") or [{}])[0].get("datas") or []
            if not datas:
                continue
            x = datas[0]
            nv = x.get("nv")
            if nv is None:
                continue
            cv = x.get("cv") or 0
            cr = x.get("cr") or 0
            sign = "▲" if cv > 0 else ("▼" if cv < 0 else "―")
            label = "종가" if x.get("ms") == "CLOSE" else "실시간"
            if is_index:
                parts.append(f"{name} {nv/100:,.2f} ({sign}{abs(cr):.2f}%, {label})")
            else:
                parts.append(f"{name} {nv:,}원 ({sign}{abs(cr):.2f}%, {label})")
        except Exception:
            continue
    if not parts:
        return None
    return {"ok": True, "intent": "quote", "block": "시세(네이버금융): " + " / ".join(parts),
            "ms": int((time.time() - t0) * 1000), "source": "naver"}


async def rate(text: str) -> dict:
    t0 = time.time()
    base = "USD"
    for word, code in _RATE_WORDS.items():
        if word in (text or ""):
            base = code
            break
    try:
        d = await _get_json(f"https://open.er-api.com/v6/latest/{base}", timeout=12)
        rates = d.get("rates") or {}
        want = [k for k in ("CNY", "KRW", "USD", "JPY", "EUR") if k in rates and k != base][:3]
        parts = [f"1 {base} = {rates[k]:,.2f} {k}" for k in want]
        block = "환율(" + d.get("time_last_update_utc", "")[:16] + "): " + ", ".join(parts)
        return {"ok": True, "intent": "rate", "block": block,
                "ms": int((time.time() - t0) * 1000), "source": "er-api"}
    except Exception as e:
        return {"ok": False, "intent": "rate", "block": f"환율 조회 실패({type(e).__name__})",
                "ms": int((time.time() - t0) * 1000), "source": "er-api"}


# --- 2080ti 박스 상태 (SSH 1콜 + 포트 직결) ---------------------------------
# 포트는 tailnet 직결로 본다 — Windows 원격 명령에 netstat|findstr 을 중첩하면 조용히 0줄이 온다(2026-11-29).
_BOX_STRONG = re.compile(r"2080|스트라타|strata|comfy|컴피|gpu|그래픽\s*카드|그래픽카드", re.I)
_BOX_DEVICE = re.compile(r"2080|스트라타|strata|폴리\s*strata|comfy|컴피|박스|gpu|그래픽\s*카드|그래픽카드", re.I)
_BOX_INTENT = re.compile(r"상태|확인|괜찮|돌아가|살아|켜져|꺼져|온도|여유|얼마나|어때|이상|정상")
_BOX_HOST = "<GPU2080>"
_BOX_USER = "song"
_BOX_KEY = os.path.expanduser("~/.ssh/id_ed25519_2080ti")
_BOX_PORTS = [(8080, "Strata"), (8095, "PolyStrata"), (8188, "ComfyUI")]


def box_hint(text: str) -> bool:
    """대상어(2080·스트라타·컴피…) AND 의도어(상태·온도·돌아가…) — 잡담을 삼키지 않게 결합으로 본다."""
    t = text or ""
    return bool(_BOX_DEVICE.search(t) and _BOX_INTENT.search(t))


async def _port_open(host: str, port: int, timeout: float = 0.6) -> bool:
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        w.close()
        try:
            await w.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False


async def _box_gpu() -> str:
    cmd = ("nvidia-smi --query-gpu=index,memory.used,memory.total,utilization.gpu,temperature.gpu "
           "--format=csv,noheader,nounits")
    try:
        proc = await asyncio.create_subprocess_exec(
            "ssh", "-i", _BOX_KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            f"{_BOX_USER}@{_BOX_HOST}", cmd,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _err = await asyncio.wait_for(proc.communicate(), 30)
        if proc.returncode != 0:
            return ""
        return out.decode("utf-8", "replace").strip()
    except Exception:
        return ""


async def box_status() -> dict:
    """2080ti GPU·엔진 상태. 실패하면 ok=False(브리지가 '지어내지 마라'로 처리)."""
    t0 = time.time()
    port_task = asyncio.gather(*[_port_open(_BOX_HOST, p) for p, _ in _BOX_PORTS])
    gpu_txt = await _box_gpu()                      # SSH 왕복 4.5~4.8초(고정 비용)
    try:
        flags = await asyncio.wait_for(port_task, 3)
    except Exception:
        flags = tuple(False for _ in _BOX_PORTS)
    if not gpu_txt:
        return {"ok": False, "intent": "box", "block": "2080ti 박스가 SSH에 응답하지 않는다",
                "ms": int((time.time() - t0) * 1000), "source": "ssh"}
    gpus: list[str] = []
    for line in gpu_txt.splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 5:
            continue
        idx, used, total, util, temp = parts[:5]
        gpus.append(f"GPU{idx} {used}/{total}MiB, 사용률 {util}%, {temp}℃")
    pins = [f"{name} {'열림' if f else '닫힘'}" for (p, name), f in zip(_BOX_PORTS, flags)]
    now = _dt.datetime.now().strftime("%H:%M")
    block = (f"2080ti 박스(조회 {now}): " + " / ".join(gpus) + " | 엔진 포트: " + ", ".join(pins))
    return {"ok": True, "intent": "box", "block": block,
            "ms": int((time.time() - t0) * 1000), "source": "ssh"}


# --- 캐시: SSH 왕복이 6~21초로 들쭉날쭉해 음성이 기다릴 수 없다 ---------------
# 브리지 startup 에서 리프레셔를 띄워 60초마다 갱신하고, 요청은 캐시를 읽는다(0.1초).
# block 에 '조회 HH:MM' 이 들어가므로 오래된 값이면 그 시각이 그대로 보인다.
_BOX_CACHE: dict = {"at": 0.0, "data": None}
_BOX_FRESH = 90.0       # 이보다 낡으면 요청 시 즉시 재조회(리프레셔가 죽었을 때의 안전망)
_BOX_REFRESH = 60.0
_box_task = None


async def _box_refresher() -> None:
    while True:
        try:
            d = await box_status()
            if d.get("ok"):
                _BOX_CACHE["data"] = d
                _BOX_CACHE["at"] = time.time()
        except Exception:
            pass
        await asyncio.sleep(_BOX_REFRESH)


def ensure_box_refresher() -> None:
    """브리지 startup 에서 1회 호출 — 이후 60초마다 캐시를 갱신한다."""
    global _box_task
    if _box_task is not None and not _box_task.done():
        return
    try:
        _box_task = asyncio.get_running_loop().create_task(_box_refresher())
    except RuntimeError:
        _box_task = None


async def box_cached() -> dict:
    ensure_box_refresher()
    age = time.time() - _BOX_CACHE["at"]
    if _BOX_CACHE["data"] is not None and age <= _BOX_FRESH:
        d = dict(_BOX_CACHE["data"])
        d["ms"] = int(age * 1000)
        return d
    d = await box_status()
    if d.get("ok"):
        _BOX_CACHE["data"] = d
        _BOX_CACHE["at"] = time.time()
    return d


def city_hint(text: str) -> str:
    """발화에서 '지명처럼 보이는' 첫 토큰. 없으면 빈 문자열(→ 기본 도시)."""
    s = re.sub(r"[\?？!~,.。]", " ", text or "")
    s = _CITY_STOP.sub(" ", s)
    s = _TIME_RE.sub(" ", s)
    for w in s.split():
        if 2 <= len(w) <= 8 and not _VERB_TAIL.search(w):
            return w
    return ""


def detect(text: str) -> tuple[str, str] | None:
    """발화 → (intent, 인자). 우선순위: 환율 > 날씨 > 검색.

    '주말 날씨 검색해줘'처럼 검색 동사가 붙어도 날씨를 먼저 본다 — 서버가 직접 조회하므로
    검색 결과보다 정확하다. 이 함수가 1차 판정이고, 여기서 못 잡으면 브리지가
    12B 분류기로 한 번 더 본다(0.6초). 판정을 두 정규식으로 이중화하지 않는다.
    """
    t = text or ""
    if _RATE_RE.search(t) and not _WEATHER_RE.search(t):
        return "rate", t
    # 강한 대상어(2080·GPU·Strata·ComfyUI)는 날씨보다 먼저 본다 — 'GPU 온도 어때'가 날씨로 새지 않게.
    if _BOX_STRONG.search(t) and _BOX_INTENT.search(t):
        return "box", ""
    if _WEATHER_RE.search(t):
        return "weather", city_hint(t)
    if box_hint(t):
        return "box", ""
    if _SEARCH_RE.search(t) or _quote_targets(t):
        return "search", t
    return None


def force_search(text: str) -> bool:
    """'무조건 검색' 트리거 — detect()·12B 분류기 판정을 건너뛰는 강제 조건.

    브리지(음성)와 셸 훅(Hermes 에이전트)이 같은 함수를 쓴다 — 판정 경로를 하나로 유지.
    """
    return bool(FORCE_SEARCH_RE.search(text or ""))


async def fetch_for(text: str, intent: str | None = None,
                    arg: str | None = None) -> dict | None:
    """발화 → 데이터 블록. intent 를 주면 그 의도로 바로 조회한다(브리지 LLM 분류기용)."""
    if intent:
        if intent == "weather":
            return await weather(arg or voice_direct_city(text), text)
        if intent == "search":
            return (await quote(text)) or await search(await make_query(text, arg))
        if intent == "box":
            return await box_cached()
        if intent == "rate":
            return await rate(text)
        return None
    hit = detect(text)
    if not hit:
        return None
    got, got_arg = hit
    if got == "weather":
        return await weather(got_arg, text)
    if got == "search":
        return (await quote(text)) or await search(await make_query(text, got_arg))
    if got == "box":
        return await box_cached()
    if got == "rate":
        return await rate(text)
    return None


def voice_direct_city(text: str) -> str:
    """분류기가 도시를 못 줬을 때 발화에서 지명 후보를 뽑는다."""
    return city_hint(text)


if __name__ == "__main__":  # 단독 점검용
    async def main() -> None:
        for t in ["내일 날씨 알려줘", "주말 날씨 어때?", "다음 주말 날씨", "모레 날씨",
                  "부산 주말 날씨", "BC-250 중고 시세 검색해줘"]:
            r = await fetch_for(t)
            print(f"[{t}] ->", json.dumps(r, ensure_ascii=False)[:320])
    import asyncio
    asyncio.run(main())
