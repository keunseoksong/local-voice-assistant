#!/usr/bin/env python3
"""음성 PWA 서버 (bc-250, 127.0.0.1:8790).

하는 일은 딱 두 가지다:
  1) 정적 화면(HTML/manifest/icon) 내놓기
  2) 폰이 보낸 글자를 기존 브리지(8778)의 OpenAI 호환 API로 넘겨주기 (SSE 그대로)

STT/TTS는 여기서 하지 않는다 — 폰이 자기 엔진으로 처리한다.
HTTPS는 테일스케일 serve(`/voice` → 127.0.0.1:8790)가 담당하므로
이 프로세스는 루프백에만 바인딩한다.
"""
from __future__ import annotations

import json
import os
import time
import asyncio
import struct

from aiohttp import web, ClientSession

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
HOST = "127.0.0.1"
PORT = 8790
BRIDGE = "http://<BC250>:8778"          # 기존 voice_matrix_bridge.py
CHAT_URL = BRIDGE + "/v1/chat/completions"
MODELS_URL = BRIDGE + "/v1/models"
MAX_TOKENS = 1200
# 음성 서버(2080ti GPU1) — 폰의 STT/TTS를 여기로 넘긴다
VOICE_STT = os.environ.get("MICHEL_VOICE_STT", "http://<GPU2080>:8792")
VOICE_TTS = os.environ.get("MICHEL_VOICE_TTS", "http://<GPU2080>:8791")


def _load_api_key() -> str:
    """브리지 뒤의 Hermes api_server가 요구하는 Bearer 키를 .env에서 읽는다.

    잡담 경로(koboldcpp 직결)는 키가 필요 없지만, 날씨·검색처럼 도구가 필요한 발화는
    브리지가 Hermes(8642)로 넘기므로 키가 없으면 401 gateway_auth_failed가 난다.
    키는 폰으로 내려보내지 않고 이 서버가 붙인다.
    """
    for path in ("/home/<USER>/.hermes/.env",
                 "/home/<USER>/.hermes/profiles/michel-local/.env"):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("API_SERVER_KEY="):
                        val = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if val:
                            return val
        except OSError:
            continue
    return ""


API_KEY = _load_api_key()

# --- 공개 노출(테일스케일 퍼널) 대비 토큰 인증 ---
TOKEN_FILE = os.path.join(HERE, "token.txt")


def _load_token() -> str:
    """API 토큰. 없으면 만들어 파일(600)로 둔다. 폰은 #k=<토큰>으로 한 번 열면 저장한다."""
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            tok = f.read().strip()
        if tok:
            return tok
    except OSError:
        pass
    import secrets
    tok = secrets.token_hex(24)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    os.chmod(TOKEN_FILE, 0o600)
    return tok


TOKEN = _load_token()
_RATE: dict[str, list[float]] = {}
RATE_LIMIT = 600          # 창(10분)당 요청 수 — 턴당 로그 5~6건 + chat 1건이라 넉넉히 둔다
RATE_WINDOW = 600.0
# 진단 로그는 제한에 넣지 않는다(대화 한 턴에 5~6건이 붙어 정작 chat 이 막히는 일이 있었다).
RATE_FREE_SUFFIXES = ("/api/log", "/api/err")


@web.middleware
async def guard(request: web.Request, handler):
    """API 경로만 토큰 검사 + 호출 제한. 정적 페이지는 공개(비밀 없음)."""
    path = request.path
    guarded = (path.endswith("/api/chat") or path.endswith("/api/log")
               or path.endswith("/api/audio") or path.endswith("/api/samples")
               or path.endswith("/api/vision")
               or path.endswith("/api/stt") or path.endswith("/api/tts")
               or path.endswith("/api/tts_stream") or path.endswith("/api/tts.mp3")
               or "/samples/" in path)
    if guarded:
        import hmac
        given = request.headers.get("X-Voice-Token") or request.query.get("k") or ""
        if not TOKEN or not hmac.compare_digest(given, TOKEN):
            ip = (request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                  or request.remote or "?")
            print(f"auth-reject: path={path} ip={ip} token_len={len(given)} ua="
                  f"{request.headers.get('User-Agent','')[:60]}", flush=True)
            return web.json_response({"error": "unauthorized",
                                      "hint": "X-Voice-Token 헤더(또는 ?k=) 필요"}, status=401)
        ip = (request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
              or request.remote or "?")
        if any(path.endswith(suf) for suf in RATE_FREE_SUFFIXES):
            return await handler(request)
        now = time.time()
        hits = [t for t in _RATE.get(ip, []) if now - t < RATE_WINDOW]
        if len(hits) >= RATE_LIMIT:
            return web.json_response({"error": "rate_limited", "window_s": RATE_WINDOW}, status=429)
        hits.append(now)
        _RATE[ip] = hits
    return await handler(request)

