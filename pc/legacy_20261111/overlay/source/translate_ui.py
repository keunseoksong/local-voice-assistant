# -*- coding: utf-8 -*-
r"""양방향 번역 창 — 좌: 한국어 / 우: 中文.

창이 뜨면 ASR 준비가 자동 시작되고, 준비되면 '번역 시작'이 활성화된다.
왼쪽/오른쪽 어느 쪽에서 말해도 자동으로 판별해 반대쪽에 번역을 표시한다.
"""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QLinearGradient
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QTextBrowser, QSizePolicy, QComboBox)

REC = QColor(255, 92, 112)
WARM = QColor(255, 176, 64)
OK = QColor(92, 224, 140)
BLUE = QColor(126, 200, 255)


class LevelBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = 0.0
        self.active = False
        self.setFixedHeight(10)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_level(self, v: float) -> None:
        self.level = self.level * 0.6 + max(0.0, min(1.0, float(v))) * 0.4
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0, 1, self.width(), self.height() - 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(r, 5, 5)
        if self.level > 0.005:
            w = max(4.0, r.width() * self.level)
            g = QLinearGradient(r.left(), 0, r.left() + w, 0)
            base = REC if self.active else OK
            g.setColorAt(0.0, QColor(base.red(), base.green(), base.blue(), 110))
            g.setColorAt(1.0, base)
            p.setBrush(QBrush(g))
            p.drawRoundedRect(QRectF(r.left(), r.top(), w, r.height()), 5, 5)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 5, 5)
        p.end()


