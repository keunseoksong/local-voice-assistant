import json
import pathlib
import shutil
import time

SRC = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper")
KGSIM = SRC / "pkg" / "wirepod" / "ttr" / "kgsim_cmds.go"
WS = SRC / "pkg" / "wirepod" / "config-ws" / "webserver.go"
STAMP = time.strftime("%Y%m%d_%H%M%S")
out = {}


def func_span(text, sig):
    """함수 시그니처 위치부터 중괄호 균형으로 끝 위치를 찾는다."""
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
    raise ValueError("brace scan failed: " + sig)


NEW_PLAY = '''func DoPlayMusic(robot *vector.Vector, query string, parent context.Context) error {
	ctx, cancel := context.WithCancel(parent)
	setMusicCancel(cancel)
	defer clearMusicCancel()
	defer cancel()
	base := musicServerBase()

	next := false
	for {
		var pl musicPlayResp
		var err error
		if next {
			pl, err = musicRequest(base + "/music/next")   // 곡이 끝나면 이어서 다음 곡
		} else {
			payload, _ := json.Marshal(map[string]string{"query": query})
			pl, err = musicRequestPayload(base+"/music/play", string(payload))
		}
		if err != nil {
			return err
		}
		if !pl.OK || pl.ID == 0 {
			logger.Println("[music] no track returned")
			return errors.New("no track")
		}
		logger.Println("[music] selected: " + pl.Title + " / " + pl.Artist)

		if err := musicStreamOnce(ctx, base, robot, pl.ID); err != nil && ctx.Err() == nil {
			logger.Println("[music] stream error: " + err.Error())
		}

		if ctx.Err() != nil {
			// 중단 요청: skip 플래그가 켜져 있으면 다음 곡으로, 아니면 종료
			if atomic.SwapInt32(&musicSkipFlag, 0) == 1 {
				next = true
				continue
			}
			logger.Println("[music] stopped")
			return nil
		}
		next = true
	}
}

// musicRequest 는 본문 없이 POST 하고 musicPlayResp 로 디코드한다.
func musicRequest(url string) (musicPlayResp, error) {
	return musicRequestPayload(url, "{}")
}

func musicRequestPayload(url, body string) (musicPlayResp, error) {
	var pl musicPlayResp
	client := &http.Client{Timeout: 30 * time.Second}
	resp, err := client.Post(url, "application/json", strings.NewReader(body))
	if err != nil {
		return pl, err
	}
	defer resp.Body.Close()
	if err := json.NewDecoder(resp.Body).Decode(&pl); err != nil {
		return pl, err
	}
	return pl, nil
}

// musicStreamOnce 는 한 곡을 로봇 스피커로 스트리밍한다(ctx 취소 시 중간에 끊긴다).
func musicStreamOnce(ctx context.Context, base string, robot *vector.Vector, id int) error {
	streamClient := &http.Client{Timeout: 0}
	sresp, err := streamClient.Get(base + "/music/stream_pcm/" + strconv.Itoa(id))
	if err != nil {
		return err
	}
	defer sresp.Body.Close()

	vclient, err := robot.Conn.ExternalAudioStreamPlayback(ctx)
	if err != nil {
		return err
	}
	musicMu.Lock()
	musicVC = vclient
	muSkip := false
	_ = muSkip
	musicMu.Unlock()
	defer func() {
		musicMu.Lock()
		if musicVC == vclient {
			musicVC = nil
		}
		musicMu.Unlock()
	}()

	vclient.Send(&vectorpb.ExternalAudioStreamRequest{
		AudioRequestType: &vectorpb.ExternalAudioStreamRequest_AudioStreamPrepare{
			AudioStreamPrepare: &vectorpb.ExternalAudioStreamPrepare{
				AudioFrameRate: 16000,
				AudioVolume:    100,
			},
		},
	})
	buf := make([]byte, 1024)
	total := 0
	for {
		n, rerr := io.ReadFull(sresp.Body, buf)
		if n > 0 {
			chunk := make([]byte, 1024)
			copy(chunk, buf[:n])
			vclient.Send(&vectorpb.ExternalAudioStreamRequest{
				AudioRequestType: &vectorpb.ExternalAudioStreamRequest_AudioStreamChunk{
					AudioStreamChunk: &vectorpb.ExternalAudioStreamChunk{
						AudioChunkSizeBytes: 1024,
						AudioChunkSamples:   chunk,
					},
				},
			})
			total += n
			time.Sleep(32 * time.Millisecond)
			if ctx.Err() != nil {
				return ctx.Err()
			}
		}
		if rerr != nil {
			break
		}
	}
	vclient.Send(&vectorpb.ExternalAudioStreamRequest{
		AudioRequestType: &vectorpb.ExternalAudioStreamRequest_AudioStreamComplete{
			AudioStreamComplete: &vectorpb.ExternalAudioStreamComplete{},
		},
	})
	logger.Println("[music] finished (" + strconv.Itoa(total/32) + "ms)")
	return nil
}

// NextMusic 은 재생 중인 곡을 건너뛰고 다음 곡으로 넘긴다(트레이 메뉴용).
func NextMusic() bool {
	atomic.StoreInt32(&musicSkipFlag, 1)
	if StopMusic() {
		return true
	}
	atomic.StoreInt32(&musicSkipFlag, 0)
	return false
}
'''

