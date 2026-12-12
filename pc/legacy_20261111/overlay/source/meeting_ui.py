# -*- coding: utf-8 -*-
r"""회의록 창 — 음소거 버튼 옆 회의 버튼으로 열린다.

창이 뜨면 ASR 준비가 자동 시작되고(대기중 → 준비 중… → 준비 완료),
준비가 끝나면 '회의 시작' 버튼이 활성화된다. 녹음 중에는 '회의 종료'.
"""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QLinearGradient
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QTextBrowser, QSizePolicy, QCheckBox)

REC = QColor(255, 92, 112)
WARM = QColor(255, 176, 64)
OK = QColor(92, 224, 140)


class LevelBar(QWidget):
    """마이크 레벨 바."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = 0.0
        self.active = False
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_level(self, v: float) -> None:
        v = max(0.0, min(1.0, float(v)))
        self.level = self.level * 0.6 + v * 0.4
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


class MeetingWindow(QWidget):
    def __init__(self, overlay):
        super().__init__(None)
        self.ov = overlay
        self.saved_dir = ""
        self._drag = None
        self.setWindowTitle("회의록 — 비서")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_StyledBackground, True)   # 커스텀 위젯은 이게 있어야 배경이 칠해진다
        self.resize(380, 440)
        # 배경은 살짝 어둡고 거의 투명 — 상시 띄워놓아도 화면을 가리지 않게
        self.setStyleSheet(
            "QWidget#root{background:rgba(8,13,20,242);border:1px solid rgba(120,150,175,110);"
            "border-radius:12px;}"
            "QLabel{background:transparent;color:#e6edf3;font-family:'Malgun Gothic';font-size:12px;}"
            "QTextBrowser{background:rgba(12,19,28,245);border:1px solid rgba(90,120,145,120);"
            "border-radius:8px;padding:6px;font-family:Consolas,'Malgun Gothic';font-size:12px;"
            "color:#e8f0f7;}"
            "QPushButton{background:rgba(26,40,54,240);border:1px solid rgba(70,100,125,160);"
            "border-radius:8px;padding:7px 14px;color:#e6edf3;}"
            "QPushButton:hover{background:rgba(29,45,60,190);}"
            "QPushButton:disabled{color:#63707c;background:rgba(16,26,36,110);"
            "border:1px solid rgba(60,80,100,60);}")
        self.setObjectName("root")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(9)

        head = QHBoxLayout()
        self.lbl_title = QLabel("회의록")
        self.lbl_title.setStyleSheet("font-size:15px;font-weight:700;color:#eaf3ff;background:transparent;")
        self.lbl_title.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.lbl_status = QLabel("준비 중…")
        self.lbl_status.setStyleSheet("color:#ffb040;font-weight:700;")
        self.lbl_time = QLabel("00:00")
        self.lbl_time.setStyleSheet("color:#5f7180;font-family:Consolas;")
        head.addWidget(self.lbl_title)
        head.addStretch(1)
        head.addWidget(self.lbl_status)
        head.addSpacing(8)
        head.addWidget(self.lbl_time)
        self.btn_close = QPushButton("×")
        self.btn_close.setFixedSize(20, 20)
        self.btn_close.setStyleSheet(
            "QPushButton{background:transparent;border:none;color:#8fa0ae;font-size:15px;padding:0;}"
            "QPushButton:hover{color:#ff7b8c;}")
        self.btn_close.clicked.connect(self.close)
        head.addSpacing(6)
        head.addWidget(self.btn_close)
        lay.addLayout(head)

        self.bar = LevelBar()
        lay.addWidget(self.bar)

        self.log = QTextBrowser()
        self.log.setPlaceholderText("회의 내용이 여기에 표시됩니다.")
        lay.addWidget(self.log, 1)

        self.chk_sys = QCheckBox("시스템 소리도 함께")
        self.chk_sys.setStyleSheet(
            "QCheckBox{color:#cfdae5;background:transparent;spacing:7px;font-size:12px;}"
            "QCheckBox::indicator{width:15px;height:15px;border-radius:3px;"
            "border:2px solid #9fb3c4;background:rgba(120,140,160,110);}"
            "QCheckBox::indicator:hover{border:2px solid #cfe3f5;}"
            "QCheckBox::indicator:checked{background:#4aa3ff;border:2px solid #a9d8ff;}")
        try:
            self.chk_sys.setChecked(bool(overlay.cfg.get("meeting", {}).get("include_system_audio", False)))
        except Exception:
            pass
        self.chk_sys.stateChanged.connect(self._on_sys_toggle)
        self._update_sys_label()
        lay.addWidget(self.chk_sys)

        foot = QHBoxLayout()
        self.btn_main = QPushButton("준비 중…")
        self.btn_main.setMinimumHeight(34)
        self.btn_main.setEnabled(False)
        self.btn_main.setStyleSheet(
            "QPushButton{background:#12303f;border:1px solid #1f5064;color:#bfe9ff;font-weight:700;}"
            "QPushButton:hover{background:#17404f;}"
            "QPushButton:disabled{background:#101a24;border:1px solid #1b2733;color:#5f7180;}")
        self.btn_main.clicked.connect(self._on_main)
        self.btn_open = QPushButton("폴더 열기")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open_dir)
        foot.addWidget(self.btn_main, 2)
        foot.addWidget(self.btn_open, 1)
        lay.addLayout(foot)

        self.lbl_path = QLabel("")
        self.lbl_path.setStyleSheet("color:#5f7180;font-size:11px;")
        self.lbl_path.setWordWrap(True)
        lay.addWidget(self.lbl_path)

        self._secs = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(100)
        self._state = "preparing"
        self._ever_saved = False

    # ---------- 상태 ----------
    def set_state(self, state: str) -> None:
        """state: preparing | ready | recording | busy | idle"""
        self._state = state
        if state == "recording":
            self._set_status("녹음중", REC)
            self._set_main("회의 종료", True)
            self.bar.active = True
        elif state == "preparing":
            self._set_status("준비 중…", WARM)
            self._set_main("준비 중…", False)
            self.bar.active = False
        elif state == "ready":
            self._set_status("준비 완료", OK)
            self._set_main("회의 시작", True)
            self.bar.active = False
        elif state == "busy":
            self._set_status("회의록 작성 중…", WARM)
            self._set_main("정리 중…", False)
            self.bar.active = False
        else:
            self._set_status("대기중", QColor(140, 152, 160))
            if self._ever_saved:
                self._set_main("회의록 재시작 필요", True)
            else:
                self._set_main("회의 시작", False)
            self.bar.active = False
            self._secs = 0.0
            self.lbl_time.setText("00:00")

    def _set_status(self, text: str, color: QColor) -> None:
        self.lbl_status.setText(text)
        self.lbl_status.setStyleSheet(
            f"color:rgb({color.red()},{color.green()},{color.blue()});font-weight:700;")

    def _set_main(self, text: str, enabled: bool) -> None:
        self.btn_main.setText(text)
        self.btn_main.setEnabled(enabled)

    def reset_for_new(self) -> None:
        self.log.clear()
        self.saved_dir = ""
        self.lbl_path.setText("")
        self.btn_open.setEnabled(False)
        self._secs = 0.0
        self.lbl_time.setText("00:00")

    def append_line(self, text: str) -> None:
        self.log.append(text)
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def set_level(self, v: float) -> None:
        self.bar.set_level(v)

    def set_saved(self, d: str) -> None:
        self.saved_dir = d
        self._ever_saved = True
        self.lbl_path.setText(d)
        self.btn_open.setEnabled(bool(d))
        if self._state == "idle":
            # 저장 직후 idle 이면 버튼을 바로 활성 상태로 갱신
            self.set_state("idle")

    # ---------- 동작 ----------
    def _on_main(self):
        if self._state == "recording":
            self.set_state("busy")
            self.ov.stop_meeting()
        elif self._state == "ready":
            self.ov.begin_meeting()
        elif self._state == "idle" and self._ever_saved:
            # 이전 회의가 끝나 서버가 내려간 상태 → 다시 준비
            self.set_state("preparing")
            self.ov.prepare_meeting()

    def _update_sys_label(self):
        """체크 상태를 글자로도 표시(색만으로 헷갈리지 않게)."""
        try:
            on = self.chk_sys.isChecked()
            self.chk_sys.setText("시스템 소리도 함께 — ON" if on else "시스템 소리도 함께 — OFF")
        except Exception:
            pass

    def _on_sys_toggle(self, st):
        val = bool(st)
        self._update_sys_label()
        try:
            cfg = self.ov.cfg.setdefault("meeting", {})
            cfg["include_system_audio"] = val
            import voice_config
            voice_config.save(self.ov.cfg)
        except Exception:
            pass
        m = getattr(self.ov, "_meeting", None)
        if m is not None:
            try:
                m.set_system_audio(val)      # 녹음 중이어도 즉시 반영
            except Exception:
                pass

    def _open_dir(self):
        if self.saved_dir and os.path.isdir(self.saved_dir):
            subprocess.Popen(["explorer", self.saved_dir])

    def _tick(self):
        try:
            self.bar.set_level(getattr(self.ov, "_lvl_mic", 0.0))
        except Exception:
            pass
        if self._state == "recording":
            self._secs += 0.1
            m, s = divmod(int(self._secs), 60)
            self.lbl_time.setText(f"{m:02d}:{s:02d}")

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
            self.ov.stop_meeting()
        elif self._state in ("ready", "preparing"):
            self.ov.cancel_meeting()
        super().closeEvent(e)
