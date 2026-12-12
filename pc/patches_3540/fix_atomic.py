import pathlib

p = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\ttr\kgsim_cmds.go")
t = p.read_text(encoding="utf-8", errors="replace")

ATOMIC = '"sync/atomic"'
if ATOMIC not in t:
    t = t.replace('\t"sync"\n', '\t"sync"\n\t' + ATOMIC + '\n', 1)

if "musicSkipFlag int32" not in t:
    t = t.replace("var (\n\tmusicMu     sync.Mutex",
                  "var (\n\tmusicSkipFlag int32\n\tmusicMu      sync.Mutex", 1)

p.write_text(t, encoding="utf-8")
t2 = p.read_text(encoding="utf-8", errors="replace")
print("atomic_import:", ATOMIC in t2)
print("flag_decl:", "musicSkipFlag int32" in t2)
i = t2.find("var (\n\tmusicSkipFlag")
print(t2[i:i + 160] if i >= 0 else "var block not found")
