import os, subprocess, time
os.chdir(r"D:\Ai_Model\Vector_Wire_pod_Portable\_build\tray")
env = dict(os.environ)
env["PATH"] = r"C:\Program Files\Go\bin;" + env.get("PATH", "")
env["GOPROXY"] = "https://mirrors.aliyun.com/goproxy/,https://goproxy.cn,direct"
log = r"D:\Ai_Model\Vector_Wire_pod_Portable\_build\goget.log"
with open(log, "w", encoding="utf-8", errors="replace") as f:
    f.write("START %s\n" % time.strftime("%H:%M:%S"))
    f.flush()
    r = subprocess.run([r"C:\Program Files\Go\bin\go.exe", "get", "github.com/lxn/walk"],
                       cwd=r"D:\Ai_Model\Vector_Wire_pod_Portable\_build\tray",
                       capture_output=True, text=True, encoding="cp949", errors="replace", env=env, timeout=600)
    f.write("RC=%d\n" % r.returncode)
    f.write((r.stdout or "")[-1500:] + "\n" + (r.stderr or "")[-1500:])
    f.write("\nEND %s\n" % time.strftime("%H:%M:%S"))