# 1) DoPlayMusic 교체
t = KGSIM.read_text(encoding="utf-8", errors="replace")
shutil.copy2(KGSIM, KGSIM.with_suffix(".go.bak_auto_" + STAMP))
i, j = func_span(t, "func DoPlayMusic(robot *vector.Vector, query string, parent context.Context) error {")
t = t[:i] + NEW_PLAY + t[j:]
out["DoPlayMusic"] = "replaced"

# 2) 음성 중단/다음 분기 제거 → LLM 으로 넘김
old_stop = '''	if hasMusic && hasStop {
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
new_stop = '''	// 다음 곡·중단은 음성으로 받지 않는다(트레이 메뉴로만). LLM 이 답하게 둔다.
	if hasNext || hasStop {
		return false
	}
'''
if old_stop in t:
    t = t.replace(old_stop, new_stop, 1)
    out["voice_branches"] = "removed"
else:
    out["voice_branches"] = "anchor_missing"

# 3) musicSkipFlag + sync/atomic import
if "musicSkipFlag" not in t:
    t = t.replace('var (\n\tmusicMu     sync.Mutex',
                  'var (\n\tmusicSkipFlag int32\n\tmusicMu      sync.Mutex', 1)
    if '"sync/atomic"' not in t:
        t = t.replace('\t"sync"\n', '\t"sync"\n\t"sync/atomic"\n', 1)
    out["flag"] = "added"
else:
    out["flag"] = "already"

KGSIM.write_text(t, encoding="utf-8")
compile_ok = True
out["kgsim_bytes"] = len(t)

# 4) webserver.go 라우트
w = WS.read_text(encoding="utf-8", errors="replace")
if "next_music" not in w:
    shutil.copy2(WS, WS.with_suffix(".go.bak_next_" + STAMP))
    old_case = '''	case "stop_music":
		stopped := ttr.StopMusic()
		fmt.Fprintf(w, "{\\"ok\\": true, \\"stopped\\": %t}", stopped)'''
    new_case = old_case + '''
	case "next_music":
		ok := ttr.NextMusic()
		fmt.Fprintf(w, "{\\"ok\\": %t}", ok)'''
    if old_case in w:
        w = w.replace(old_case, new_case, 1)
        WS.write_text(w, encoding="utf-8")
        out["ws_route"] = "added"
    else:
        out["ws_route"] = "anchor_missing"
else:
    out["ws_route"] = "already"

print(json.dumps(out, ensure_ascii=False, indent=1))
