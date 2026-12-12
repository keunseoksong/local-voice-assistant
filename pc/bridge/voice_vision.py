#!/usr/bin/env python3
"""이미지 처리 (OCR + 12B 비전) — 음성비서/폰 PWA 공용.

모드:
  translate : tesseract로 글자 추출 → 12B가 한국어 번역 (OCR 실패 시 12B 비전 직접)
  describe  : 12B 비전이 사진 설명
  search    : 12B가 핵심 키워드 추출 → Tavily 검색 → 12B가 요약

원칙:
  - 이미지는 디스크에 남기지 않는다(임시 파일은 즉시 삭제)
  - 번역·설명에는 페르소나를 쓰지 않는다(중립 톤)
  - 실패해도 예외 대신 {"ok": False, ...} 로 응답해 음성 흐름이 끊기지 않게 한다
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import tempfile
import time

from aiohttp import ClientSession, ClientTimeout

import voice_direct

KOBOLD = "http://127.0.0.1:5001/v1/chat/completions"
OCR_LANGS = "chi_sim+chi_tra+jpn+kor+eng"
SCRATCH = os.path.expanduser("~/.hermes/cache/scratch")

_TR_SYS = ("You are a translator. Translate the user's text into Korean (한국어). "
           "Reply with ONLY the Korean translation. No greetings, no explanations, no romanization.")
_OCR_FIX = ("Translate the text found in this image into Korean. "
            "First transcribe the original text, then the Korean translation. 2~4 lines max.")


def _strip_data_url(s: str) -> tuple[bytes, str]:
    """data:image/jpeg;base64,.... 또는 순수 base64 → (bytes, mime)"""
    mime = "image/jpeg"
    if s.startswith("data:"):
        head, _, b64 = s.partition(",")
        m = re.search(r"data:([^;]+)", head)
        if m:
            mime = m.group(1)
        s = b64
    return base64.b64decode(s), mime


async def ocr(img: bytes, langs: str = OCR_LANGS) -> dict:
    t0 = time.time()
    os.makedirs(SCRATCH, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="vis_", suffix=".png", dir=SCRATCH)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(img)
        proc = await asyncio.create_subprocess_exec(
            "tesseract", path, "stdout", "-l", langs, "--psm", "6",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=25)
        text = re.sub(r"\n{2,}", "\n", (out or b"").decode("utf-8", "replace")).strip()
        return {"text": text, "ms": round((time.time() - t0) * 1000)}
    except Exception as e:
        return {"text": "", "ms": round((time.time() - t0) * 1000), "error": type(e).__name__}
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


async def _llm(messages: list[dict], max_tokens: int = 300, temp: float = 0.2) -> tuple[str, int]:
    payload = {"model": "gemma", "messages": messages, "stream": False,
               "max_tokens": max_tokens, "temperature": temp,
               "rep_pen": 1.0, "reasoning_effort": "none"}
    t0 = time.time()
    async with ClientSession(timeout=ClientTimeout(total=180)) as cs:
        async with cs.post(KOBOLD, json=payload) as r:
            d = await r.json(content_type=None)
    txt = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return txt.strip(), round((time.time() - t0) * 1000)


def _vision_messages(b64: str, mime: str, prompt: str) -> list[dict]:
    return [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
    ]}]


async def _translate_long(text: str, limit: int = 4000) -> tuple[str, int]:
    """긴 OCR 텍스트를 문단 단위(≈1500자)로 나눠 번역한다.

    한 번에 400토큰으로 자르면 문장 중간에서 끊겼다(실측: 기사 스크린샷 번역이 미완).
    청크당 max_tokens 1200 + 문단 경계 유지 → 잘림 없이 이어붙인다.
    """
    text = (text or "")[:limit]
    chunks: list[str] = []
    cur = ""
    for ln in text.splitlines():
        if cur and len(cur) + len(ln) + 1 > 1500:
            chunks.append(cur)
            cur = ln
        else:
            cur += ("\n" if cur else "") + ln
    if cur.strip():
        chunks.append(cur)
    chunks = chunks[:4]  # 지나치게 긴 문서는 앞 4덩이까지만(응답 지연 상한)

    parts: list[str] = []
    total = 0
    for ch in chunks:
        try:
            txt, ms = await _llm([{"role": "system", "content": _TR_SYS},
                                  {"role": "user", "content": ch}],
                                 max_tokens=1200, temp=0.1)
        except Exception:
            continue
        total += ms or 0
        if txt.strip():
            parts.append(txt.strip())
    return "\n\n".join(parts), total


def _clean_ocr(text: str) -> str:
    """OCR 잡음(~, |, 단독 기호) 줄 제거 — 번역 프롬프트를 깨끗하게."""
    out = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        # 글자·숫자가 하나라도 있어야 의미 있는 줄
        if not re.search(r"[0-9A-Za-z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7a3]", s):
            continue
        out.append(re.sub(r"^[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7a3]+", "", s).strip())
    return "\n".join(x for x in out if x)


async def handle(image: str, mode: str = "translate", target: str = "ko") -> dict:
    """이미지(base64/data URL) + 모드 → 결과 dict."""
    t0 = time.time()
    try:
        raw, mime = _strip_data_url(image or "")
    except Exception as e:
        return {"ok": False, "error": f"bad image: {type(e).__name__}", "mode": mode}
    if len(raw) < 100:
        return {"ok": False, "error": "image too small", "mode": mode}
    b64 = base64.b64encode(raw).decode()

    mode = (mode or "translate").lower()
    out: dict = {"ok": True, "mode": mode, "bytes": len(raw)}

    try:
        if mode == "describe":
            txt, ms = await _llm(_vision_messages(b64, mime,
                "이 사진에 무엇이 보이는지 한국어로 2~3문장으로 설명해줘. 추측은 하지 말고 보이는 것만."))
            out.update(answer=txt, llm_ms=ms)

        elif mode == "search":
            # 12B 해석 없이: OCR 글자 → 그대로 검색엔진(Bing)에 질의
            o = await ocr(raw)
            out["ocr_ms"] = o["ms"]
            ocr_text = _clean_ocr(o.get("text", ""))
            out["ocr_text"] = ocr_text[:400]
            _letters = re.sub(r"[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7a3]", "", ocr_text)
            _good_lines = [ln for ln in ocr_text.splitlines()
                           if len(re.sub(r"[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7a3]", "", ln)) >= 3]
            if len(_letters) < 6 or not _good_lines:
                out.update(answer="이미지에 글자가 없어서 검색어를 못 만들었어. "
                                  "글자가 있는 사진(간판·메뉴·문서)으로 해줘.",
                           keyword="", keyword_src="none", ms=round((time.time() - t0) * 1000))
                return out
            kw = " ".join(ocr_text.splitlines()[:2])[:80]
            res = await voice_direct.search(kw)
            out["keyword"] = kw
            out["keyword_src"] = "ocr"
            out["sources"] = res.get("source")
            if res.get("ok"):
                # 결과를 그대로 전달(요약하지 않음)
                out.update(answer=res["block"])
            else:
                out.update(answer=f"'{kw}'로 검색했지만 결과를 못 받았어.")
            out["ms"] = round((time.time() - t0) * 1000)
            return out

        else:  # translate
            o = await ocr(raw)
            out["ocr_ms"] = o["ms"]
            text = _clean_ocr(o.get("text", ""))
            out["ocr_text"] = text[:1200]
            _letters = re.sub(r"[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7a3]", "", text)
            _good_lines = [ln for ln in text.splitlines()
                           if len(re.sub(r"[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7a3]", "", ln)) >= 3]
            if len(_letters) >= 6 and _good_lines:
                txt, ms = await _translate_long(text)
                out.update(answer=txt, llm_ms=ms, via="tesseract")
            else:
                # 글자가 없으면 억지 번역 대신 설명으로 폴백(사진·얼굴·풍경 등)
                txt, ms = await _llm(_vision_messages(b64, mime,
                    "이 사진에 무엇이 보이는지 한국어로 2~3문장으로 설명해줘. "
                    "보이는 것만 말하고 추측하지 마."), max_tokens=300, temp=0.2)
                out.update(answer="글자는 안 보여서 사진 설명으로 알려줄게. " + (txt or ""),
                           llm_ms=ms, via="describe-fallback")

        out["ms"] = round((time.time() - t0) * 1000)
        return out
    except Exception as e:
        return {"ok": False, "mode": mode, "error": f"{type(e).__name__}: {e}"[:200],
                "ms": round((time.time() - t0) * 1000)}


if __name__ == "__main__":  # 단독 점검: python3 voice_vision.py <이미지경로> [mode]
    import sys

    async def _main() -> None:
        path = sys.argv[1]
        mode = sys.argv[2] if len(sys.argv) > 2 else "translate"
        b64 = base64.b64encode(open(path, "rb").read()).decode()
        print(json.dumps(await handle(b64, mode), ensure_ascii=False, indent=2)[:2000])
    asyncio.run(_main())
