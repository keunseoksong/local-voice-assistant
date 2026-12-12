# -*- coding: utf-8 -*-
"""VoiceServerGuard — VoiceServer 가 이미 실행 중이면 아무것도 하지 않고 종료.

시작프로그램(로그온·세션별)과 수동 실행이 겹쳐 두 인스턴스가 같은 포트
(8791/8792)를 동시에 잡는 사고를 막는다. 본체(VoiceServer.exe)는 건드리지 않는다.
"""
import os
import subprocess

HOME = os.path.dirname(os.path.abspath(__file__))
EXE = os.path.join(HOME, "VoiceServer.exe")
NO_WINDOW = 0x08000000


def running() -> int:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq VoiceServer.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW).stdout or ""
    except Exception:
        return 0
    return sum(1 for line in out.splitlines() if "VoiceServer.exe" in line)


def main() -> None:
    n = running()
    if n > 0:
        return                     # 이미 실행 중 → 트레이 중복 방지
    if not os.path.isfile(EXE):
        return
    try:
        subprocess.Popen([EXE], cwd=HOME, creationflags=NO_WINDOW)
    except Exception:
        pass


if __name__ == "__main__":
    main()
