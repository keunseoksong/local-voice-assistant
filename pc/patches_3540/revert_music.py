import pathlib
import shutil
import time

KGSIM = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\ttr\kgsim_cmds.go")
WS = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\config-ws\webserver.go")
TRAY = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod_Portable\source\tray\main.go")
stamp = time.strftime("%Y%m%d_%H%M%S")
out = {}

# 1) chipper 원본 복원(자동다음곡·단일스트림 패치 전 상태)
cands = sorted(KGSIM.parent.glob("kgsim_cmds.go.bak_auto_*"))
if not cands:
    raise SystemExit("원본 백업 없음")
shutil.copy2(cands[0], KGSIM)
t = KGSIM.read_text(encoding="utf-8", errors="replace")
out["restore"] = cands[0].name

# 2) 음성 다음/중단 분기만 제거(한 곡만 재생, 음성으로는 건드리지 않음)
OLD = '''	if hasMusic && hasStop {
		StopMusic()
		go musicServerCmd("stop", esn)
		KGSim(esn, "음악 껐어.")
		return true
	}
	if hasMusic && hasNext {
		go musicServerCmd("next", esn)
		KGSim(esn, "다음 곡 틀게.")
		return true
	}
	// "다음 곡"만 말한 경우
	if !hasMusic && hasNext && (strings.Contains(t, "곡") || strings.Contains(t, "노래")) {
		go musicServerCmd("next", esn)
		KGSim(esn, "다음 곡 틀게.")
		return true
	}
	// "그만"만 말한 경우
	if hasStop && !hasMusic && StopMusic() {
		go musicServerCmd("stop", esn)
		KGSim(esn, "음악 껐어.")
		return true
	}
	if !hasMusic && hasStop && (strings.Contains(t, "곡") || strings.Contains(t, "노래")) {
		go musicServerCmd("stop", esn)
		KGSim(esn, "음악 껐어.")
		return true
	}
'''
NEW = '''	// 다음 곡·중단은 음성으로 받지 않는다(트레이 메뉴로만). LLM 이 답하게 둔다.
	if hasNext || hasStop {
		return false
	}
'''
if OLD in t:
    t = t.replace(OLD, NEW, 1)
    out["voice_branches"] = "removed"
else:
    out["voice_branches"] = "anchor_missing"
KGSIM.write_text(t, encoding="utf-8")
out["nextmusic_ref"] = "NextMusic(" in t

# 3) webserver: next_music 라우트 제거(함수 없음 → 컴파일 오류 방지)
w = WS.read_text(encoding="utf-8", errors="replace")
case = '''	case "next_music":
		ok := ttr.NextMusic()
		fmt.Fprintf(w, "{\\"ok\\": %t}", ok)
'''
if case in w:
    w = w.replace(case, "", 1)
    WS.write_text(w, encoding="utf-8")
    out["ws_route"] = "removed"
else:
    out["ws_route"] = "absent"

# 4) 트레이: 다음 곡 메뉴·핸들러 제거
m = TRAY.read_text(encoding="utf-8", errors="replace")
m = m.replace('\tmNext := systray.AddMenuItem("다음 곡", "")\n', "")
m = m.replace("\t\t\tcase <-mNext.ClickedCh:\n\t\t\t\tgo nextMusic()\n", "")
i = m.find("func nextMusic() {")
if i >= 0:
    j = m.find("\nfunc ", i + 10)
    m = m[:i] + (m[j + 1:] if j > 0 else "")
shutil.copy2(TRAY, TRAY.with_suffix(f".go.bak_nonext_{time.strftime('%H%M%S')}"))
TRAY.write_text(m, encoding="utf-8")
out["tray_next_refs"] = m.count("nextMusic") + m.count("mNext")

print(out)