MIME = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/manifest+json",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".css": "text/css; charset=utf-8",
    ".wasm": "application/wasm",
    ".onnx": "application/octet-stream",
    ".txt": "text/plain; charset=utf-8",
}

# 폰 안 whisper(transformers.js)가 멀티스레드 wasm을 쓰려면 cross-origin isolation이 필요하다.
ISO_HEADERS = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def _file_response(path: str) -> web.FileResponse:
    ext = os.path.splitext(path)[1].lower()
    resp = web.FileResponse(path)
    resp.headers["Content-Type"] = MIME.get(ext, "application/octet-stream")
    # 모델·wasm은 내용이 바뀌지 않으니 브라우저에 오래 보관시킨다(공개 경로는 매우 느리다 — 재다운로드 금지).
    if "/models/" in path or "/vendor/" in path or ext in (".onnx", ".wasm"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        resp.headers["Cache-Control"] = "no-store" if ext in (".html", ".js", ".json") else "max-age=86400"
    for k, v in ISO_HEADERS.items():
        resp.headers[k] = v
    return resp


async def index(_r: web.Request) -> web.FileResponse:
    return _file_response(os.path.join(STATIC, "index.html"))


async def lite(_r: web.Request) -> web.Response:
    """'단순 바로가기'용 화면 — manifest 링크를 빼서 설치형(PWA)이 아니게 만든다.

    구글 서비스가 없는 중국판 ROM에서는 WebAPK 설치가 조용히 실패해 홈 화면 아이콘이
    생기지 않는다. 비설치형 페이지는 크롬이 평범한 바로가기를 만들어 준다.
    """
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        html = f.read()
    # 상대경로가 /voice/ 기준으로 풀리도록 base를 박는다(주소가 /voice/lite 여도 동작)
    html = html.replace("<head>", '<head>\n<base href="/voice/">', 1)
    html = html.replace('<link rel="manifest" href="manifest.json">', "")
    return web.Response(text=html, content_type="text/html", charset="utf-8", headers=dict(ISO_HEADERS))


async def static_file(request: web.Request) -> web.StreamResponse:
    """`/models/onnx-community/whisper-base/onnx/...` 처럼 하위 폴더까지 그대로 내려준다.

    tailscale serve가 `/voice` 접두사를 붙여 넘기므로 두 형태를 모두 받는다.
    """
    p = request.path
    if p.startswith("/voice/"):
        p = p[len("/voice"):]
    rel = p.lstrip("/")
    if not rel or rel.endswith("/"):
        rel += "index.html"
    rel = os.path.normpath(rel)
    if rel.startswith("..") or os.path.isabs(rel):
        raise web.HTTPNotFound()
    path = os.path.join(STATIC, rel)
    if not os.path.isfile(path):
        raise web.HTTPNotFound()
    resp = _file_response(path)
    # 폰 브라우저에서 .txt가 "열기만 하고 저장 안 되는" 문제 방지 —
    # 모델/토큰/APK는 다운로드로 내려준다(웹 자원 .json/.js/.css/.html은 제외).
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".onnx", ".apk", ".bz2", ".tar"):
        resp.headers["Content-Disposition"] = (
            'attachment; filename="%s"' % os.path.basename(path)
        )
    return resp


async def health(_r: web.Request) -> web.Response:
    """브리지까지 살아있는지 한 번에 본다(진단용)."""
    out = {"ok": False, "server": True, "bridge": None, "ms": None}
    t0 = time.time()
    try:
        async with ClientSession() as cs:
            async with cs.get(MODELS_URL, timeout=__import__("aiohttp").ClientTimeout(total=5)) as r:
                data = await r.json(content_type=None)
        out["bridge"] = [m.get("id") for m in (data.get("data") or [])]
        out["ok"] = bool(out["bridge"])
    except Exception as exc:                      # 브리지 다운 → 502로 정확히 알린다
        out["error"] = f"{type(exc).__name__}: {exc}"[:200]
    out["ms"] = round((time.time() - t0) * 1000)
    return web.json_response(out, status=200 if out["ok"] else 502)


