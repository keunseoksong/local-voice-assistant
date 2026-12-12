import pathlib
import shutil
import time

p = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod_Portable\source\tray\main.go")
t = p.read_text(encoding="utf-8", errors="replace")
out = {}

if 'mNext := systray.AddMenuItem("다음 곡", "")' not in t:
    anchor = '\tmMusicStop := systray.AddMenuItem("음악 중단", "")'
    if anchor in t:
        t = t.replace(anchor, '\tmNext := systray.AddMenuItem("다음 곡", "")\n' + anchor, 1)
        out["menu"] = "added"
    else:
        out["menu"] = "anchor_missing"
else:
    out["menu"] = "already"

if "case <-mNext.ClickedCh:" not in t:
    anchor2 = "\t\t\tcase <-mMusicStop.ClickedCh:"
    if anchor2 in t:
        t = t.replace(anchor2, "\t\t\tcase <-mNext.ClickedCh:\n\t\t\t\tgo nextMusic()\n" + anchor2, 1)
        out["case"] = "added"
    else:
        out["case"] = "anchor_missing"
else:
    out["case"] = "already"

if "func nextMusic()" not in t:
    anchor3 = "func stopMusic() {"
    if anchor3 in t:
        fn = '''func nextMusic() {
	client := &http.Client{Timeout: 5 * time.Second}
	resp, err := client.Post("http://127.0.0.1:8080/api/next_music", "application/json", nil)
	if err != nil {
		systray.SetTooltip("다음 곡 실패: " + err.Error())
		return
	}
	defer resp.Body.Close()
	systray.SetTooltip("다음 곡으로 넘어갑니다")
}

'''
        t = t.replace(anchor3, fn + anchor3, 1)
        out["func"] = "added"
    else:
        out["func"] = "anchor_missing"
else:
    out["func"] = "already"

shutil.copy2(p, p.with_suffix(".go.bak_next_" + time.strftime("%H%M%S")))
p.write_text(t, encoding="utf-8")
print(out)
