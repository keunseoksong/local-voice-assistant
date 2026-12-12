# -*- coding: utf-8 -*-
"""VoiceServer(2080ti) — barge-in 중단 안전화 + CUDA 사망 시 자기 재시작.

1) tts_http_server.py
   - stream_synth finally: gen.close() 뒤 torch.cuda.synchronize()
     (중단된 생성이 남긴 그래프 replay 를 끝까지 기다린 뒤 락을 놓는다)
   - 중단 요청에 [aborted] 표시 → 로그로 중단 횟수를 셀 수 있게
   - CUDA 치명 예외 감지 → voice_server 가 꽂은 훅 호출(프로세스 재시작)
2) voice_server.py
   - _fatal_restart(): 10분 내 3회까지 자기 재시작, 초과하면 종료(부팅 루프 방지)
   - _run_tts() 에서 tts_http_server.set_fatal_hook(_fatal_restart)
"""
import os
import py_compile
import shutil
import time

SRC = r"D:/TTS_STT_Server/source"
TTS = os.path.join(SRC, "tts_http_server.py")
VS = os.path.join(SRC, "voice_server.py")
STAMP = time.strftime("%Y%m%d_%H%M%S")


def read(p):
    raw = open(p, "rb").read()
    crlf = b"\r\n" in raw
    t = raw.decode("utf-8", "replace")
    if crlf:
        t = t.replace("\r\n", "\n")
    return t, crlf


def write(p, text, crlf):
    out = text.replace("\n", "\r\n") if crlf else text
    open(p, "wb").write(out.encode("utf-8"))


def rep(text, old, new, label):
    c = text.count(old)
    assert c == 1, "앵커 %s 개수=%d" % (label, c)
    return text.replace(old, new, 1)


# ---------------- tts_http_server.py ----------------
t, crlf = read(TTS)
shutil.copy2(TTS, TTS + ".bak_abortfix_" + STAMP)

t = rep(t, """_model = None
_sr = 24000
_lock = threading.Lock()
""", """_model = None
_sr = 24000
_lock = threading.Lock()

_fatal_hook = None


def set_fatal_hook(fn):
    \"\"\"voice_server 가 자기 재시작 함수를 꽂는다(죽은 컨텍스트는 복구 불가).\"\"\"
    global _fatal_hook
    _fatal_hook = fn


def _cuda_sync():
    \"\"\"중단된 생성이 남긴 CUDA 작업을 끝까지 기다린다(다음 요청 오염 방지).\"\"\"
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.synchronize()
    except Exception:
        pass


def _fatal_cuda(exc):
    \"\"\"CUDA 상태가 죽었으면 True — 이 프로세스는 재시작만이 답이다.\"\"\"
    name = type(exc).__name__
    msg = str(exc)
    if name == "AcceleratorError" or "CUDA" in msg or "cuda" in msg:
        print("[tts] FATAL %s: %s" % (name, msg[:120]), flush=True)
        _cuda_sync()
        if _fatal_hook:
            try:
                _fatal_hook()
            except Exception:
                pass
        return True
    return False
""", "1-imports")

t = rep(t, """            finally:
                try:
                    gen.close()
                except Exception:
                    pass
""", """            finally:
                # barge-in 등으로 소비자가 끊기면 여기로 온다.
                # 남은 CUDA 그래프 작업이 아직 날아가는 중이므로 끝까지 기다린 뒤
                # 락을 놓아야 다음 요청이 같은 정적 버퍼를 오염시키지 않는다.
                try:
                    gen.close()
                except Exception:
                    pass
                _cuda_sync()
""", "2-stream-finally")

t = rep(t, """            try:
                for chunk in stream_synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct")):
                    if first is None:
                        first = time.time() - t0
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    total += len(chunk)
                    chunks_n += 1
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:
                print("[tts] stream ERROR %s: %s" % (type(e).__name__, e), flush=True)
""", """            aborted = False
            try:
                for chunk in stream_synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct")):
                    if first is None:
                        first = time.time() - t0
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    total += len(chunk)
                    chunks_n += 1
            except (BrokenPipeError, ConnectionResetError):
                aborted = True          # 클라이언트가 끊었다(barge-in)
            except Exception as e:
                aborted = True
                print("[tts] stream ERROR %s: %s" % (type(e).__name__, e), flush=True)
                _fatal_cuda(e)
""", "3-stream-handler")

t = rep(t, """            print("[tts] stream %d chars -> %.2fs audio (first %.2fs, total %.2fs, chunks %d, RTF %.2f)"
                  % (len(str(text)), dur, first or 0.0, el, chunks_n, el / max(dur, 0.01)), flush=True)
""", """            print("[tts] stream %d chars -> %.2fs audio (first %.2fs, total %.2fs, chunks %d, RTF %.2f)%s"
                  % (len(str(text)), dur, first or 0.0, el, chunks_n, el / max(dur, 0.01),
                     " [aborted]" if aborted else ""), flush=True)
""", "4-stream-print")

t = rep(t, """        except Exception as e:
            print("[tts] ERROR %s: %s" % (type(e).__name__, e), flush=True)
            return self._send(500, json.dumps({"error": str(e)[:160]}).encode(), "application/json")
""", """        except Exception as e:
            print("[tts] ERROR %s: %s" % (type(e).__name__, e), flush=True)
            _fatal_cuda(e)
            return self._send(500, json.dumps({"error": str(e)[:160]}).encode(), "application/json")
""", "5-synth-error")

t = rep(t, """            finally:
                if proc is not None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
""", """            finally:
                if proc is not None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                _cuda_sync()
""", "6-mp3-finally")

write(TTS, t, crlf)
py_compile.compile(TTS, doraise=True)
print("tts_http_server.py OK", len(t))

# ---------------- voice_server.py ----------------
t, crlf = read(VS)
shutil.copy2(VS, VS + ".bak_abortfix_" + STAMP)

t = rep(t, """def _dbg(msg):""", """_FATAL_TIMES = []


def _fatal_restart():
    \"\"\"CUDA 컨텍스트가 죽으면 재시작만이 답 — 자기 자신을 다시 띄우고 종료.

    10분 안에 3회를 넘으면 반복 사고로 보고 자동 재시작을 멈춘다(부팅 루프 방지).
    새 프로세스가 뜨면 죽은 컨텍스트가 물고 있던 VRAM 도 함께 풀린다.
    \"\"\"
    now = time.time()
    _FATAL_TIMES[:] = [t for t in _FATAL_TIMES if now - t < 600]
    _FATAL_TIMES.append(now)
    if len(_FATAL_TIMES) > 3:
        print("[srv] CUDA 치명 오류 3회 초과 — 자동 재시작 중단(수동 점검 필요)", flush=True)
        os._exit(9)
    print("[srv] CUDA 치명 오류 — 프로세스 재시작", flush=True)
    _restart(_gpu_arg())


def _dbg(msg):""", "7-fatal-restart")

t = rep(t, """def _run_tts():
    _state["tts"] = "loading"
    import tts_http_server as m
    m.print = _mk_print(TTS_LOG)
""", """def _run_tts():
    _state["tts"] = "loading"
    import tts_http_server as m
    m.print = _mk_print(TTS_LOG)
    m.set_fatal_hook(_fatal_restart)     # CUDA 사망 → 프로세스 자기 재시작
""", "8-hook")

write(VS, t, crlf)
py_compile.compile(VS, doraise=True)
print("voice_server.py OK", len(t))
print("stamp", STAMP)
