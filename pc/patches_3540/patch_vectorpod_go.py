# -*- coding: utf-8 -*-
"""3540 VectorPod 트레이(main.go) — 단일 인스턴스 + chipper.exe 이름 통일.

1) Global 뮤텍스 가드(2080 VoiceServer 패턴: Local 폴백 없음 / 조용히 종료)
2) chipper.exe 호출 경로 → VectorPod.exe (VPN 프로그램 예외 2개 → 1개)
3) 웹UI 안내문 수정
"""
import os
import shutil
import time

PATH = r"D:/Ai_Model/Vector_Wire_pod_Portable/source/tray/main.go"
raw = open(PATH, "rb").read()
CRLF = b"\r\n" in raw
src = raw.decode("utf-8")
if CRLF:
    src = src.replace("\r\n", "\n")

A_IMPORT = '\t"syscall"\n\t"time"\n'
R_IMPORT = '\t"syscall"\n\t"time"\n\t"unsafe"\n'

A_FUNC = "func defaultSettings() Settings {"
GUARD = '''// ---- 단일 인스턴스(트레이) ----------------------------------------------
var (
\tk32              = syscall.NewLazyDLL("kernel32.dll")
\tprocCreateMutexW = k32.NewProc("CreateMutexW")
)

// alreadyRunning 은 전역 뮤텍스를 이미 누가 잡고 있으면 true.
// 핸들은 프로세스가 끝날 때까지 닫지 않는다(그래야 다른 인스턴스가 계속 막힌다).
func alreadyRunning(name string) bool {
\tp, err := syscall.UTF16PtrFromString(name)
\tif err != nil {
\t\treturn false
\t}
\th, _, callErr := procCreateMutexW.Call(0, 0, uintptr(unsafe.Pointer(p)))
\tif h == 0 {
\t\treturn false
\t}
\tif e, ok := callErr.(syscall.Errno); ok && e == 183 { // ERROR_ALREADY_EXISTS
\t\treturn true
\t}
\treturn false
}

'''

A_MAIN = "func main() {\n\texe, err := os.Executable()"
R_MAIN = ("func main() {\n"
          "\tif alreadyRunning(`Global\\VectorPod_3540`) {\n"
          "\t\treturn // 이미 실행 중 — 조용히 종료(트레이·chipper 모두 만들지 않는다)\n"
          "\t}\n"
          "\texe, err := os.Executable()")

A_EXEC = 'exec.Command(filepath.Join(dir, "chipper.exe"))'
R_EXEC = 'exec.Command(filepath.Join(dir, "VectorPod.exe"))'

A_TEXT = r'VPN 예외(프로그램 단위) 2개: <code>VectorPod.exe</code>, <code>wire-pod\chipper\chipper.exe</code>'
R_TEXT = r'VPN 예외(프로그램 단위) 1개: <code>VectorPod.exe</code> (트레이·chipper 같은 이름)'

A_VER = 'appVersion     = "vector-pod-2026.12.05"'
R_VER = 'appVersion     = "vector-pod-2026.12.05b"'

for name, anchor in [("import", A_IMPORT), ("func", A_FUNC), ("main", A_MAIN),
                     ("exec", A_EXEC), ("text", A_TEXT), ("ver", A_VER)]:
    c = src.count(anchor)
    assert c == 1, "앵커 %s 개수=%d" % (name, c)

bak = PATH + ".bak_dedupe_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(PATH, bak)

new = src
for a, r in [(A_IMPORT, R_IMPORT), (A_FUNC, GUARD + A_FUNC), (A_MAIN, R_MAIN),
             (A_EXEC, R_EXEC), (A_TEXT, R_TEXT), (A_VER, R_VER)]:
    new = new.replace(a, r, 1)

if "unsafe" not in src:
    out = new.replace("\n", "\r\n") if CRLF else new
    open(PATH, "w", encoding="utf-8", newline="").write(out)
print("bak=", bak)
print("bytes:", len(src), "->", len(new))
print("chipper.exe 남은 참조:", new.count("chipper.exe"))
print("VectorPod.exe 참조:", new.count("VectorPod.exe"))
print("alreadyRunning:", new.count("alreadyRunning"))
