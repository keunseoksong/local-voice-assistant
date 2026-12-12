# -*- coding: utf-8 -*-
"""문서 낭독기 창 v3 — 드래그&드롭(자식 위젯 가로채기 차단) + 실제 다운로드 폴더 + 전체 파일 표시."""
from __future__ import annotations

import os
import threading
import time

import soundcard as sc
from PySide6.QtCore import QCoreApplication, QEvent, QLibraryInfo, QObject, QThread, Qt, QTranslator, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPushButton, QTextEdit, QVBoxLayout,
)

import reader

DARK = """
QDialog { background: #1b1d22; }
QLabel { color: #d8dbe2; }
QListWidget { background: #20232a; color: #cfd3db; border: 1px solid #333844; border-radius: 6px; }
QListWidget::item { padding: 6px 8px; }
QListWidget::item:selected { background: #2f3b52; color: #ffffff; }
QTextEdit { background: #20232a; color: #cfd3db; border: 1px solid #333844; border-radius: 6px;
            selection-background-color: #3a4a66; }
QPushButton { background: #2a2f3a; color: #dfe3ea; border: 1px solid #3a4150;
              border-radius: 6px; padding: 6px 12px; }
QPushButton:hover { background: #343b49; }
QPushButton:disabled { color: #6b7280; border-color: #2c313b; }
QCheckBox { color: #cfd3db; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #5a6272;
                       border-radius: 3px; background: #23262d; }
QCheckBox::indicator:checked { background: #4aa3ff; border-color: #4aa3ff; }
"""


def _downloads_dir() -> str:
    """실제 '다운로드' 폴더(리디렉션 반영). 없으면 홈."""
    try:
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            v, _ = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")
        if v and os.path.isdir(v):
            return v
    except Exception:
        pass
    home = os.path.expanduser("~")
    p = os.path.join(home, "Downloads")
    return p if os.path.isdir(p) else home


class _DropFilter(QObject):
    """자식 위젯(QTextEdit/QListWidget)이 파일 드롭을 먹어버리는 것을 막는다."""

    def __init__(self, win: "ReaderWindow"):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, ev):  # noqa: N802
        t = ev.type()
        if t in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):
            md = ev.mimeData()
            if md is not None and md.hasUrls():
                if t == QEvent.DragEnter:
                    self.win.dragEnterEvent(ev)
                elif t == QEvent.Drop:
                    self.win.dropEvent(ev)
                return True
        return super().eventFilter(obj, ev)


class Player(QThread):
    sig_idx = Signal(int)
    sig_state = Signal(str)
    sig_err = Signal(str)

    def __init__(self, slug: str, sentences: list[dict], use_instruct: bool = True,
                 start_idx: int = 0, speed: float = 1.0, parent=None):
        super().__init__(parent)
        self.slug = slug
        self.sentences = sentences
        self.use_instruct = use_instruct
        self.speed = max(0.6, min(2.2, float(speed or 1.0)))
        self.i = max(0, int(start_idx))
        self._run = True
        self._paused = False
        self._cache: dict[int, bytes] = {}
        self._cv = threading.Condition()

    @property
    def _depth(self) -> int:
        # 빨리 읽을수록 합성이 못 따라가므로 미리 더 많이 만들어 둔다
        return int(max(3, min(7, round(3 * self.speed))))

    def pause(self, on: bool = True) -> None:
        self._paused = on
        with self._cv:
            self._cv.notify_all()

    def stop(self) -> None:
        self._run = False
        with self._cv:
            self._cv.notify_all()

    def _fetch(self, idx: int) -> None:
        s = self.sentences[idx]
        instr = s.get("instruct") if self.use_instruct else None
        try:
            data = reader.speak(s["text"], instr)
            if abs(self.speed - 1.0) >= 0.02:
                data = reader.apply_speed(data, self.speed)
        except Exception as exc:  # noqa: BLE001
            self.sig_err.emit(f"합성 실패: {exc}")
            return
        with self._cv:
            self._cache[idx] = data
            self._cv.notify_all()

    def run(self) -> None:
        threading.Thread(target=self._producer, name="reader-prefetch", daemon=True).start()

        sp = sc.default_speaker()
        n = len(self.sentences)
        while self._run and self.i < n:
            while self._run and self._paused:
                time.sleep(0.1)
            with self._cv:
                deadline = time.time() + 180
                while self._run and self.i not in self._cache and time.time() < deadline:
                    self._cv.wait(0.5)
                if not self._run:
                    break
                data = self._cache.pop(self.i, None)
            if data is None:
                self.sig_err.emit("합성 대기 시간 초과")
                break

            self.sig_idx.emit(self.i)
            reader.save_state(self.slug, self.i)
            try:
                a, sr = reader.read_wav(data)
                with sp.player(samplerate=sr, channels=1) as p:
                    while self._run and self._paused:
                        time.sleep(0.1)
                    if not self._run:
                        break
                    p.play(a)
            except Exception as exc:  # noqa: BLE001
                self.sig_err.emit(f"재생 실패: {exc}")
                break
            self.i += 1

        self.sig_state.emit("done" if self._run else "stopped")

    def _producer(self) -> None:
        while self._run:
            if self._paused:
                time.sleep(0.2)
                continue
            target = min(len(self.sentences), self.i + self._depth)
            todo = [k for k in range(self.i, target) if k not in self._cache]
            if not todo:
                time.sleep(0.2)
                continue
            self._fetch(todo[0])


