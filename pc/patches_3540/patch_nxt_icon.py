# -*- coding: utf-8 -*-
"""3540 오버레이: '다음 곡' 카드에 ⏭ 아이콘을 벡터로 그려 넣는다."""
import time
import shutil
import py_compile

TARGETS = [
    "D:/Ai_Model/MichelVoice_Portable/overlay/app/voice_overlay.py",
    "D:/Ai_Model/MichelVoice_Portable/source/overlay/app/voice_overlay.py",
    "D:/Ai_Model/_cleanup_20261204/SpeechToSpeech/overlay/app/voice_overlay.py",
]

ANCHOR = "        # ICON LABELS: 아이콘 아래 11px 이름 (항상 표시)"

NEW = '''        # 다음 곡 아이콘(⏭) — 재생 중이면 초록, 아니면 회색
        if NXT_BTN.top() > 0:
            _ncol = QColor(110, 240, 170) if self._music_on() else QColor(150, 168, 186)
            p.save()
            p.setPen(Qt.NoPen)
            p.setBrush(_ncol)
            _bx, _by = NXT_BTN.left(), NXT_BTN.top()
            _pp = QPainterPath()
            _pp.moveTo(_bx + 6, _by + 9)
            _pp.lineTo(_bx + 15, _by + 16)
            _pp.lineTo(_bx + 6, _by + 23)
            _pp.closeSubpath()
            _pp.moveTo(_bx + 15, _by + 9)
            _pp.lineTo(_bx + 24, _by + 16)
            _pp.lineTo(_bx + 15, _by + 23)
            _pp.closeSubpath()
            p.drawPath(_pp)
            p.drawRect(QRectF(_bx + 24, _by + 9, 2.5, 14))
            p.restore()

'''

for p in TARGETS:
    t = open(p, encoding="utf-8").read()
    if "다음 곡 아이콘" in t:
        print("이미 적용:", p)
        continue
    i = t.index(ANCHOR)
    shutil.copy2(p, p + ".bak_nxticon_" + time.strftime("%Y%m%d_%H%M%S"))
    t = t[:i] + NEW + t[i:]
    open(p, "w", encoding="utf-8", newline="").write(t)
    py_compile.compile(p, doraise=True)
    print("적용 OK:", p.split("/")[-3], "/", p.split("/")[-1])

# QPainterPath 가 실제로 import 되어 있는지 확인
t = open(TARGETS[0], encoding="utf-8").read()
print("QPainterPath import:", "QPainterPath" in t[:3000])
