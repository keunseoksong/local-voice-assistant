import pathlib
import shutil
import time

KGSIM = pathlib.Path(r"D:\Ai_Model\Vector_Wire_pod\원본\wire-pod-1218\chipper\pkg\wirepod\ttr\kgsim_cmds.go")
t = KGSIM.read_text(encoding="utf-8", errors="replace")
stamp = time.strftime("%Y%m%d_%H%M%S")

NEW = '''func DoPlayMusic(robot *vector.Vector, query string, parent context.Context) error {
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

		// 곡마다 새 컨텍스트 — 스킵/중단은 이 곡에만 적용된다.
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
				continue          // 다음 곡으로
			}
			logger.Println("[music] stopped")
			return nil
		}
		if parent.Err() != nil {
			return nil
		}
		next = true               // 자연 종료 → 다음 곡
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

start = t.index("func DoPlayMusic(robot *vector.Vector, query string, parent context.Context) error {")
# 함수 끝: "// NextMusic" 앞까지(이전 패치가 NextMusic 을 그 뒤에 붙였다)
end = t.index("// StopMusic immediately", start) if "// StopMusic immediately" in t[start:] else None
if end is None:
    end = t.index("func StopMusic", start)

old_block = t[start:end]
shutil.copy2(KGSIM, KGSIM.with_suffix(".go.bak_percurl_" + stamp))
t = t[:start] + NEW + "\n" + t[end:]
KGSIM.write_text(t, encoding="utf-8")
print("replaced bytes:", len(old_block), "->", len(NEW))
print("per-track ctx:", "tctx, tcancel := context.WithCancel(parent)" in t)
