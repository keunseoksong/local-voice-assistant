/* 음악 재생 위젯 (폰 PWA)
 *
 * 설계: 곡 선택은 서버(bc-250 브리지)가 한다. 이 파일은
 *   - /api/music/now 를 폴링해 "새 곡"이 생기면 재생하고
 *   - 곡이 끝나면 /next 로 다음 곡을 이어 받아 계속 재생하고
 *   - 페이지가 말하는 중(speechSynthesis.speaking)에는 볼륨을 낮춘다(ducking).
 * 음성 명령("음악 틀어줘")은 채팅 경로가 처리하므로 여기서 파싱하지 않는다.
 */
(() => {
  const BASE = (() => {
    let p = location.pathname;
    if (!p.endsWith("/")) p += "/";
    return p.replace(/lite\/$/, "");
  })();
  const TOKEN = (() => { try { return localStorage.getItem("michel.token") || ""; } catch (e) { return ""; } })();
  const AUTH = TOKEN ? { "X-Voice-Token": TOKEN } : {};
  const el = document.getElementById("music");
  const btn = document.getElementById("musBtn");
  if (!el || !btn) return;

  const HIGH = 1.0, LOW = 0.22;
  let curId = 0, wantPlaying = false, triedLow = false, pollTimer = null;
  // 발화가 끝난 뒤 곡을 시작하기 위한 대기 상태(브리지가 주는 play_at = 예상 발화 종료 시각).
  let pending = null, pendTimer = null, spokeSeen = false;
  let stopUntil = 0;   // 정지 직후 자동 재생 방지(쿨다운)
  let seenId = 0;      // 이미 본 곡 id(첫 조회는 무시 — 앱 재시작 시 자동재생 방지)
  let lastPlayAt = 0;  // 브리지 play_at(ms) 중 마지막으로 처리한 값 — 같은 곡 재요청 판별
  let forceTimer = null, startWatch = null;

  function isPlaying() {
    try { return !el.paused && !el.ended && !!el.src; } catch (e) { return false; }
  }
  // 버튼 불빛은 **실제 재생 여부**만 본다 — 대기(pending) 때문에 켜진 채 남지 않게.
  function setBtn() {
    btn.textContent = "음악";
    const on = isPlaying();
    btn.classList.toggle("on", on);
    btn.title = on ? "음악 정지" : "음악 재생";
    try { setNextBtn(); } catch (e) {}
  }
  el.addEventListener("waiting", () => { try { window.michelNote && window.michelNote({ ev: "mus_waiting", id: curId }); } catch (e) {} });
  el.addEventListener("stalled", () => { try { window.michelNote && window.michelNote({ ev: "mus_stalled", id: curId, t: Math.round(el.currentTime) }); } catch (e) {} });
  el.addEventListener("canplay", () => { try { window.michelNote && window.michelNote({ ev: "mus_canplay", id: curId }); } catch (e) {} });
  el.addEventListener("error", () => { try { window.michelNote && window.michelNote({ ev: "mus_error", id: curId, code: (el.error && el.error.code) || 0 }); } catch (e) {} });
  el.addEventListener("play", setBtn);
  el.addEventListener("pause", setBtn);
  el.addEventListener("ended", setBtn);

  async function api(method, path, body) {
    const opt = { method, headers: { ...AUTH } };
    if (body !== undefined) {
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
    const r = await fetch(BASE + "api/music" + path, opt);
    const txt = await r.text();
    try { return JSON.parse(txt); } catch (e) { return { ok: false, raw: txt.slice(0, 200) }; }
  }

  // 화면 잠금·앱 전환으로 페이지가 다시 로드돼도 '처음부터'가 아니라 이어서 재생한다.
  const POSKEY = "michel.music.pos";
  function savePos() {
    if (!curId || !el.src || el.paused) return;
    try { localStorage.setItem(POSKEY, JSON.stringify({ id: curId, t: el.currentTime })); } catch (e) {}
  }
  function savedPos(id) {
    try {
      const s = JSON.parse(localStorage.getItem(POSKEY) || "null");
      if (s && s.id === id) return Math.max(0, Number(s.t) || 0);
    } catch (e) {}
    return 0;
  }
  setInterval(savePos, 2000);
  el.addEventListener("timeupdate", () => { if (el.currentTime > 10) savePos(); });
  document.addEventListener("pagehide", savePos);
  document.addEventListener("visibilitychange", () => { if (document.hidden) savePos(); });

  // notBefore(ms epoch)가 미래면 그때까지 기다린다 — 비서의 말과 곡이 겹치지 않게.
  // 폰은 자기 TTS가 끝나는 순간을 알기 때문에, 발화가 먼저 끝나면 flushPending()이 앞당긴다.
  function play(id, notBefore, fromStart) {
    if (!id) return;
    if (Number(notBefore) > 0) lastPlayAt = Number(notBefore);   // 재요청 판별 기준점
    // 새 요청(사용자가 방금 시킨 곡)은 **처음부터** — 저장된 위치를 버린다.
    if (fromStart) {
      try {
        const s = JSON.parse(localStorage.getItem(POSKEY) || "null");
        if (s && s.id === id) localStorage.removeItem(POSKEY);
      } catch (e) {}
    }
    // ① 이미 이 곡을 물고 있으면 다시 load() 하지 않는다.
    //    (load() 는 진행 중인 play() 약속을 AbortError 로 취소시켜 '재생 불가' 루프를 만든다)
    if (curId === id && el.getAttribute("src")) {
      seenId = id;
      pending = null;
      clearTimeout(pendTimer); clearTimeout(forceTimer);
      wantPlaying = true;
      if (fromStart) { try { el.currentTime = 0; } catch (e) {} }
      if (!isPlaying()) el.play().catch(() => {});
      setBtn();
      return;
    }
    curId = id;
    seenId = id;      // ② 폴링(tick)이 같은 곡을 처음부터 다시 틀지 못하게 고정
    triedLow = false;
    clearTimeout(pendTimer);
    const at = Number(notBefore) || 0;
    const delay = at ? Math.max(0, at - Date.now()) : 0;
    const start = () => {
      // 비서(서버 TTS)이 아직 말하는 중이면 곡을 미룬다 — 말이 끝나면 flushPending()이 시작
      if (window.michelTTSIsSpeaking && window.michelTTSIsSpeaking()) {
        pending = { id: id, at: 0 };
        spokeSeen = true;
        try { window.michelNote && window.michelNote({ ev: "mus_wait", id: id }); } catch (e) {}
        clearTimeout(forceTimer);
        forceTimer = setTimeout(() => {          // 40초 넘으면 그냥 시작(교착 방지)
          if (pending && pending.id === id) {
            try { window.michelNote && window.michelNote({ ev: "mus_force", id: id }); } catch (e) {}
            flushPending();
          }
        }, 40000);
        return;
      }
      pending = null;
      clearTimeout(forceTimer);
      const resume = fromStart ? 0 : savedPos(id);
      // 이전 곡의 버퍼가 남아 있으면 WebView 가 그 소리를 계속 낸다(실측).
      // → 소스 속성을 지우고 load() 로 파이프라인을 끊은 뒤 새 소스를 건다.
      try { el.pause(); } catch (e) {}
      try { el.removeAttribute("src"); el.load(); } catch (e) {}
      el.src = BASE + "api/music/stream/" + id;
      if (resume > 3) {
        el.addEventListener("loadedmetadata", () => {
          try { el.currentTime = resume; } catch (e) {}
        }, { once: true });
      }
      el.volume = ((window.speechSynthesis && speechSynthesis.speaking) || (window.michelTTSIsSpeaking && window.michelTTSIsSpeaking())) ? LOW : HIGH;
      try {
        window.michelNote && window.michelNote({ ev: "mus_start", id: curId,
          src: String(el.src || "").slice(-18), t: Math.round(el.currentTime || 0) });
      } catch (e) {}
      const p = el.play();
      if (p && p.catch) {
        p.catch((err) => {
          const name = (err && err.name) || "";
          // ③ 새 load 로 대체된 요청은 정상 동작 — '차단'으로 오해해 재시도 루프를 만들지 않는다
          if (name === "AbortError") return;
          try { window.michelNote && window.michelNote({ ev: "mus_blocked", id: curId, reason: name }); } catch (e) {}
          pending = { id: id, at: 0, blocked: true };
          setBtn();
        });
      }
      wantPlaying = true;
      setBtn();
      clearTimeout(startWatch);
      startWatch = setTimeout(() => {
        // 이미 48k 로 받고 있으므로 '화질 낮추기' 재시도는 금물 — 받던 데이터를 버린다.
        // 아직 시작 전이면 로그만 남기고 네트워크가 채워지길 기다린다.
        if (el.paused || el.currentTime < 0.2) {
          try { window.michelNote && window.michelNote({ ev: "mus_slow", id: id, buf: Math.round(el.buffered && el.buffered.length ? el.buffered.end(0) : 0) }); } catch (e) {}
        }
      }, 12000);
    };
    wantPlaying = true;
    setBtn();
    if (delay < 80) { start(); return; }
    pending = { id: id, at: at };
    spokeSeen = false;
    pendTimer = setTimeout(() => { if (pending && pending.id === id) start(); }, delay);
  }

  function flushPending() {
    if (!pending || pending.blocked) return;   // 차단된 요청은 자동 재시도하지 않는다
    clearTimeout(pendTimer);
    const id = pending.id;
    pending = null;
    play(id, 0);
  }

  function flash(msg) {
    const w = document.getElementById("bWarn");
    if (!w) return;
    w.textContent = "🎵 " + msg;
    w.classList.add("show");
    setTimeout(() => w.classList.remove("show"), 4000);
  }

  // 원본이 원격 대역폭에서 버벅이면 저비트레이트(AAC)로 한 번 재시도한다.
  // 'stalled' 로 화질을 바꾸면 이미 받은 데이터를 버리고 처음부터 다시 받는다 → 오류일 때만.
  el.addEventListener("error", maybeLow);
  function maybeLow() {
    if (triedLow || !curId) return;
    triedLow = true;
    el.src = BASE + "api/music/stream/" + curId + "?q=low";
    el.play().catch(() => {});
  }

  // 곡이 끝나면 다음 곡을 이어서 받아 계속 재생한다.
  el.addEventListener("ended", async () => {
    seenId = 0;                       // 다음 곡 id 를 새 곡으로 인식시키기 위해 초기화
    let d = await api("POST", "/next");
    if (!d || !d.ok) {
      await new Promise((r) => setTimeout(r, 3000));
      d = await api("POST", "/next");
    }
    if (d && d.ok && d.id) play(d.id);
    else flash("다음 곡을 못 받았어");
  });

  // 정지 = 완전 폐기. 일시정지로 두면 다음 요청 때 이전 곡이 그 위치에서 이어져 나온다.
  function discard() {
    pending = null;
    clearTimeout(pendTimer);
    clearTimeout(forceTimer);
    try { el.pause(); } catch (e) {}
    try { el.removeAttribute("src"); el.load(); } catch (e) {}   // 소스부터 제거
    try { localStorage.removeItem(POSKEY); } catch (e) {}        // 저장 위치 삭제
    curId = 0;
    seenId = 0;
    lastPlayAt = Date.now();   // 지난 play_at 이 '새 요청'으로 오인되지 않게
    wantPlaying = false;
    triedLow = false;
    stopUntil = Date.now() + 20000;
    setBtn();
  }

  async function tick() {
    if (hardMute) return;
    if (document.hidden && el.paused && !pending) { return; }
    setBtn();
    // 주의: stopUntil(정지 직후 20초)은 아래 '새 요청' 판정보다 먼저 return 하면 안 된다.
    //       정지 → 같은 곡 재요청이 통째로 무시되던 사고. 자동 '재개'에만 적용한다.
    const d = await api("GET", "/now");
    if (!d || !d.ok) return;

    const owner = d.owner || "";
    const mine = !owner || owner === "phone";
    if (!d.id || !mine) {
      pending = null;
      clearTimeout(pendTimer);
      if (!el.paused) el.pause();
      wantPlaying = false;
      setBtn();
      return;
    }

    const pa = d.play_at ? Number(d.play_at) * 1000 : 0;
    const fresh = pa > 0 && Date.now() - pa < 30000;   // 방금 브리지가 만든 요청

    // ① 새 요청(같은 곡 재요청 포함) — play_at 이 이전보다 확실히 나중이면 무조건 시작.
    //    정지 쿨다운·seenId 를 모두 무시한다(사용자가 방금 시킨 일이므로).
    if (fresh && d.playing && pa > lastPlayAt + 800) {
      lastPlayAt = pa;
      stopUntil = 0;
      seenId = d.id;
      try { window.michelNote && window.michelNote({ ev: "mus_newreq", id: d.id }); } catch (e) {}
      play(d.id, pa, true);
      return;
    }

    // ② 앱을 새로 켰을 때 브리지에 남아있는 '지난 곡'은 자동재생하지 않는다.
    if (seenId === 0) {
      seenId = d.id;
      return;
    }
    if (d.id === seenId || d.id === curId) {
      if (pending && pending.id === d.id) return;
      if (!el.getAttribute("src") && d.playing && fresh) {
        play(d.id, pa);
        return;
      }
      if (el.paused && wantPlaying && !pending && !el.ended
          && Date.now() >= stopUntil) el.play().catch(() => {});
      return;
    }

    // ③ 새 곡이 생겼다 → 발화가 끝난 뒤 시작
    seenId = d.id;
    if (pending) return;
    play(d.id, pa);
  }

  // 발화 감시 2역할: ① 시작 대기 중인 곡은 발화가 끝나는 순간 시작 ② 재생 중에는 볼륨을 낮춘다(덕킹).
  setInterval(() => {
    const ss = window.speechSynthesis;
    const speak = !!(ss && (ss.speaking || ss.pending)) ||
      !!(window.michelTTSIsSpeaking && window.michelTTSIsSpeaking());
    if (pending) {
      if (speak) spokeSeen = true;
      else if (spokeSeen && !pending.blocked) flushPending();     // 비서의 말이 끝났다 → 곡 시작
      return;
    }
    if (!el.src) return;
    el.volume = speak ? LOW : HIGH;
  }, 400);

  btn.addEventListener("click", async () => {
    if (isPlaying() || pending || wantPlaying) {
      discard();                        // 완전 폐기(소스·위치·상태)
      await api("POST", "/stop");
      return;
    }
    stopUntil = 0;
    const d = await api("POST", "/play", {});
    if (d && d.ok) play(d.id, d.play_at ? Number(d.play_at) * 1000 : 0);
    else flash((d && d.line) || "지금은 곡이 없어");
  });

  // 페이지 음소거(🔇)면 음악도 멈춘다 — 소리 버튼 하나로 전부 조용해져야 한다.
  let muteWatch = false;
  function isPageMuted() {
    const b = document.getElementById("mute");
    return !b || (b.textContent || "").indexOf("🔇") >= 0;
  }
  setInterval(() => {
    const m = isPageMuted();
    if (m && !muteWatch) {
      muteWatch = true; el.muted = true;
      discard();
      api("POST", "/stop");
    }
    else if (!m && muteWatch) { muteWatch = false; el.muted = false; }
  }, 400);

  // 음소거 버튼: 음악 정지 + 페이지 TTS 정지. 다시 누르면 해제.
  let hardMute = false;
  const mb = document.getElementById("muteBtn");
  if (mb) {
    mb.addEventListener("click", async () => {
      hardMute = !hardMute;
      mb.classList.toggle("on", hardMute);
      mb.textContent = hardMute ? "해제" : "음소거";
      if (hardMute) {
        pending = null;
        clearTimeout(pendTimer);
        el.pause(); wantPlaying = false; setBtn();
        try { if (window.speechSynthesis) speechSynthesis.cancel(); } catch (e) {}
        await api("POST", "/stop");
      }
    });
  }

  // ── 다음 곡 (2칸 폭 버튼) — 재생 중일 때만 활성 표시 ──────────
  const nextBtn = document.getElementById("musNext");
  function setNextBtn() {
    if (!nextBtn) return;
    const on = isPlaying();
    nextBtn.classList.toggle("ready", on);
    nextBtn.title = on ? "다음 곡" : "음악이 재생 중일 때 쓸 수 있어요";
  }
  setNextBtn();
  if (nextBtn) {
    nextBtn.addEventListener("click", async () => {
      if (nextBtn.classList.contains("busy")) return;
      nextBtn.classList.add("busy");
      try {
        const d = await api("POST", "/next");
        if (d && d.ok && d.id) {
          play(d.id, 0, true);
          try { window.michelNote && window.michelNote({ ev: "mus_next", id: d.id }); } catch (e) {}
        } else {
          nextBtn.title = "재생 중이 아니에요";
        }
      } catch (e) {
      } finally {
        setTimeout(() => nextBtn.classList.remove("busy"), 400);
      }
    });
  }

  setBtn();
  pollTimer = setInterval(tick, 2000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
  let suspended = false;
  window.michelMusic = {
    play, api,
    stop: () => api("POST", "/stop"),
    // 녹음 중에는 재생을 잠시 멈춰 업로드 대역을 확보한다
    suspend: () => { try { if (isPlaying()) { el.pause(); suspended = true; } } catch (e) {} },
    resume: () => { try { if (suspended) { suspended = false; el.play().catch(() => {}); } } catch (e) {} },
  };
})();
