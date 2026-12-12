# -*- coding: utf-8 -*-
"""3540 오버레이 버튼을 폰 PWA 스타일 카드(3×3)로 전환."""
import os
import shutil
import time
import py_compile

P = "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py"
src = open(P, encoding="utf-8").read()
bak = P + ".bak_cards_" + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(P, bak)
print("backup:", os.path.basename(bak))

# ── 1) 창 높이 756 ──
assert "W, H = 380, 722" in src, "W,H 원본 불일치"
src = src.replace("W, H = 380, 722", "W, H = 380, 756")

# ── 2) 3x3 카드 그리드 + 버튼 9개 ──
start = src.index("_ICON_SIZE = 32")
endtok = "MUS_BTN = _btn(3, 1)"
end = src.index(endtok) + len(endtok)
new_grid = '''_ICON_SIZE = 32
_ICON_COLS = 3
_ICON_MARGIN = 10
_ICON_GAP = 6
_ICON_CELL = (W - 2 * _ICON_MARGIN) / _ICON_COLS       # 120
_CARD_W = _ICON_CELL - _ICON_GAP                       # 114
_CARD_H = 40
_ICON_ROW1 = H - 138                 # 618
_ICON_ROW2 = H - 94                  # 662
_ICON_ROW3 = H - 50                  # 706
_ROW_Y = (_ICON_ROW1, _ICON_ROW2, _ICON_ROW3)


def _card(col, row):
    """버튼 카드(둥근 사각형) — 폰 PWA 처럼 아이콘·이름이 카드 안에 들어간다."""
    return QRectF(_ICON_MARGIN + col * _ICON_CELL + _ICON_GAP / 2.0,
                  _ROW_Y[row] - 3, _CARD_W, _CARD_H)


def _btn(col, row):
    """카드 안쪽 아이콘 상자(32x32) — 기존 벡터 아이콘 그리기가 이 좌표를 쓴다."""
    c = _card(col, row)
    return QRectF(c.left() + 7, c.top() + 4, _ICON_SIZE, _ICON_SIZE)


def _hit(col, row):
    # 카드 전체가 클릭 영역 — 아이콘·글자 어디를 눌러도 동작한다.
    return _card(col, row)


MUTE_BTN = _btn(0, 0)      # 스피커 음소거
MIC_BTN = _btn(1, 0)       # 마이크 on/off
MEET_BTN = _btn(2, 0)      # 회의록
TR_BTN = _btn(0, 1)        # 번역
RD_BTN = _btn(1, 1)        # 낭독기
PHT_BTN = _btn(2, 1)       # 사진 번역
PHD_BTN = _btn(0, 2)       # 사진 설명
MUS_BTN = _btn(1, 2)       # 음악 재생/정지
NXT_BTN = _btn(2, 2)       # 다음 곡
CARDS = ((0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1), (0, 2), (1, 2), (2, 2))'''
src = src[:start] + new_grid + src[end:]

# ── 3) 카드 배경 그리기 ──
i0 = src.index("        # 버튼 카드 배경")
tok = "        p.setBrush(Qt.NoBrush)"
i1 = src.index(tok, i0) + len(tok)
new_cards = '''        # 버튼 카드 배경 (폰 PWA 스타일: 둥근 사각형 안에 아이콘 + 이름)
        _m_on = self._music_on()
        for _cc, _rr in CARDS:
            _card_r = _card(_cc, _rr)
            if _card_r.top() < 0:
                continue
            if (_cc, _rr) == (1, 2) and _m_on:          # 음악 재생 중
                p.setPen(QPen(QColor(255, 120, 180, 205), 1.4))
                p.setBrush(QColor(255, 120, 180, 36))
            elif (_cc, _rr) == (2, 2):                  # 다음 곡
                p.setPen(QPen(QColor(87, 209, 160, 175), 1.2))
                p.setBrush(QColor(87, 209, 160, 26))
            else:
                p.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
                p.setBrush(QColor(255, 255, 255, 13))
            p.drawRoundedRect(_card_r, 10, 10)
        p.setBrush(Qt.NoBrush)'''
src = src[:i0] + new_cards + src[i1:]

# ── 4) 클릭 처리 ──
i0 = src.index("        if _hit(3, 1).contains(pt):")
i1 = src.index("        if LOG_RECT.contains(pt):", i0)
new_clicks = '''        if _hit(1, 2).contains(pt):
            self.toggle_music()
            e.accept()
            return
        if _hit(2, 2).contains(pt):
            self.next_music()
            e.accept()
            return
        if _hit(0, 0).contains(pt):
            self.toggle_mute()
            e.accept()
            return
        if _hit(1, 0).contains(pt):
            self.toggle_mic()
            e.accept()
            return
        if _hit(2, 0).contains(pt):
            self.open_meeting_window()
            e.accept()
            return
        if _hit(0, 1).contains(pt):
            self.open_translate_window()
            e.accept()
            return
        if _hit(1, 1).contains(pt):
            self.open_reader_window()
            e.accept()
            return
        if _hit(2, 1).contains(pt):
            self.pick_photo("translate")
            e.accept()
            return
        if _hit(0, 2).contains(pt):
            self.pick_photo("describe")
            e.accept()
            return
'''
src = src[:i0] + new_clicks + src[i1:]

# ── 5) 호버 좌표 ──
i0 = src.index("            hv = _hit(0, 0).contains(pt)")
i1 = src.index("            hp3 = PHS_BTN.contains(pt)", i0)
new_hover = '''            hv = _hit(0, 0).contains(pt)
            hm = _hit(2, 0).contains(pt)
            ht = _hit(0, 1).contains(pt)
            hr = _hit(1, 1).contains(pt)
            hp1 = _hit(2, 1).contains(pt)
            hp2 = _hit(0, 2).contains(pt)
'''
src = src[:i0] + new_hover + src[i1:]

# ── 6) 라벨 목록에 '다음 곡' ──
src = src.replace("            (MUS_BTN, '음악'),\n",
                  "            (MUS_BTN, '음악'),\n            (NXT_BTN, '다음 곡'),\n", 1)

# ── 7) next_music 메서드 ──
anchor = "    def mousePressEvent(self, e):"
method = '''    def next_music(self):
        """다음 곡 — 브리지 /music/next 호출(브리지가 곡을 새로 골라준다)."""
        import threading
        import urllib.request as _u

        def _run():
            try:
                req = _u.Request("http://<BC250>:8778/music/next", method="POST",
                                 data=b"{}", headers={"Content-Type": "application/json"})
                _u.urlopen(req, timeout=15).read()
            except Exception:
                pass
            try:
                self.update()
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

'''
src = src.replace(anchor, method + anchor, 1)

open(P, "w", encoding="utf-8", newline="").write(src)
py_compile.compile(P, doraise=True)
print("PATCH OK — 컴파일 통과")
for k in ("W, H = 380, 756", "_ICON_COLS = 3", "NXT_BTN = _btn(2, 2)",
          "def next_music", "(NXT_BTN, '다음 곡')", "_hit(2, 2)"):
    print("  ", k, "→", src.count(k), "회")
