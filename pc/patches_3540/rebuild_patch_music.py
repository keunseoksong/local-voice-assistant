import pathlib
import shutil
import time

P = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\ttr\kgsim_cmds.go")
BAK_DIR = P.parent
cands = sorted(BAK_DIR.glob("kgsim_cmds.go.bak_auto_*"))
print("백업 후보:", [c.name for c in cands])
if not cands:
    raise SystemExit("원본 백업 없음")
orig = cands[0]
shutil.copy2(orig, P)
t = P.read_text(encoding="utf-8", errors="replace")
print("복원 from", orig.name, "bytes", len(t))
for fn in ("HandleMusicCommand", "DoPlayMusic", "StopMusic", "musicServerCmd", "musicRobot"):
    print("  has", fn, ("func " + fn) in t)


def func_span(text, sig):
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


NEW_PLAY = '''func DoPlayMusic(robot *vector.Vector, query string, parent context.Context) error {
	defer clearMusicCancel()
	base := musicServerBase()

	next := false
	for {
		if parent.Err() != nil {
			return nil
		}
		var pl musicPlayResp
		var err error
		if next {
			pl, err = musicRequest(base + "/music/next")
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

		tctx, tcancel := context.WithCancel(parent)
		setMusicCancel(tcancel)
		serr := musicStreamOnce(tctx, base, robot, pl.ID)
		interrupted := tctx.Err() != nil
		tcancel()
		if serr != nil && !interrupted {
			logger.Println("[music] stream error: " + serr.Error())
		}
		if interrupted {
			if atomic.SwapInt32(&musicSkipFlag, 0) == 1 {
				next = true
				continue
			}
			logger.Println("[music] stopped")
			return nil
		}
		if parent.Err() != nil {
			return nil
		}
		next = true
	}
}

// musicRequest 는 본문 없이 POST 하고 musicPlayResp 로 디코드한다.
func musicRequest(url string) (musicPlayResp, error) { return musicRequestPayload(url, "{}") }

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

i, j = func_span(t, "func DoPlayMusic(robot *vector.Vector, query string, parent context.Context) error {")
t = t[:i] + NEW_PLAY + t[j:]

# 음성 중단/다음 분기 제거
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
print("voice branches:", "replaced" if OLD in t else "ANCHOR MISSING")
t = t.replace(OLD, NEW, 1)

# var 블록 + import
if "musicSkipFlag int32" not in t:
    t = t.replace("var (\n\tmusicMu     sync.Mutex",
                  "var (\n\tmusicSkipFlag int32\n\tmusicMu      sync.Mutex", 1)
if '"sync/atomic"' not in t:
    t = t.replace('\t"sync"\n', '\t"sync"\n\t"sync/atomic"\n', 1)

shutil.copy2(P, P.with_suffix(".go.bak_final_" + time.strftime("%Y%m%d_%H%M%S")))
P.write_text(t, encoding="utf-8")

print("--- 결과 검증 ---")
for fn in ("HandleMusicCommand", "DoPlayMusic", "StopMusic", "musicServerCmd", "musicRobot",
           "musicRequest", "musicStreamOnce", "NextMusic"):
    print("  ", fn, ("func " + fn) in t)
print("flag:", "musicSkipFlag int32" in t, "| atomic import:", '"sync/atomic"' in t)
print("bytes:", len(t))