async def chat(request: web.Request) -> web.StreamResponse:
    """폰 → 브리지 스트리밍 프록시. 응답 조각을 그대로 흘려보낸다."""
    try:
        body = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="invalid json")
    msgs = body.get("messages")
    if not isinstance(msgs, list) or not msgs:
        raise web.HTTPBadRequest(text="messages required")

    payload = {
        "model": "michel-local",
        "stream": True,
        "max_tokens": int(body.get("max_tokens") or MAX_TOKENS),
        "messages": msgs,
    }
    out = web.StreamResponse(headers={
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })
    await out.prepare(request)
    t0 = time.time()
    first = None
    nbytes = 0
    fwd_headers = {"Accept": "text/event-stream"}
    if API_KEY:
        # 브리지가 이 헤더를 그대로 상류(Hermes 8642)로 넘긴다 — 도구 경로 401 방지
        fwd_headers["Authorization"] = f"Bearer {API_KEY}"
    try:
        async with ClientSession(timeout=None) as cs:
            async with cs.post(CHAT_URL, json=payload, headers=fwd_headers) as r:
                if r.status != 200:
                    err = (await r.text())[:300]
                    msg = f"data: {json.dumps({'error': err})}\n\n"
                    await out.write(msg.encode())
                    await out.write(b"data: [DONE]\n\n")
                    print(f"chat: bridge {r.status} {err[:120]}", flush=True)
                    return out
                async for chunk in r.content.iter_any():
                    if first is None:
                        first = time.time() - t0
                    nbytes += len(chunk)
                    await out.write(chunk)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"[:200]
        try:
            await out.write(("data: " + json.dumps({"error": err}) + "\n\n").encode())
            await out.write(b"data: [DONE]\n\n")
        except Exception:
            pass
        print(f"chat: proxy error {err}", flush=True)
    print(f"chat: ttft={first if first is None else round(first, 2)}s "
          f"total={round(time.time() - t0, 2)}s bytes={nbytes}", flush=True)
    return out


async def vision(request: web.Request) -> web.Response:
    """폰 이미지 → 브리지 /vision 프록시 (OCR + 12B 비전)."""
    try:
        body = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="invalid json")
    img = (body.get("image") or "").strip()
    if not img:
        raise web.HTTPBadRequest(text="image required")
    mode = (body.get("mode") or "translate").strip().lower()
    payload = {"image": img, "mode": mode}
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    t0 = time.time()
    try:
        async with ClientSession(timeout=__import__("aiohttp").ClientTimeout(total=240)) as cs:
            async with cs.post(BRIDGE + "/vision", json=payload, headers=headers) as r:
                data = await r.json(content_type=None)
                status = r.status
    except Exception as exc:
        print(f"vision: bridge error {type(exc).__name__}: {exc}"[:200], flush=True)
        return web.json_response({"ok": False, "error": f"bridge unreachable: {type(exc).__name__}"},
                                 status=502)
    print(f"vision: mode={mode} ok={data.get('ok')} {round((time.time()-t0)*1000)}ms", flush=True)
    return web.json_response(data, status=status)


