import pathlib
import shutil
import time

P = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\ttr\kgsim_cmds.go")
t = P.read_text(encoding="utf-8", errors="replace")
stamp = time.strftime("%Y%m%d_%H%M%S")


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
	atomic.StoreInt32(&musicStopFlag, 0)
	defer clearMusicCancel()
	base := musicServerBase()

	// 스트림은 세션당 한 번만 연다. 로봇은 닫힌 스트림을 곧바로 다시 열면 무시하기 때문이다.
	vclient, err := robot.Conn.ExternalAudioStreamPlayback(parent)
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

	next := false
	for {
		if atomic.LoadInt32(&musicStopFlag) == 1 {
			logger.Println("[music] stopped")
			return nil
		}
		var pl musicPlayResp
		if next {
			pl, err = musicRequest(base + "/music/next")
		} else {
			payload, _ := json.Marshal(map[string]string{"query": query})
			pl, err = musicRequestPayload(base+"/music/play", string(payload))
		}
		if err != nil {
			logger.Println("[music] pick error: " + err.Error())
			return err
		}
		if !pl.OK || pl.ID == 0 {
			logger.Println("[music] no track returned")
			return errors.New("no track")
		}
		logger.Println("[music] selected: " + pl.Title + " / " + pl.Artist)

		streamClient := &http.Client{Timeout: 0}
		sresp, gerr := streamClient.Get(base + "/music/stream_pcm/" + strconv.Itoa(pl.ID))
		if gerr != nil {
			logger.Println("[music] stream open error: " + gerr.Error())
			time.Sleep(500 * time.Millisecond)
			next = true
			continue
		}
		logger.Println("[music] streaming id=" + strconv.Itoa(pl.ID))

		buf := make([]byte, 1024)
		total := 0
		skipped := false
		for {
			if atomic.LoadInt32(&musicStopFlag) == 1 {
				sresp.Body.Close()
				logger.Println("[music] stopped")
				return nil
			}
			if atomic.LoadInt32(&musicSkipFlag) == 1 {
				atomic.StoreInt32(&musicSkipFlag, 0)
				sresp.Body.Close()
				skipped = true
				break
			}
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
			}
			if rerr != nil {
				sresp.Body.Close()
				break
			}
		}
		if skipped {
			logger.Println("[music] skipped after " + strconv.Itoa(total/32) + "ms")
		} else {
			logger.Println("[music] finished (" + strconv.Itoa(total/32) + "ms)")
		}
		next = true
		time.Sleep(150 * time.Millisecond)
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

// NextMusic 은 스트림은 유지한 채 다음 곡으로 넘긴다(트레이 메뉴용).
func NextMusic() bool {
	musicMu.Lock()
	playing := musicVC != nil
	musicMu.Unlock()
	if !playing {
		return false
	}
	atomic.StoreInt32(&musicSkipFlag, 1)
	return true
}
'''

NEW_STOP = '''func StopMusic() bool {
	atomic.StoreInt32(&musicStopFlag, 1)
	musicMu.Lock()
	defer musicMu.Unlock()
	stopped := false
	if musicVC != nil {
		musicVC.Send(&vectorpb.ExternalAudioStreamRequest{
			AudioRequestType: &vectorpb.ExternalAudioStreamRequest_AudioStreamComplete{
				AudioStreamComplete: &vectorpb.ExternalAudioStreamComplete{},
			},
		})
		musicVC.CloseSend()
		musicVC = nil
		stopped = true
	}
	if musicCancel != nil {
		musicCancel()
		musicCancel = nil
		stopped = true
	}
	if stopped {
		logger.Println("[music] stopped by user (stream closed)")
	}
	return stopped
}
'''

# DoPlayMusic 교체 (musicStreamOnce/NextMusic 헬퍼 포함 구간까지)
i, j = func_span(t, "func DoPlayMusic(robot *vector.Vector, query string, parent context.Context) error {")
t = t[:i] + NEW_PLAY + t[j:]

# 이전 패치가 남긴 헬퍼들 정리
for sig in ("func musicStreamOnce(", "func NextMusic() bool {"):
    if sig in t:
        a, b = func_span(t, sig)
        t = t[:a] + t[b:]
        t = t.replace("\n\n\n", "\n\n")

# StopMusic 교체
i, j = func_span(t, "func StopMusic() bool {")
t = t[:i] + NEW_STOP + t[j:]

# musicStopFlag 선언
if "musicStopFlag int32" not in t:
    t = t.replace("var (\n\tmusicSkipFlag int32",
                  "var (\n\tmusicStopFlag int32\n\tmusicSkipFlag int32", 1)

shutil.copy2(P, P.with_suffix(".go.bak_single_" + stamp))
P.write_text(t, encoding="utf-8")

print("--- 검증 ---")
for fn in ("DoPlayMusic", "StopMusic", "NextMusic", "HandleMusicCommand", "musicServerCmd",
           "musicRequest", "musicRequestPayload"):
    print(" ", fn, ("func " + fn) in t)
print("musicStreamOnce 제거:", "func musicStreamOnce(" not in t)
print("flags:", "musicStopFlag int32" in t, "musicSkipFlag int32" in t)
print("600ms 제거:", "time.Sleep(600 * time.Millisecond)" not in t)
print("bytes:", len(t))
