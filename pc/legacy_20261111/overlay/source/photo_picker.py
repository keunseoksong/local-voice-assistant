# -*- coding: utf-8 -*-
"""사진 선택기 v4 — 탐색기형(폴더 진입·위로·드라이브·바로가기) + 썸네일 지연 로딩."""
from __future__ import annotations

import os
import string

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

IMG_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
MAX_FILES = 500
MAX_BYTES = 12 * 1024 * 1024
SHORTCUTS = [
    ("스크린샷", "D:/Photo/Screenshots"),
    ("사진", "D:/Photo"),
    ("바탕화면", os.path.join(os.path.expanduser("~"), "Desktop")),
    ("다운로드", os.path.join(os.path.expanduser("~"), "Downloads")),
    ("내 그림", os.path.join(os.path.expanduser("~"), "Pictures")),
]

FOLDER_ROLE = Qt.UserRole + 1


def _first_dir(*dirs: str) -> str:
    for d in dirs:
        if d and os.path.isdir(d):
            return d
    return os.path.expanduser("~")


def _folder_icon(size: int = 110) -> QIcon:
    """큰 폴더 모양 아이콘을 직접 그린다(시스템 아이콘은 작아서 확대하면 뭉개짐)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        w = size * 0.78
        h = size * 0.56
        x = (size - w) / 2.0
        y = (size - h) / 2.0 + size * 0.06
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#d9a326'))
        p.drawRoundedRect(QRectF(x, y - size * 0.10, w * 0.48, size * 0.18), 6, 6)
        p.setBrush(QColor('#f0b429'))
        p.drawRoundedRect(QRectF(x, y, w, h), 9, 9)
        p.setBrush(QColor('#ffd166'))
        p.drawRoundedRect(QRectF(x + 3, y + 3, w - 6, h - 8), 7, 7)
    finally:
        p.end()
    return QIcon(pm)


def _drives() -> list[str]:
    out = []
    for ch in string.ascii_uppercase:
        p = f"{ch}:/"
        if os.path.isdir(p):
            out.append(p)
    return out


class PhotoPicker(QDialog):
    def __init__(self, start_dir: str = "", parent=None):
        super().__init__(None)
        self.setWindowTitle("사진 선택")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.resize(860, 620)
        self._path = ""
        self._pending = []
        self._dir = _first_dir(start_dir, *[p for _n, p in SHORTCUTS], os.path.expanduser("~"))

        lay = QVBoxLayout(self)

        row = QHBoxLayout()
        b_up = QPushButton("↑ 위로")
        b_up.clicked.connect(self._go_up)
        self.ed_path = QLineEdit(self._dir)
        self.ed_path.returnPressed.connect(self._go_typed)
        b_go = QPushButton("이동")
        b_go.clicked.connect(self._go_typed)
        row.addWidget(b_up)
        row.addWidget(self.ed_path, 1)
        row.addWidget(b_go)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        for name, path in SHORTCUTS:
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, p=path: self._go(p))
            row2.addWidget(b)
        row2.addSpacing(10)
        for d in _drives():
            b = QPushButton(d.rstrip("/"))
            b.clicked.connect(lambda _c=False, p=d: self._go(p))
            row2.addWidget(b)
        row2.addStretch(1)
        lay.addLayout(row2)

        self.lbl_dir = QLabel("")
        self.lbl_dir.setStyleSheet("color:#8fa0ae;")
        lay.addWidget(self.lbl_dir)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(110, 110))
        self.list.setGridSize(QSize(132, 150))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setSpacing(6)
        self.list.setMovement(QListWidget.Static)
        self.list.itemDoubleClicked.connect(self._on_double)
        lay.addWidget(self.list, 1)

        foot = QHBoxLayout()
        self.lbl_sel = QLabel("")
        self.lbl_sel.setStyleSheet("color:#9fd8ff;")
        foot.addWidget(self.lbl_sel, 1)
        b_ok = QPushButton("선택")
        b_ok.clicked.connect(self._accept_selected)
        b_cancel = QPushButton("취소")
        b_cancel.clicked.connect(self.reject)
        foot.addWidget(b_ok)
        foot.addWidget(b_cancel)
        lay.addLayout(foot)

        self.list.currentItemChanged.connect(self._on_current)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick_thumbs)
        self._go(self._dir)

    # ---------- 이동 ----------
    def _go_up(self) -> None:
        parent = os.path.dirname(self._dir.rstrip("/\\"))
        if parent and os.path.isdir(parent):
            self._go(parent)

    def _go_typed(self) -> None:
        self._go(self.ed_path.text().strip())

    def _go(self, d: str) -> None:
        d = (d or "").replace("\\", "/")
        if d and os.path.isdir(d):
            self._dir = d
            self.ed_path.setText(d)
            self._load_dir(d)
        else:
            self.lbl_dir.setText(f"{d}  (폴더 없음)")

    # ---------- 목록 ----------
    def _load_dir(self, d: str) -> None:
        self._timer.stop()
        self._pending.clear()
        self.list.clear()
        dirs, files = [], []
        try:
            for n in os.listdir(d):
                p = os.path.join(d, n)
                try:
                    if os.path.isdir(p):
                        dirs.append((n.lower(), p, n))
                    elif os.path.splitext(n)[1].lower() in IMG_EXT:
                        files.append((os.path.getmtime(p), p, n))
                except Exception:
                    continue
        except Exception:
            pass
        dirs.sort()
        files.sort(reverse=True)

        _fico = _folder_icon(110)
        for _k, p, n in dirs:
            it = QListWidgetItem(n)
            it.setIcon(_fico)
            it.setData(Qt.UserRole, p)
            it.setData(FOLDER_ROLE, True)
            it.setSizeHint(QSize(132, 150))
            it.setToolTip(p)
            self.list.addItem(it)

        for _m, p, n in files[:MAX_FILES]:
            it = QListWidgetItem(n[-24:])
            it.setData(Qt.UserRole, p)
            it.setData(FOLDER_ROLE, False)
            it.setSizeHint(QSize(124, 140))
            self.list.addItem(it)
            self._pending.append(it)

        self.lbl_dir.setText(f"{d}   (폴더 {len(dirs)} · 사진 {min(len(files), MAX_FILES)})")
        if self._pending:
            self._timer.start(60)

    def _tick_thumbs(self) -> None:
        for _ in range(2):
            if not self._pending:
                self._timer.stop()
                return
            it = self._pending.pop(0)
            p = it.data(Qt.UserRole)
            try:
                if os.path.getsize(p) <= MAX_BYTES:
                    rd = QImageReader(p)
                    rd.setAutoTransform(True)
                    rd.setScaledSize(QSize(110, 110))
                    img = rd.read()
                    if not img.isNull():
                        it.setIcon(QIcon(QPixmap.fromImage(img)))
            except Exception:
                pass

    # ---------- 선택 ----------
    def _on_current(self, cur, _prev) -> None:
        try:
            if cur is None:
                self.lbl_sel.setText("")
            elif cur.data(FOLDER_ROLE):
                self.lbl_sel.setText("[폴더] " + os.path.basename(cur.data(Qt.UserRole)) + "  (더블클릭: 열기)")
            else:
                self.lbl_sel.setText(os.path.basename(cur.data(Qt.UserRole)))
        except Exception:
            pass

    def _on_double(self, item) -> None:
        try:
            if item.data(FOLDER_ROLE):
                self._go(item.data(Qt.UserRole))
            else:
                self._accept_item(item)
        except Exception:
            pass

    def _accept_item(self, item) -> None:
        try:
            self._path = item.data(Qt.UserRole)
        except Exception:
            return
        self.accept()

    def _accept_selected(self) -> None:
        it = self.list.currentItem()
        if it is None:
            return
        if it.data(FOLDER_ROLE):
            self._go(it.data(Qt.UserRole))
            return
        self._accept_item(it)

    def selected_path(self) -> str:
        return self._path