async def log_turn(request: web.Request) -> web.Response:
    """폰에서 일어난 일을 한 줄씩 남긴다(디버깅용, 부하 없음)."""
    try:
        body = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="invalid json")
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="object required")
    body["_ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
    body["_ua"] = request.headers.get("User-Agent", "")[:120]
    try:
        with open(os.path.join(HERE, "voice_log.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(body, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"log write failed: {exc}", flush=True)
    print("client:", json.dumps(body, ensure_ascii=False)[:300], flush=True)
    return web.json_response({"ok": True})


async def save_audio(request: web.Request) -> web.Response:
    """정확도 튜닝용 임시 수집 — 페이지가 `?rec=1`로 열렸을 때만 보낸다.

    실제 발음으로 모델을 비교하려면 원본 오디오가 필요하다. 본인 기기·본인 서버 안에서만
    보관하고, 비교가 끝나면 폴더째 지운다.
    """
    raw = await request.read()
    if not raw:
        raise web.HTTPBadRequest(text="empty")
    d = os.path.join(HERE, "samples")
    os.makedirs(d, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    base_name = f"{stamp}_{len(raw)}"
    with open(os.path.join(d, base_name + ".webm"), "wb") as f:
        f.write(raw)
    text = request.query.get("text", "")
    with open(os.path.join(d, "index.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"file": base_name + ".webm", "bytes": len(raw),
                            "text": text[:200], "ts": stamp}, ensure_ascii=False) + "\n")
    print(f"sample saved: {base_name}.webm {len(raw)}B text={text[:60]}", flush=True)
    return web.json_response({"ok": True, "saved": base_name})


async def list_samples(_r: web.Request) -> web.Response:
    """비교용 샘플 목록(테스트 끝나면 samples 폴더째 삭제)."""
    d = os.path.join(HERE, "samples")
    items = []
    try:
        with open(os.path.join(d, "index.jsonl"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        items.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except OSError:
        pass
    return web.json_response({"items": items})


async def sample_file(request: web.Request) -> web.StreamResponse:
    """수집한 샘플 오디오를 비교 페이지에 내려준다(테스트 전용)."""
    name = os.path.basename(request.match_info.get("name", ""))
    path = os.path.join(HERE, "samples", name)
    if not name or not os.path.isfile(path):
        raise web.HTTPNotFound()
    resp = web.FileResponse(path)
    resp.headers["Content-Type"] = "audio/webm"
    resp.headers["Cache-Control"] = "no-store"
    for k, v in ISO_HEADERS.items():
        resp.headers[k] = v
    return resp


async def client_error(request: web.Request) -> web.Response:
    """폰에서 난 JS 오류를 받아 남긴다(토큰 없이 허용 — 진단 전용, 본문 크기 제한)."""
    body = (await request.read())[:2000].decode("utf-8", "replace")
    print(f"js-error: {body[:600]}", flush=True)
    try:
        with open(os.path.join(HERE, "voice_log.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "js_error", "msg": body[:1500],
                                "_ts": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return web.Response(text="ok")


async def music_api(request: web.Request) -> web.Response:
    """브리지 /music/* JSON 프록시(선택·다음·정지·현재곡·색인)."""
    tail = request.match_info.get("tail", "")
    raw = await request.read() if request.can_read_body else b""
    url = f"{BRIDGE}/music/{tail}"
    t0 = time.time()
    try:
        timeout = __import__("aiohttp").ClientTimeout(total=120)
        async with ClientSession(timeout=timeout) as cs:
            async with cs.request(request.method, url, data=raw or None,
                                  headers={"Content-Type": "application/json"}) as r:
                body = await r.read()
                status = r.status
                ctype = r.headers.get("Content-Type", "application/json")
    except Exception as exc:
        print(f"music: bridge error {type(exc).__name__}: {exc}"[:200], flush=True)
        return web.json_response({"ok": False,
                                  "error": f"bridge unreachable: {type(exc).__name__}"},
                                 status=502)
    print(f"music: {request.method} /music/{tail or '?'} {status} "
          f"{round((time.time() - t0) * 1000)}ms", flush=True)
    return web.Response(body=body, status=status, content_type=ctype.split(";")[0])


async def music_stream(request: web.Request) -> web.StreamResponse:
    """오디오 스트림 프록시 — Range 헤더를 그대로 넘긴다(시킹·부분 로딩)."""
    tail = request.match_info.get("tail", "")
    qs = request.query_string          # ?q=low 등 — 반드시 브리지로 넘겨야 저비트레이트가 적용된다
    url = f"{BRIDGE}/music/stream/{tail}" + (f"?{qs}" if qs else "")
    fwd = {}
    if request.headers.get("Range"):
        fwd["Range"] = request.headers["Range"]
    timeout = __import__("aiohttp").ClientTimeout(total=None)
    cs = ClientSession(timeout=timeout)
    try:
        upstream = await cs.get(url, headers=fwd)
    except Exception as exc:
        await cs.close()
        return web.json_response({"ok": False,
                                  "error": f"bridge unreachable: {type(exc).__name__}"},
                                 status=502)
    headers = {"Content-Type": upstream.headers.get("Content-Type", "application/octet-stream"),
               "Cache-Control": "no-store"}
    for key in ("Content-Range", "Content-Length", "Accept-Ranges"):
        if key in upstream.headers:
            headers[key] = upstream.headers[key]
    resp = web.StreamResponse(status=upstream.status, headers=headers)
    await resp.prepare(request)
    sent, t0 = 0, time.time()
    try:
        async for chunk in upstream.content.iter_any():
            await resp.write(chunk)
            sent += len(chunk)
        await resp.write_eof()
    except Exception:
        pass
    finally:
        dt = max(0.001, time.time() - t0)
        print(f"music stream pa: id={tail.split('?')[0]} bytes={sent} sec={dt:.1f} "
              f"kbps={round(sent / dt / 1024, 1)}", flush=True)
        upstream.release()
        await cs.close()
    return resp


async def stt_api(request: web.Request) -> web.Response:
    """폰 녹음(webm/opus 등) → ffmpeg 16k mono → 2080ti STT → {"text"}."""
    _t0 = time.time()
    raw = await request.read()
    _t_read = time.time() - _t0
    if not raw:
        return web.json_response({"error": "no audio"}, status=400)
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
            "-f", "s16le", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", "pipe:1",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        pcm, _ = await proc.communicate(raw)
        _t_ff = time.time() - _t0 - _t_read
    except Exception as exc:  # noqa: BLE001
        return web.json_response({"error": f"ffmpeg: {exc}"}, status=500)
    if not pcm:
        return web.json_response({"error": "decode failed"}, status=400)
    try:
        async with ClientSession(timeout=__import__("aiohttp").ClientTimeout(total=180)) as cs:
            async with cs.post(VOICE_STT + "/transcribe", data=pcm,
                               headers={"Content-Type": "application/octet-stream",
                                        "X-Language": request.query.get("lang", "ko")}) as r:
                js = await r.json(content_type=None)
                if r.status != 200:
                    return web.json_response(js, status=502)
    except Exception as exc:  # noqa: BLE001
        return web.json_response({"error": f"stt: {exc}"}, status=502)
    print("stt_timing read=%.2fs ffmpeg=%.2fs total=%.2fs bytes=%d -> %s"
          % (_t_read, _t_ff, time.time() - _t0, len(raw), str(js.get("text"))[:30]), flush=True)
    return web.json_response({"text": (js.get("text") or "").strip(),
                              "language": js.get("language")})


async def tts_api(request: web.Request) -> web.Response:
    """{"text": ...} → 2080ti TTS → WAV(24kHz mono s16le)."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    text = (body.get("text") or body.get("input") or "").strip()
    if not text:
        return web.json_response({"error": "no text"}, status=400)
    payload = json.dumps({"input": text, "voice": body.get("voice") or "sohee",
                          "language": "korean"}).encode("utf-8")
    try:
        async with ClientSession(timeout=__import__("aiohttp").ClientTimeout(total=240)) as cs:
            async with cs.post(VOICE_TTS + "/v1/audio/speech", data=payload,
                               headers={"Content-Type": "application/json"}) as r:
                pcm = await r.read()
                if r.status != 200:
                    return web.json_response({"error": "tts failed", "status": r.status}, status=502)
    except Exception as exc:  # noqa: BLE001
        return web.json_response({"error": f"tts: {exc}"}, status=502)
    hdr = (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " +
           struct.pack("<IHHIIHH", 16, 1, 1, 24000, 48000, 2, 16) +
           b"data" + struct.pack("<I", len(pcm)))
    return web.Response(body=hdr + pcm, content_type="audio/wav",
                        headers={"Cache-Control": "no-store"})


# 2080ti TTS(8791)는 단일 CUDA 그래프를 쓰는 모델이라 동시 합성이 겹치면
# 그래프 상태가 오염돼 빈 mp3(44 bytes)가 돌아온다(2026-12-11 실측: 동시 요청 후
# 단일 요청까지 44 bytes). 폰은 문장을 미리 준비(prefetch)하므로 요청이 겹친다 →
# 프록시에서 한 번에 하나만 2080으로 보낸다. 순서는 도착 순서 그대로 유지된다.
_TTS_LOCK = asyncio.Lock()


async def tts_stream_api(request: web.Request) -> web.StreamResponse:
    """{"text": ...} → 2080ti TTS 스트림(PCM 24kHz)을 그대로 폰으로 흘려보낸다."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    text = (body.get("text") or body.get("input") or "").strip()
    if not text:
        return web.json_response({"error": "no text"}, status=400)
    payload = json.dumps({"input": text, "voice": body.get("voice") or "sohee",
                          "language": "korean"}).encode("utf-8")
    want_mp3 = request.path.rstrip("/").endswith(".mp3") or request.query.get("fmt") == "mp3"
    upstream = VOICE_TTS + ("/v1/audio/speech_stream_mp3" if want_mp3 else "/v1/audio/speech_stream")
    resp = web.StreamResponse(headers={
        "Content-Type": "audio/mpeg" if want_mp3 else "audio/pcm",
        "X-Sample-Rate": "24000",
        "X-Sample-Format": "s16le",
        "Cache-Control": "no-store",
    })
    await resp.prepare(request)
    try:
        async with _TTS_LOCK:
            async with ClientSession(timeout=__import__("aiohttp").ClientTimeout(total=240)) as cs:
                async with cs.post(upstream, data=payload,
                                   headers={"Content-Type": "application/json"}) as r:
                    if r.status != 200:
                        await resp.write_eof()
                        return resp
                    async for chunk in r.content.iter_any():
                        if chunk:
                            await resp.write(chunk)
    except Exception as exc:  # noqa: BLE001
        print(f"tts-stream: {exc}", flush=True)
    try:
        await resp.write_eof()
    except Exception:  # noqa: BLE001
        pass
    return resp


def main() -> None:
    app = web.Application(client_max_size=4 * 1024 * 1024, middlewares=[guard])
    app.router.add_get("/", index)
    app.router.add_get("/voice", index)
    app.router.add_get("/voice/", index)
    app.router.add_get("/lite", lite)
    app.router.add_get("/voice/lite", lite)
    app.router.add_get("/api/health", health)
    app.router.add_get("/voice/api/health", health)
    app.router.add_post("/api/chat", chat)
    app.router.add_post("/voice/api/chat", chat)
    app.router.add_post("/api/log", log_turn)
    app.router.add_post("/voice/api/log", log_turn)
    app.router.add_post("/api/err", client_error)
    app.router.add_post("/voice/api/err", client_error)
    app.router.add_post("/api/audio", save_audio)
    app.router.add_post("/voice/api/audio", save_audio)
    app.router.add_post("/api/vision", vision)
    app.router.add_post("/api/stt", stt_api)
    app.router.add_post("/voice/api/stt", stt_api)
    app.router.add_post("/api/tts", tts_api)
    app.router.add_post("/voice/api/tts", tts_api)
    app.router.add_post("/api/tts_stream", tts_stream_api)
    app.router.add_post("/voice/api/tts_stream", tts_stream_api)
    app.router.add_post("/api/tts.mp3", tts_stream_api)
    app.router.add_post("/voice/api/tts.mp3", tts_stream_api)
    app.router.add_get("/api/music/stream/{tail}", music_stream)
    app.router.add_get("/voice/api/music/stream/{tail}", music_stream)
    app.router.add_post("/api/music/{tail}", music_api)
    app.router.add_post("/voice/api/music/{tail}", music_api)
    app.router.add_get("/api/music/{tail}", music_api)
    app.router.add_get("/voice/api/music/{tail}", music_api)
    app.router.add_post("/voice/api/vision", vision)
    app.router.add_get("/api/samples", list_samples)
    app.router.add_get("/voice/api/samples", list_samples)
    app.router.add_get("/samples/{name}", sample_file)
    app.router.add_get("/voice/samples/{name}", sample_file)
    app.router.add_get("/voice/{tail:.*}", static_file)
    app.router.add_get("/{tail:.*}", static_file)
    print(f"voice-pwa: http://{HOST}:{PORT}/  → bridge {BRIDGE}", flush=True)
    web.run_app(app, host=HOST, port=PORT, print=None, access_log=None)


if __name__ == "__main__":
    main()