class Adder(QThread):
    sig_done = Signal(dict)
    sig_err = Signal(str)

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path

    def run(self) -> None:
        try:
            self.sig_done.emit(reader.add_document(self.path, tag=True))
        except Exception as exc:  # noqa: BLE001
            self.sig_err.emit(f"{os.path.basename(self.path)}: {exc}")


class ReaderWindow(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("문서 낭독기 — 비서")
        self.setStyleSheet(DARK)
        self.resize(880, 600)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setAcceptDrops(True)

        self.docs: list[dict] = []
        self.cur_slug: str | None = None
        self.sentences: list[dict] = []
        self.player: Player | None = None
        self._queue: list[str] = []
        self._adder: Adder | None = None
        self._tr_ko: QTranslator | None = None

        self._install_ko()

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        body = QHBoxLayout()

        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(240)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        left.addWidget(QLabel("문서 목록"))
        left.addWidget(self.list, 1)
        self.btn_add = QPushButton("＋ 파일 추가")
        self.btn_add.clicked.connect(self.choose_files)
        self.btn_del = QPushButton("목록에서 빼기")
        self.btn_del.clicked.connect(self.remove_selected)
        left.addWidget(self.btn_add)
        left.addWidget(self.btn_del)
        hint = QLabel("파일을 이 창에 끌어다 놓아도 됩니다")
        hint.setStyleSheet("color: #6f7686; font-size: 11px;")
        left.addWidget(hint)
        body.addLayout(left)

        right = QVBoxLayout()
        self.title = QLabel("문서를 선택하세요")
        self.title.setStyleSheet("font-size: 14px; font-weight: 600; color: #e8ebf1;")
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QTextEdit.WidgetWidth)
        right.addWidget(self.title)
        right.addWidget(self.text, 1)

        bar = QHBoxLayout()
        self.btn_prev = QPushButton("⏮")
        self.btn_play = QPushButton("▶  재생")
        self.btn_next = QPushButton("⏭")
        self.chk_emo = QCheckBox("감정 지시")
        self.chk_emo.setChecked(True)
        self.lbl_pos = QLabel("—")
        for w in (self.btn_prev, self.btn_play, self.btn_next):
            w.setFixedHeight(32)
        bar.addWidget(self.btn_prev)
        bar.addWidget(self.btn_play)
        bar.addWidget(self.btn_next)
        bar.addSpacing(12)
        bar.addWidget(self.chk_emo)
        bar.addSpacing(12)
        bar.addWidget(QLabel("속도"))
        self.cmb_speed = QComboBox()
        for _lbl, _val in (("0.8×", 0.8), ("1.0×", 1.0), ("1.2×", 1.2), ("1.5×", 1.5), ("2.0×", 2.0)):
            self.cmb_speed.addItem(_lbl, _val)
        self.cmb_speed.currentIndexChanged.connect(self._on_speed)
        bar.addWidget(self.cmb_speed)
        bar.addStretch(1)
        bar.addWidget(self.lbl_pos)
        right.addLayout(bar)
        body.addLayout(right, 1)
        root.addLayout(body)

        self.status = QLabel("대기 중")
        self.status.setStyleSheet("color: #8b93a3;")
        root.addWidget(self.status)

        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_prev.clicked.connect(lambda: self.jump(-1))
        self.btn_next.clicked.connect(lambda: self.jump(+1))
        self.list.itemClicked.connect(lambda *_: self.load_selected())

        # 드롭을 자식이 먹지 못하게 필터 + 자체 acceptDrops 해제
        self._dropf = _DropFilter(self)
        for w in (self, self.text, self.text.viewport(), self.list, self.list.viewport()):
            try:
                w.setAcceptDrops(False)
                w.installEventFilter(self._dropf)
            except Exception:
                pass
        self.setAcceptDrops(True)

        self.reload_docs()
        try:
            self.cmb_speed.setCurrentIndex(self._speed_index())
        except Exception:
            pass

    # ---------------------------------------------------------------- 속도
    def _speed_file(self) -> str:
        return os.path.join(reader.LIB, "_speed.txt")

    def speed_value(self) -> float:
        try:
            return float(self.cmb_speed.currentData() or 1.0)
        except Exception:
            return 1.0

    def _speed_index(self) -> int:
        try:
            v = float(open(self._speed_file(), encoding="utf-8").read().strip())
        except Exception:
            v = 1.0
        best, bi = 9.9, 1
        for i in range(self.cmb_speed.count()):
            if abs(float(self.cmb_speed.itemData(i)) - v) < best:
                best = abs(float(self.cmb_speed.itemData(i)) - v)
                bi = i
        return bi

    def _on_speed(self, *_args) -> None:
        v = self.speed_value()
        try:
            os.makedirs(reader.LIB, exist_ok=True)
            open(self._speed_file(), "w", encoding="utf-8").write(str(v))
        except Exception:
            pass
        p = getattr(self, "player", None)
        if p is not None and p.isRunning():
            p.speed = v
            self.status.setText(f"속도 {v}× — 다음 문장부터 적용")

    # ---------------------------------------------------------------- 번역/경로
    def _install_ko(self) -> None:
        app = QCoreApplication.instance()
        if app is None:
            return
        try:
            tr = QTranslator()
            cands = [
                os.path.join(QLibraryInfo.path(QLibraryInfo.TranslationsPath), "qtbase_ko.qm"),
                os.path.join(reader.ROOT, "_internal", "PySide6", "translations", "qtbase_ko.qm"),
            ]
            for c in cands:
                if os.path.isfile(c) and tr.load(c):
                    app.installTranslator(tr)
                    self._tr_ko = tr
                    break
        except Exception:
            pass

    def _last_dir_file(self) -> str:
        return os.path.join(reader.LIB, "_lastdir.txt")

    def _start_dir(self) -> str:
        p = self._last_dir_file()
        if os.path.isfile(p):
            try:
                d = open(p, encoding="utf-8").read().strip()
                if d and os.path.isdir(d):
                    return d
            except Exception:
                pass
        return _downloads_dir()

    def _remember_dir(self, d: str) -> None:
        try:
            os.makedirs(reader.LIB, exist_ok=True)
            open(self._last_dir_file(), "w", encoding="utf-8").write(d)
        except Exception:
            pass

    # ---------------------------------------------------------------- 드래그&드롭
    def dragEnterEvent(self, e) -> None:  # noqa: N802
        if e.mimeData() is not None and e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.status.setText("놓으면 추가합니다")
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:  # noqa: N802
        if e.mimeData() is not None and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:  # noqa: N802
        paths = []
        for u in (e.mimeData().urls() if e.mimeData() else []):
            p = u.toLocalFile()
            if p and os.path.isfile(p):
                paths.append(p)
        if paths:
            self.enqueue(paths)
            e.acceptProposedAction()
        else:
            self.status.setText("파일이 아닙니다")

    # ---------------------------------------------------------------- 목록
    def reload_docs(self) -> None:
        keep = self.cur_slug
        self.docs = reader.list_documents()
        self.list.clear()
        for d in self.docs:
            tag = "" if d.get("tagged") else " (태깅없음)"
            item = QListWidgetItem(f"{d['title']}{tag}\n{d['percent']}% · {d['sentences']}문장")
            item.setData(Qt.UserRole, d["slug"])
            self.list.addItem(item)
            if keep and d["slug"] == keep:
                self.list.setCurrentItem(item)

    def load_selected(self, slug: str | None = None) -> None:
        if slug is None:
            it = self.list.currentItem()
            if not it:
                return
            slug = it.data(Qt.UserRole)
        meta = next((d for d in self.docs if d["slug"] == slug), None)
        if not meta:
            return
        self.stop_play(silent=True)
        self.cur_slug = slug
        self._hl_block = None
        self.sentences = (reader.load_script(slug).get("sentences") or [])
        self.title.setText(meta["title"])
        self.text.setPlainText("\n".join(s.get("text", "") for s in self.sentences))
        idx = min(int(meta.get("idx") or 0), max(0, len(self.sentences) - 1))
        self.highlight(idx)
        self.lbl_pos.setText(f"{idx + 1} / {len(self.sentences)}")
        self.status.setText(f"{meta['percent']}% 지점부터 이어읽기 준비됨")

    def remove_selected(self) -> None:
        it = self.list.currentItem()
        if not it:
            return
        reader.remove_document(it.data(Qt.UserRole))
        self.cur_slug = None
        self.text.clear()
        self.reload_docs()
        self.status.setText("목록에서 뺐습니다(library\\_trash 로 이동)")

    # ---------------------------------------------------------------- 파일 추가
    def choose_files(self) -> None:
        """네이티브 대화상자는 항상위 창 뒤로 숨어 '응답 없음'이 된다 → Qt 대화상자."""
        dlg = QFileDialog(self, "읽을 문서 선택")
        dlg.setFileMode(QFileDialog.ExistingFiles)
        dlg.setOption(QFileDialog.DontUseNativeDialog, True)
        dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        dlg.setNameFilters(["모든 파일 (*.*)", "문서 (*.txt *.md *.docx *.pdf)"])
        dlg.setDirectory(self._start_dir())
        if dlg.exec():
            files = dlg.selectedFiles()
            if files:
                self._remember_dir(os.path.dirname(files[0]))
            self.enqueue(files)

    def enqueue(self, paths: list[str]) -> None:
        ok = []
        for p in paths:
            if os.path.splitext(p)[1].lower() in reader.SUPPORTED:
                ok.append(p)
            else:
                self.status.setText(f"지원하지 않는 형식: {os.path.basename(p)} "
                                    f"(txt·md·docx·pdf 만 됩니다)")
        if not ok:
            return
        self._queue.extend(ok)
        self.btn_add.setEnabled(False)
        self._pump()

    def _pump(self) -> None:
        if self._adder is not None and self._adder.isRunning():
            return
        if not self._queue:
            self.btn_add.setEnabled(True)
            self.reload_docs()
            self.status.setText("파일 추가 완료")
            return
        path = self._queue.pop(0)
        self.status.setText(f"변환 중… {os.path.basename(path)}  (남은 {len(self._queue)+1}개)")
        self._adder = Adder(path, self)
        self._adder.sig_done.connect(self._on_added)
        self._adder.sig_err.connect(self._on_add_err)
        self._adder.start()

    def _on_added(self, meta: dict) -> None:
        self.status.setText(f"추가됨: {meta['title']} · {meta['sentences']}문장 · "
                            f"태깅 {'완료' if meta['tagged'] else '없음'}")
        self.cur_slug = meta["slug"]
        self.reload_docs()
        self.load_selected(meta["slug"])
        self._adder = None
        self._pump()

    def _on_add_err(self, msg: str) -> None:
        self.status.setText(f"실패: {msg}")
        self._adder = None
        self._pump()

    # ---------------------------------------------------------------- 재생
    def toggle_play(self) -> None:
        if self.player and self.player.isRunning():
            if self.player._paused:
                self.player.pause(False)
                self.btn_play.setText("⏸  일시정지")
                self.status.setText("재생 중")
            else:
                self.player.pause(True)
                self.btn_play.setText("▶  계속")
                self.status.setText("일시정지")
            return

        if not self.cur_slug or not self.sentences:
            self.load_selected()
        if not self.cur_slug or not self.sentences:
            self.status.setText("먼저 문서를 추가/선택하세요")
            return
        if not reader.speak_ready():
            self.status.setText("엔진 TTS 준비 중… (음성 엔진이 켜져 있어야 합니다)")
            return

        meta = next((d for d in self.docs if d["slug"] == self.cur_slug), None)
        start = min(int((meta or {}).get("idx") or 0), max(0, len(self.sentences) - 1))
        self.player = Player(self.cur_slug, self.sentences,
                             use_instruct=self.chk_emo.isChecked(), start_idx=start,
                             speed=self.speed_value())
        self.player.sig_idx.connect(self.on_idx)
        self.player.sig_state.connect(self.on_state)
        self.player.sig_err.connect(lambda m: self.status.setText(m))
        self.player.start()
        self.btn_play.setText("⏸  일시정지")
        self.status.setText("재생 중")

    def stop_play(self, silent: bool = False) -> None:
        if self.player:
            self.player.stop()
            self.player.wait(3000)
            self.player = None
        self.btn_play.setText("▶  재생")
        if not silent:
            self.status.setText("정지")

    def jump(self, delta: int) -> None:
        if not self.sentences:
            return
        cur = self.player.i if (self.player and self.player.isRunning()) else 0
        nxt = max(0, min(len(self.sentences) - 1, cur + delta))
        was_running = bool(self.player and self.player.isRunning())
        if was_running:
            self.player.stop()
            self.player.wait(2000)
            self.player = None
        if self.cur_slug:
            reader.save_state(self.cur_slug, nxt)
        self.highlight(nxt)
        self.lbl_pos.setText(f"{nxt + 1} / {len(self.sentences)}")
        if was_running:
            meta = next((d for d in self.docs if d["slug"] == self.cur_slug), None)
            if meta:
                meta["idx"] = nxt
            self.toggle_play()

    def on_idx(self, idx: int) -> None:
        self.highlight(idx)
        self.lbl_pos.setText(f"{idx + 1} / {len(self.sentences)}")

    def on_state(self, state: str) -> None:
        if state == "done":
            self.btn_play.setText("▶  재생")
            self.status.setText("끝까지 읽었습니다")
            self.reload_docs()
        elif state == "stopped":
            self.btn_play.setText("▶  재생")

    def highlight(self, idx: int) -> None:
        """현재 문장을 문단 배경색으로 칠하고 스크롤한다(포맷 직접 적용 — 확실히 보임)."""
        if idx < 0:
            return
        doc = self.text.document()
        block = doc.findBlockByNumber(idx)
        if not block.isValid():
            return

        prev = getattr(self, "_hl_block", None)
        if prev is not None and prev.isValid() and prev != block:
            cur = QTextCursor(prev)
            cur.select(QTextCursor.BlockUnderCursor)
            cur.setCharFormat(QTextCharFormat())      # 이전 하이라이트 제거

        cur = QTextCursor(block)
        cur.select(QTextCursor.BlockUnderCursor)
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#3a5580"))
        fmt.setForeground(QColor("#ffffff"))
        cur.mergeCharFormat(fmt)
        self._hl_block = block

        self.text.setTextCursor(QTextCursor(block))
        self.text.ensureCursorVisible()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.stop_play(silent=True)
        super().closeEvent(event)
