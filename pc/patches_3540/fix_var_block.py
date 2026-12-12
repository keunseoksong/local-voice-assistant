import pathlib

p = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\ttr\kgsim_cmds.go")
t = p.read_text(encoding="utf-8", errors="replace")

VAR = '''var (
	musicSkipFlag int32
	musicMu       sync.Mutex
	musicCancel   context.CancelFunc
	musicVC       vectorpb.ExternalInterface_ExternalAudioStreamPlaybackClient
)

'''

if "musicSkipFlag int32" not in t:
    anchor = "// StopMusic immediately stops"
    i = t.index(anchor)
    t = t[:i] + VAR + t[i:]
    p.write_text(t, encoding="utf-8")
    print("var 블록 복구")
else:
    print("이미 있음")

t2 = p.read_text(encoding="utf-8", errors="replace")
for w in ("musicMu", "musicVC", "musicSkipFlag", "sync/atomic"):
    print(w, t2.count(w))