class TranslateWindow(QWidget):
    def __init__(self, overlay):
        super().__init__(None)
        self.ov = overlay
        self._drag = None
        self._state = "preparing"
        self._saved_dir = ""
        self.setWindowTitle("양방향 번역 — 비서")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_StyledBackground, True)   # 커스텀 위젯은 이게 있어야 배경이 칠해진다
        self.resize(760, 460)
        self.setObjectName("troot")
        self.setStyleSheet(
            "QWidget#troot{background:rgba(8,13,20,242);border:1px solid rgba(120,150,175,110);"
            "border-radius:12px;}"
            "QLabel{background:transparent;color:#e6edf3;font-family:'Malgun Gothic';}"
            "QTextBrowser{background:rgba(12,19,28,245);border:1px solid rgba(90,120,145,120);"
            "border-radius:8px;padding:8px;font-family:'Malgun Gothic';font-size:13px;color:#eaf3ff;}"
            "QPushButton{background:rgba(26,40,54,240);border:1px solid rgba(70,100,125,160);"
            "border-radius:8px;padding:7px 14px;color:#e6edf3;}"
            "QPushButton:hover{background:rgba(29,45,60,190);}"
            "QPushButton:disabled{color:#63707c;background:rgba(16,26,36,110);}"
            "QComboBox{background:rgba(26,40,54,245);border:1px solid rgba(70,100,125,170);"
            "border-radius:6px;padding:3px 8px;color:#e6edf3;}"
            "QComboBox::drop-down{width:18px;border:none;}"
            "QComboBox QAbstractItemView{background:#0d1620;color:#e6edf3;selection-background-color:#1d3a4d;}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("양방향 번역")
        title.setStyleSheet("font-size:15px;font-weight:700;color:#eaf3ff;")
        self.lbl_status = QLabel("준비 중…")
        self.lbl_status.setStyleSheet("color:#ffb040;font-weight:700;")
        self.btn_close = QPushButton("×")
        self.btn_close.setFixedSize(20, 20)
        self.btn_close.setStyleSheet(
            "QPushButton{background:transparent;border:none;color:#8fa0ae;font-size:15px;padding:0;}"
            "QPushButton:hover{color:#ff7b8c;}")
        self.btn_close.clicked.connect(self.close)
        head.addWidget(title)
        head.addSpacing(12)
        lbl_pair = QLabel("상대 언어")
        lbl_pair.setStyleSheet("color:#9aa9b5;")
        head.addWidget(lbl_pair)
        self.cmb_lang = QComboBox()
        self.cmb_lang.addItems(["中文 (중국어)", "English (영어)"])
        self.cmb_lang.setFixedWidth(140)
        self.cmb_lang.currentIndexChanged.connect(self._on_lang_change)
        head.addWidget(self.cmb_lang)
        head.addStretch(1)
        head.addWidget(self.lbl_status)
        head.addSpacing(8)
        head.addWidget(self.btn_close)
        lay.addLayout(head)

        self.bar = LevelBar()
        lay.addWidget(self.bar)

        panes = QHBoxLayout()
        panes.setSpacing(10)
        left = QVBoxLayout()
        ll = QLabel("한국어")
        ll.setStyleSheet("font-weight:700;color:#9fd8ff;")
        self.left = QTextBrowser()
        left.addWidget(ll)
        left.addWidget(self.left, 1)
        right = QVBoxLayout()
        self.lbl_right = QLabel("中文")
        self.lbl_right.setStyleSheet("font-weight:700;color:#ffd39f;")
        self.right = QTextBrowser()
        right.addWidget(self.lbl_right)
        right.addWidget(self.right, 1)
        panes.addLayout(left, 1)
        panes.addLayout(right, 1)
        lay.addLayout(panes, 1)

        foot = QHBoxLayout()
        self.btn_main = QPushButton("준비 중…")
        self.btn_main.setMinimumHeight(34)
        self.btn_main.setEnabled(False)
        self.btn_main.clicked.connect(self._on_main)
        self.btn_open = QPushButton("폴더 열기")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open_dir)
        foot.addWidget(self.btn_main, 2)
        foot.addWidget(self.btn_open, 1)
        lay.addLayout(foot)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(100)
        self._ever_saved = False
        try:
            cur = ((overlay.cfg.get("translate") or {}).get("pair_lang") or "zh").lower()
            self.cmb_lang.setCurrentIndex(0 if cur == "zh" else 1)
        except Exception:
            pass
        self._update_right_header()

    def _on_lang_change(self, _idx):
        code = "zh" if self.cmb_lang.currentIndex() == 0 else "en"
        self._update_right_header()
        try:
            self.ov.set_pair_lang(code)
        except Exception:
            pass

    def _update_right_header(self):
        self.lbl_right.setText("English" if self.cmb_lang.currentIndex() == 1 else "中文")

    # ---------- 상태 ----------
    def set_state(self, state: str) -> None:
        self._state = state
        if state == "recording":
            self._status("번역 중", REC)
            self._main("번역 종료", True)
            self.bar.active = True
        elif state == "preparing":
            self._status("준비 중…", WARM)
            self._main("준비 중…", False)
        elif state == "ready":
            self._status("준비 완료", OK)
            self._main("번역 시작", True)
            self.bar.active = False
        elif state == "busy":
            self._status("정리 중…", WARM)
            self._main("정리 중…", False)
            self.bar.active = False
        else:
            self._status("대기중", QColor(140, 152, 160))
            self._main("다시 준비" if self._ever_saved else "번역 시작", bool(self._ever_saved))
            self.bar.active = False

    def _status(self, text: str, c: QColor) -> None:
        self.lbl_status.setText(text)
        self.lbl_status.setStyleSheet(
            f"color:rgb({c.red()},{c.green()},{c.blue()});font-weight:700;")

    def _main(self, text: str, enabled: bool) -> None:
        self.btn_main.setText(text)
        self.btn_main.setEnabled(enabled)

    def add_pair(self, pair: dict) -> None:
        ts = pair.get("ts", "")
        text = pair.get("text", "")
        tr = pair.get("translation", "")
        if pair.get("src") == "ko":
            self.left.append(f'<span style="color:#7fd3ff;">[{ts}]</span> {text}')
            self.right.append(f'<span style="color:#ffd39f;">[{ts}]</span> <b>{tr}</b>')
        else:
            self.right.append(f'<span style="color:#ffd39f;">[{ts}]</span> {text}')
            self.left.append(f'<span style="color:#7fd3ff;">[{ts}]</span> <b>{tr}</b>')
        for w in (self.left, self.right):
            sb = w.verticalScrollBar()
            sb.setValue(sb.maximum())

    def set_saved(self, d: str) -> None:
        self._saved_dir = d
        self._ever_saved = True
        self.btn_open.setEnabled(bool(d))

    def _on_main(self):
        if self._state == "recording":
            self.set_state("busy")
            self.ov.stop_translate()
        elif self._state == "ready":
            self.ov.begin_translate()
        elif self._state == "idle" and self._ever_saved:
            self.set_state("preparing")
            self.ov.prepare_translate()

    def _open_dir(self):
        if self._saved_dir and os.path.isdir(self._saved_dir):
            subprocess.Popen(["explorer", self._saved_dir])

    def _tick(self):
        try:
            self.bar.set_level(getattr(self.ov, "_lvl_mic", 0.0))
        except Exception:
            pass

    def paintEvent(self, _e):
        """창 배경을 직접 그린다(커스텀 QWidget은 스타일시트 배경이 안 먹는다)."""
        from PySide6.QtGui import QPainter, QPen, QColor
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(120, 150, 175, 110), 1))
        p.setBrush(QColor(8, 13, 20, 242))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 12, 12)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if getattr(self, "_drag", None) is not None and (e.buttons() & Qt.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag = None

    def closeEvent(self, e):
        if self._state == "recording":
            self.ov.stop_translate()
        elif self._state in ("ready", "preparing"):
            self.ov.cancel_translate()
        super().closeEvent(e)
