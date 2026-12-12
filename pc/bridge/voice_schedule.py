# -*- coding: utf-8 -*-
"""음성 예약(리마인더) 파서 — 다리에서 결정적으로 동작한다.

모델에게 "예약해줘"를 맡기면 예약한 척만 하고 실제로 만들지 않는 일이 있다(실측).
그래서 시간·할 일을 코드로 뽑아 `hermes cron create`로 확실히 만든다.
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess

HERMES_BIN = "/home/<USER>/.local/bin/hermes"
PROFILE_HOME = "/home/<USER>/.hermes/profiles/michel-local"

_HOUR_MIN = re.compile(r"(오전|오후|아침|점심|저녁|밤)?\s*(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?")
_MIN_SEC = re.compile(r"(\d{1,2})\s*분\s*(\d{1,2})\s*초\s*(?:뒤|후|이따|있다가)")
_MIN_LATER = re.compile(r"(\d{1,2}|한|두|세|네|다섯|반)\s*분\s*(?:뒤|후|이따|있다가)")
_HOUR_LATER = re.compile(r"(\d{1,2}|한|두|세|네|다섯|반)\s*시간\s*(?:뒤|후|이따|있다가)")

_KO_NUM = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "반": 0.5}


def _num(token: str) -> float:
    return float(_KO_NUM.get(token, 0)) if not token.isdigit() else float(token)
_SEC_LATER = re.compile(r"(\d{1,3})\s*초\s*(?:뒤|후)")
_TOMORROW = re.compile(r"내일|모레")
_CUE = re.compile(r"알려|알람|깨워|예약|리마인드|상기시|말해줘|알림")
_CLEAN = re.compile(
    r"(오전|오후|아침|점심|저녁|밤)?\s*\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?에?"
    r"|\d{1,2}\s*분\s*\d{1,2}\s*초\s*(?:뒤|후|이따|있다가)(?:에)?"
    r"|(\d{1,3}|한|두|세|네|다섯|반)\s*(?:분|시간|초)\s*(?:뒤|후|이따|있다가)(?:에)?"
    r"|내일|모레|오늘|좀|나한테|나에게|꼭|제발|"
    r"알려줘|알려\s*줘|알람|깨워줘|깨워\s*줘|예약해줘|예약|리마인드|상기시켜줘|상기시켜|"
    r"말해줘|말해\s*줘|해줘|해\s*줘|줘|라고|이라고|하게|하도록|"
    r"[,.!?~]",
    re.I,
)


def parse(text: str, now: dt.datetime | None = None) -> dict | None:
    """예약 의도면 {'when': datetime, 'task': str} 를 돌려준다."""
    if not text or not _CUE.search(text):
        return None
    now = now or dt.datetime.now()
    when: dt.datetime | None = None

    m = _MIN_SEC.search(text)
    if m:
        when = now + dt.timedelta(minutes=int(m.group(1)), seconds=int(m.group(2)))
    if when is None:
        m = _SEC_LATER.search(text)
        if m:
            when = now + dt.timedelta(seconds=int(m.group(1)))
    if when is None:
        m = _MIN_LATER.search(text)
        if m:
            when = now + dt.timedelta(minutes=_num(m.group(1)))
    if when is None:
        m = _HOUR_LATER.search(text)
        if m:
            when = now + dt.timedelta(hours=_num(m.group(1)))
    if when is None:
        m = _HOUR_MIN.search(text)
        if m:
            ampm, hh, mm = m.group(1) or "", int(m.group(2)), int(m.group(3) or 0)
            if ampm in ("오후", "저녁", "밤") and hh < 12:
                hh += 12
            if ampm in ("점심",) and hh < 12:
                hh += 12
            if ampm == "밤" and hh == 12:
                hh = 0 if now.hour < 12 else 12
            if hh > 23 or mm > 59:
                return None
            when = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if when <= now:
                when += dt.timedelta(days=1)

    if when is None:
        return None
    if _TOMORROW.search(text) and when.date() == now.date():
        when += dt.timedelta(days=1)

    task = _CLEAN.sub(" ", text)
    task = re.sub(r"\s{2,}", " ", task).strip(" ,.!?~")
    task = re.sub(r"^(에|에서|좀|그|저)\s+", "", task)      # 남은 조사·군더더기
    task = re.sub(r"(하|해|하고|해서|하기)$", "", task).strip()  # 서술 꼬리 제거
    if not task or len(task) < 2:
        task = "알림"
    return {"when": when, "task": task}


def create_job(when: dt.datetime, task: str, deliver: str = "bot-chat:michel-local") -> dict:
    """hermes cron create 로 실제 예약을 만든다. 결과를 사실대로 돌려준다."""
    iso = when.strftime("%Y-%m-%dT%H:%M:%S")
    prompt = (f"Notify the user briefly in Korean: '{task}'. One or two sentences, it is time now.")
    cmd = [HERMES_BIN, "cron", "create", iso, prompt,
           "--name", f"음성알림: {task[:20]}", "--deliver", deliver]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                           env={"HERMES_HOME": PROFILE_HOME, "PATH": "/usr/bin:/bin:/home/<USER>/.local/bin",
                                "HOME": "/home/<USER>"})
        ok = p.returncode == 0
        job_line = next((l.strip() for l in (p.stdout or "").splitlines() if "Created job" in l), "")
        return {"ok": ok, "iso": iso, "task": task, "job": job_line,
                "err": (p.stderr or "").strip()[-200:] if not ok else ""}
    except Exception as exc:
        return {"ok": False, "iso": iso, "task": task, "job": "", "err": str(exc)[:160]}
