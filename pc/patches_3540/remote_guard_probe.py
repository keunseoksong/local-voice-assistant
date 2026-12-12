# -*- coding: utf-8 -*-
"""분리 실행용 검증 러너 — 파이썬 가드 확정 + Go 뮤텍스 크로스프로세스 검증."""
import os
import subprocess
import sys
import time

PY = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/.venv/Scripts/python.exe"
ROOT = r"D:/Ai_Model/_cleanup_20261204/SpeechToSpeech"
LOGS = os.path.join(ROOT, "logs")
TMP = os.path.join(os.environ.get("TEMP", "."), "gt6.py")
NO_WIN = 0x08000000

CODE = ("import sys; sys.path.insert(0, r'%s');\n"
        "import michel_voice as m, time;\n"
        "t0=time.time(); ok = m._single_instance();\n"
        "print('GUARD', ok, 'wait', round(time.time()-t0,1), flush=True);\n"
        "time.sleep(45)\n") % ROOT

open(TMP, "w", encoding="utf-8").write(CODE)

with open(os.path.join(LOGS, "guard_test2.log"), "w", encoding="utf-8") as lf:
    def w(s):
        lf.write(s + "\n")
        lf.flush()
    a = subprocess.Popen([PY, TMP], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, creationflags=NO_WIN)
    time.sleep(2.0)
    t0 = time.time()
    b = subprocess.run([PY, TMP], capture_output=True, text=True,
                       creationflags=NO_WIN, timeout=150)
    w("A(first): " + (a.communicate(timeout=150)[0] or "").strip())
    w("B(second): " + (b.stdout or "").strip() + " " + (b.stderr or "")[:200])
    w("B elapsed %.1fs" % (time.time() - t0))

# ---- Go 뮤텍스 크로스프로세스 ----
tmpdir = r"D:/Ai_Model/_tmp_mutex"
os.makedirs(tmpdir, exist_ok=True)
go = '''//go:build windows
package main

import (
\t"fmt"
\t"os"
\t"syscall"
\t"time"
\t"unsafe"
)

var (
\tk32              = syscall.NewLazyDLL("kernel32.dll")
\tprocCreateMutexW = k32.NewProc("CreateMutexW")
)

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

func main() {
\tr := alreadyRunning(`Global\\VectorPod_3540_probe`)
\tfmt.Println("ALREADY", r)
\tif len(os.Args) > 1 && os.Args[1] == "hold" {
\t\ttime.Sleep(20 * time.Second)
\t}
}
'''
open(os.path.join(tmpdir, "main.go"), "w", encoding="utf-8", newline="\n").write(go)
env = dict(os.environ)
env["PATH"] = r"C:\Program Files\Go\bin;" + env["PATH"]
env["GOPROXY"] = "https://mirrors.aliyun.com/goproxy/,https://goproxy.cn,direct"
GO = r"C:\Program Files\Go\bin\go.exe"
subprocess.run([GO, "mod", "init", "mutexprobe"], cwd=tmpdir, env=env,
               capture_output=True, text=True, creationflags=NO_WIN, timeout=60)
rb = subprocess.run([GO, "build", "-o", "probe.exe", "."], cwd=tmpdir, env=env,
                    capture_output=True, text=True, creationflags=NO_WIN, timeout=120)

with open(os.path.join(LOGS, "go_probe.log"), "w", encoding="utf-8") as lf:
    def gw(s):
        lf.write(s + "\n")
        lf.flush()
    gw("GO BUILD rc=%s %s" % (rb.returncode, (rb.stderr or "")[:400]))
    if rb.returncode == 0:
        exe = os.path.join(tmpdir, "probe.exe")
        p1 = subprocess.Popen([exe, "hold"], stdout=subprocess.PIPE, text=True,
                              creationflags=NO_WIN)
        time.sleep(1.5)
        p2 = subprocess.run([exe], capture_output=True, text=True,
                            creationflags=NO_WIN, timeout=40)
        gw("A(first): " + (p1.communicate(timeout=40)[0] or "").strip())
        gw("B(second): " + (p2.stdout or "").strip())
print("ALL_DONE")
