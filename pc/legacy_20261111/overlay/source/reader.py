# -*- coding: utf-8 -*-
"""문서 낭독기 백엔드 — 추출·문장분리·감정태깅·이어읽기·합성.

구조
  library/<slug>/source.<ext>  원본 사본
  library/<slug>/text.txt      추출 본문
  library/<slug>/script.json   문장별 instruct(감정 지시)
  library/<slug>/state.json    {"idx": 마지막 문장, "updated": ISO}
  library/<slug>/meta.json     제목·출처·문장 수·태깅 여부

엔진 TTS는 http://127.0.0.1:8776/speak (엔진이 올린 모델 재사용).
감정 태깅은 로컬 LLM(koboldcpp 등) → 실패해도 낭독은 계속된다.
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
import wave

_HERE = os.path.dirname(os.path.abspath(__file__))        # ...\overlay\source
ROOT = os.path.dirname(os.path.dirname(_HERE))            # ...\SpeechToSpeech (앱 루트)
LIB = os.path.join(ROOT, "library")

SPEAK_URL = "http://127.0.0.1:8776/speak"
TAG_URL_DEFAULT = "http://<GPU2080>:5001/v1/chat/completions"
TAG_MODEL_DEFAULT = "model"

SUPPORTED = (".txt", ".md", ".docx", ".pdf")
MAX_SENT = 220


# ---------------------------------------------------------------- 추출
def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


_VENDOR = os.path.join(ROOT, "overlay", "source", "_vendor")


def _venv_site() -> str:
    return os.path.join(ROOT, "overlay", ".venv", "Lib", "site-packages")


def _import_pypdf():
    """pypdf: 벤더(_vendor) → 앱 site-packages → 개발 venv 순으로 시도."""
    import sys

    for p in (_VENDOR, _venv_site()):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.append(p)
    from pypdf import PdfReader  # noqa: PLC0415

    return PdfReader


def _docx_text(path: str) -> str:
    """python-docx 없이 docx(zip+xml)에서 문단 텍스트를 뽑는다 — 표준 라이브러리만 사용."""
    import zipfile
    import xml.etree.ElementTree as ET

    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    out: list[str] = []
    with zipfile.ZipFile(path) as z:
        names = ["word/document.xml"] + [n for n in z.namelist()
                                         if n.startswith("word/header") or n.startswith("word/footer")]
        for name in names:
            if name not in z.namelist():
                continue
            try:
                root = ET.fromstring(z.read(name))
            except Exception:
                continue
            for para in root.iter(ns + "p"):
                txt = "".join(t.text or "" for t in para.iter(ns + "t")).strip()
                if txt:
                    out.append(txt)
    return "\n".join(out)


def extract_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".md"):
        return _decode_text(open(path, "rb").read())
    if ext == ".docx":
        try:
            return _docx_text(path)
        except Exception:
            import docx  # python-docx가 있으면 그쪽이 더 정확

            d = docx.Document(path)
            parts = [p.text for p in d.paragraphs]
            for t in d.tables:
                for row in t.rows:
                    parts.append(" | ".join(c.text.strip() for c in row.cells))
            return "\n".join(x for x in parts if x is not None)
    if ext == ".pdf":
        PdfReader = _import_pypdf()
        r = PdfReader(path)
        out = []
        for pg in r.pages:
            try:
                out.append(pg.extract_text() or "")
            except Exception:
                continue
        return "\n".join(out)
    raise ValueError(f"지원하지 않는 형식: {ext}")


# ---------------------------------------------------------------- 분리
_CLOSERS = "\"'”’」』)]}】》"
_LETTER = re.compile(r"[가-힣A-Za-z]")
_HANGUL = re.compile(r"[가-힣]")
_TERM = ".!?。！？…\"'”’」』)]}】》"


_TIGHT_TOKENS = set(
    # 조사·어미: 줄바꿈 직후에 한두 글자로 떨어지면 앞말에 붙는 것이 정상
    "의 은 는 이 가 을 를 에 로 와 과 도 만 께 서 며 고 나 면 자 다 요 죠 지 게 냐 니 워 어 아 야 랑 든"
    .split()
)


def _tight_head(s: str) -> bool:
    """다음 줄이 조사/어미로 시작하면 앞 단어에 붙인다('가문'+'의' → '가문의')."""
    tok = s.split(" ", 1)[0]
    return len(tok) <= 1 and tok in _TIGHT_TOKENS


def rejoin_paragraphs(text: str) -> str:
    """줄바꿈으로 끊긴 문장을 문단 단위로 되돌린다(형식 자동 판별).

    판별 순서
    1) 줄 길이가 거의 일정(중앙값 ≥ 최대값의 80%)하면 '고정 폭 줄바꿈'으로 본다.
       아니면 각 줄이 이미 문단인 파일이므로 **손대지 않는다**.
    2) 고정 폭일 때 이어붙이는 방식:
       - 다음 줄의 들여쓰기가 첫 줄보다 **많으면** 실제 띄어쓰기 경계 → 공백 1칸
       - 같으면 단어 중간에서 잘린 것 → 공백 없이 붙임
       - 들여쓰기 신호가 거의 없으면(전부 같은 들여쓰기) 길이 기준으로 판단
    3) 한글 양쪽이 아닌 경우(영문·숫자·기호)는 공백을 넣는다.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    rows: list[tuple[int, str]] = []
    for ln in text.splitlines():
        if not ln.strip():
            continue  # 빈 줄은 무시(하드랩 파일에는 줄마다 끼어 있기도 하다)
        rows.append((len(ln) - len(ln.lstrip(" ")), ln.strip()))
    if not rows:
        return text

    lens = sorted(len(s) for _, s in rows)
    med = lens[len(lens) // 2]
    p90 = lens[min(len(lens) - 1, int(len(lens) * 0.9))]
    if p90 <= 0 or med < p90 * 0.8:
        return text  # 고정 폭이 아님 → 줄바꿈을 그대로 문단으로 사용

    base_indent = min(ind for ind, _ in rows)
    indents = [ind for ind, _ in rows]
    extra_ratio = sum(1 for ind in indents if ind > base_indent) / max(1, len(indents))
    use_indent = 0.05 < extra_ratio < 0.95   # 편향되면 서식일 뿐이므로 무시

    out: list[str] = []
    buf = ""
    prev_len = 0
    width = med
    for ind, s in rows:
        if not buf:
            buf = s
        else:
            if use_indent:
                tight = ind <= base_indent
            else:
                tight = prev_len >= width - 2
            if _tight_head(s):
                tight = True   # 조사·어미로 시작 → 앞말에 붙인다
            if not (_HANGUL.match(buf[-1]) and _HANGUL.match(s[0])):
                tight = False
            buf = buf + ("" if tight else " ") + s
        prev_len = len(s)
        if buf and buf[-1] in _TERM:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return "\n".join(out)


def _is_junk(text: str) -> bool:
    """페이지 번호·구분선·기호만 있는 줄은 낭독에서 뺀다."""
    t = text.strip()
    if len(_LETTER.findall(t)) < 2:
        return True
    if re.fullmatch(r"[-=_*~#·.\s\d]+", t):
        return True
    return False


def _normalize_spaces(s: str) -> str:
    """연속 공백·전각공백·NBSP를 한 칸으로 줄인다(긴 침묵 방지)."""
    return re.sub(r"[ \t\u00a0\u3000]+", " ", s).strip()


def _split_line(line: str) -> list[str]:
    """문장 경계에서 자르되 닫는 따옴표/괄호는 앞 문장에 붙인다."""
    out: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        buf.append(ch)
        if ch in ".!?。！？…":
            j = i + 1
            while j < n and line[j] in _CLOSERS:
                buf.append(line[j])
                j += 1
            if j >= n or line[j].isspace():
                piece = "".join(buf).strip()
                if piece:
                    out.append(piece)
                buf = []
                i = j
                continue
            i = j
            continue
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def split_sentences(text: str) -> list[dict]:
    """문단 → 문장. [{i, p, text}] (i=문장번호, p=문단번호)"""
    out: list[dict] = []
    para_idx = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            para_idx += 1
            continue
        for c in _split_line(line):
            # 너무 긴 문장은 쉼표·가운뎃점에서 한 번 더 자른다
            while len(c) > MAX_SENT:
                cut = max(c.rfind(",", 0, MAX_SENT), c.rfind("·", 0, MAX_SENT),
                          c.rfind(";", 0, MAX_SENT), c.rfind(" ", 0, MAX_SENT))
                if cut < 40:
                    cut = MAX_SENT
                piece, c = c[:cut + 1].strip(), c[cut + 1:].strip()
                if piece:
                    out.append({"i": len(out), "p": para_idx, "text": piece})
            if c:
                out.append({"i": len(out), "p": para_idx, "text": c})
        para_idx += 1
    # 공백 정리 + 노이즈 제거 후 번호를 다시 매긴다
    cleaned: list[dict] = []
    for s in out:
        t = _normalize_spaces(s["text"])
        if t and not _is_junk(t):
            cleaned.append({"i": len(cleaned), "p": s["p"], "text": t})
    return cleaned


def resplit_document(slug: str) -> dict:
    """기존 문서를 최신 규칙으로 다시 자른다(원본 사본에서 다시 추출, 진행률은 비율 보존)."""
    d = os.path.join(LIB, slug)
    text = ""
    src = next((f for f in sorted(os.listdir(d)) if f.lower().startswith("source.")), None)
    if src:
        try:
            text = extract_text(os.path.join(d, src))
        except Exception:
            text = ""
    if not text.strip():
        text = open(os.path.join(d, "text.txt"), encoding="utf-8").read()
    text = rejoin_paragraphs(text)
    open(os.path.join(d, "text.txt"), "w", encoding="utf-8").write(text)
    sents = split_sentences(text)
    if not sents:
        return {"sentences": 0}

    meta = {}
    mp = os.path.join(d, "meta.json")
    if os.path.isfile(mp):
        try:
            meta = json.load(open(mp, encoding="utf-8"))
        except Exception:
            meta = {}
    old_total = max(1, int(meta.get("sentences") or 1))
    st = load_state(slug)
    ratio = min(1.0, max(0.0, float(st.get("idx") or 0) / old_total))
    new_idx = int(round(ratio * (len(sents) - 1)))

    script = {"sentences": [
        {"i": s["i"], "p": s["p"], "text": s["text"],
         "instruct": rule_instruct(s["text"])}
        for s in sents
    ]}
    json.dump(script, open(os.path.join(d, "script.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    meta.update({"sentences": len(sents), "chars": len(text), "tagged": True})
    json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    save_state(slug, new_idx)
    return {"sentences": len(sents), "idx": new_idx}


# ---------------------------------------------------------------- 감정 태깅
# 1) 규칙 기반(기본) — 즉시·오프라인. 문장부호·대사·길이로 낭독 지시를 만든다.
# 2) LLM(선택) — 로컬 원시 모델이 떠 있을 때만. 페르소나 프로필은 지시문을 무시하므로 쓰지 않는다.
TAG_SYS = (
    "너는 소설 낭독 감독이다. 주어진 문단을 어떻게 읽어야 하는지 한국어 지시문 하나로 답한다.\n"
    "규칙: ①20자 이내 ②감정·속도·음량만 ③따옴표·설명·번호 금지 ④본문을 절대 다시 쓰지 않는다.\n"
    "예: 차분하게 천천히 / 속삭이듯 낮게 / 격앙되어 빠르게 / 담담하게 보통 속도로"
)


def rule_instruct(paragraph: str) -> str:
    """문단 성격으로 낭독 지시를 정한다(결정적·즉시)."""
    t = (paragraph or "").strip()
    if not t:
        return "담담하게 보통 속도로"
    n = len(t)
    q = ("?" in t) or ("？" in t)
    ex = ("!" in t) or ("！" in t)
    ell = ("…" in t) or ("..." in t)
    dialog = any(c in t for c in '"“”「」『』')
    many_punct = sum(t.count(c) for c in "!?！？") >= 2

    if ex and many_punct:
        return "격앙되어 빠르고 크게"
    if ex:
        return "놀라서 크게 빠르게"
    if q and dialog:
        return "의문을 담아 낮게 천천히"
    if q:
        return "궁금한 듯 살짝 올려서"
    if ell:
        return "머뭇거리며 느리고 낮게"
    if dialog:
        return "대사처럼 또렷하게"
    if n >= 200:
        return "차분하게 보통 속도로"
    if n <= 30:
        return "짧고 단호하게"
    return "담담하게 천천히"


def _llm_instruct(paragraph: str, url: str, model: str, timeout: float = 20.0) -> str | None:
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": TAG_SYS},
            {"role": "user", "content": paragraph[:600]},
        ],
        "max_tokens": 60,
        "temperature": 0.4,
        "reasoning_effort": "none",
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        raw = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
        j = json.loads(raw)
        msg = j["choices"][0]["message"]
        txt = (msg.get("content") or msg.get("reasoning_content") or "").strip()
        txt = re.sub(r"^[\s\"'\[\(]+|[\s\"'\]\)]+$", "", txt)
        txt = txt.splitlines()[0].strip() if txt else ""
        # 검증: 짧고, 본문을 되풀이하지 않고, 페르소나 잡담이 아닌 것
        if not txt or len(txt) > 40:
            return None
        if any(bad in txt for bad in ("운영자", "비서", "어머", "네가", "너는")):
            return None
        return txt
    except Exception:
        return None


def tag_paragraphs(paras: dict[int, str], url: str | None = None,
                   model: str = TAG_MODEL_DEFAULT) -> dict[int, str | None]:
    """문단번호 -> 낭독 지시. LLM이 쓸 수 있으면 LLM, 아니면 규칙."""
    out: dict[int, str | None] = {}
    for p, text in paras.items():
        val = None
        if url:
            val = _llm_instruct(text, url, model)
        out[p] = val or rule_instruct(text)
    return out


# ---------------------------------------------------------------- 라이브러리
def _slug(title: str) -> str:
    base = re.sub(r"[^\w가-힣\- ]+", "", title).strip().replace(" ", "_")[:40] or "문서"
    stamp = f"{_dt.datetime.now():%Y-%m-%d_%H%M}"
    slug = f"{stamp}_{base}"
    n = 2
    while os.path.isdir(os.path.join(LIB, slug)):
        slug = f"{stamp}_{base}_{n}"
        n += 1
    return slug


def _ensure_lib() -> None:
    os.makedirs(LIB, exist_ok=True)


def add_document(path: str, tag: bool = True,
                 tag_url: str | None = None, tag_model: str = TAG_MODEL_DEFAULT) -> dict:
    """파일 → 라이브러리 등록 + 감정 태깅(기본 규칙 기반, 즉시). 등록된 문서 dict 반환."""
    _ensure_lib()
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED:
        raise ValueError(f"지원하지 않는 형식: {ext}")

    text = extract_text(path).strip()
    if not text:
        raise ValueError("본문을 추출하지 못했습니다(스캔 PDF면 OCR 필요)")
    text = rejoin_paragraphs(text).strip()

    title = os.path.splitext(os.path.basename(path))[0]
    slug = _slug(title)
    d = os.path.join(LIB, slug)
    os.makedirs(d, exist_ok=True)
    shutil.copy2(path, os.path.join(d, "source" + ext))
    open(os.path.join(d, "text.txt"), "w", encoding="utf-8").write(text)

    sents = split_sentences(text)
    paras: dict[int, str] = {}
    for s in sents:
        paras.setdefault(s["p"], "")
        if len(paras[s["p"]]) < 1200:
            paras[s["p"]] += s["text"] + " "

    tag_map: dict[int, str | None] = {p: None for p in paras}
    tagged = False
    if tag:
        try:
            tag_map = tag_paragraphs(paras, tag_url, tag_model)
            tagged = any(v for v in tag_map.values())
        except Exception:
            tagged = False

    script = {"sentences": [
        {"i": s["i"], "p": s["p"], "text": s["text"], "instruct": tag_map.get(s["p"])}
        for s in sents
    ]}
    json.dump(script, open(os.path.join(d, "script.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    save_state(slug, 0)

    meta = {
        "slug": slug, "title": title, "source": os.path.basename(path), "ext": ext,
        "chars": len(text), "sentences": len(sents), "tagged": tagged,
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    json.dump(meta, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    return meta


def list_documents() -> list[dict]:
    _ensure_lib()
    docs = []
    for name in sorted(os.listdir(LIB)):
        d = os.path.join(LIB, name)
        mp = os.path.join(d, "meta.json")
        if not os.path.isfile(mp):
            continue
        try:
            meta = json.load(open(mp, encoding="utf-8"))
        except Exception:
            continue
        st = load_state(name)
        total = max(1, int(meta.get("sentences") or 1))
        idx = min(int(st.get("idx") or 0), total - 1)
        meta["idx"] = idx
        meta["percent"] = int(round(idx / total * 100))
        meta["updated"] = st.get("updated")
        docs.append(meta)
    docs.sort(key=lambda m: m.get("updated") or m.get("created") or "", reverse=True)
    return docs


def load_script(slug: str) -> dict:
    p = os.path.join(LIB, slug, "script.json")
    return json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {"sentences": []}


def load_state(slug: str) -> dict:
    p = os.path.join(LIB, slug, "state.json")
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {"idx": 0}


def save_state(slug: str, idx: int) -> None:
    p = os.path.join(LIB, slug, "state.json")
    json.dump({"idx": int(idx), "updated": _dt.datetime.now().isoformat(timespec="seconds")},
              open(p, "w", encoding="utf-8"), ensure_ascii=False)


def remove_document(slug: str) -> None:
    """삭제 대신 trash 폴더로 이동."""
    src = os.path.join(LIB, slug)
    if not os.path.isdir(src):
        return
    dst_dir = os.path.join(LIB, "_trash")
    os.makedirs(dst_dir, exist_ok=True)
    shutil.move(src, os.path.join(dst_dir, slug + f"_{_dt.datetime.now():%H%M%S}"))


# ---------------------------------------------------------------- 합성
def speak(text: str, instruct: str | None = None, speaker: str = "sohee",
          language: str = "korean", timeout: float = 180.0) -> bytes:
    """엔진 /speak → WAV bytes."""
    body = json.dumps({"text": text, "instruct": instruct, "speaker": speaker,
                       "language": language}, ensure_ascii=False).encode()
    req = urllib.request.Request(SPEAK_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout).read()


def read_wav(data: bytes):
    """WAV bytes -> (float32 mono array, sample_rate)"""
    import numpy as np

    with wave.open(io.BytesIO(data), "rb") as w:
        sr = w.getframerate()
        n = w.getnframes()
        ch = w.getnchannels()
        raw = w.readframes(n)
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, sr


def apply_speed(wav_bytes: bytes, factor: float) -> bytes:
    """피치를 유지한 채 재생 속도를 바꾼다(sox tempo). 실패하면 원본을 돌려준다."""
    try:
        f = float(factor)
    except Exception:
        return wav_bytes
    if abs(f - 1.0) < 0.02:
        return wav_bytes
    f = max(0.6, min(2.2, f))

    sox = None
    for cand in (os.path.join(ROOT, "tools", "sox", "sox.exe"),
                 os.path.join(ROOT, "tools", "sox", "sox")):
        if os.path.isfile(cand):
            sox = cand
            break
    if sox is None:
        return wav_bytes

    d = os.path.join(ROOT, "logs")
    os.makedirs(d, exist_ok=True)
    tag = f"{os.getpid()}_{int(time.time()*1000)%100000}"
    src = os.path.join(d, f"_sp_{tag}_in.wav")
    dst = os.path.join(d, f"_sp_{tag}_out.wav")
    try:
        with open(src, "wb") as fh:
            fh.write(wav_bytes)
        flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW — 콘솔 깜박임 방지
        r = subprocess.run([sox, src, dst, "tempo", f"{f:.3f}"],
                           capture_output=True, timeout=60, creationflags=flags)
        if r.returncode == 0 and os.path.isfile(dst):
            return open(dst, "rb").read()
        return wav_bytes
    except Exception:
        return wav_bytes
    finally:
        for p in (src, dst):
            try:
                os.remove(p)
            except Exception:
                pass


def speak_ready() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8776/health", timeout=3) as r:
            return bool(json.loads(r.read().decode()).get("ok"))
    except Exception:
        return False


def wait_speak(seconds: float = 300.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < seconds:
        if speak_ready():
            return True
        time.sleep(2)
    return False


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False
