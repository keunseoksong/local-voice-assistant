import pathlib
import shutil
import time

P = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\ttr\kgsim_cmds.go")
t = P.read_text(encoding="utf-8", errors="replace")


def span(text, sig):
    i = text.index(sig)
    j = text.index("{", i)
    depth = 0
    for k in range(j, len(text)):
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return i, k + 1
    raise ValueError(sig)


def dedupe(text, sig):
    n = text.count(sig)
    if n <= 1:
        return text, n
    # 뒤쪽 중복부터 제거(첫 번째 = 새 블록 안의 정의)
    removed = 0
    while text.count(sig) > 1:
        # 마지막 발생 위치
        last = text.rindex(sig)
        sub = text[last:]
        a, b = span(sub, sig)
        text = text[:last + a] + text[last + b:]
        text = text.replace("\n\n\n", "\n\n")
        removed += 1
    return text, removed


before = len(t)
res = {}
for sig in ("func musicRequest(", "func musicRequestPayload("):
    t, r = dedupe(t, sig)
    res[sig] = r

shutil.copy2(P, P.with_suffix(".go.bak_dedupe_" + time.strftime("%Y%m%d_%H%M%S")))
P.write_text(t, encoding="utf-8")

print(res, "| bytes", before, "->", len(t))
for sig in ("func musicRequest(", "func musicRequestPayload(", "func NextMusic() bool {",
            "func DoPlayMusic(", "func StopMusic() bool {"):
    print(" ", sig, t.count(sig))
