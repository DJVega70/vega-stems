"""Vega Stems — main window."""
from __future__ import annotations

import multiprocessing as mp
import os
import sys
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QRunnable, QSettings, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDrag, QIcon, QImage, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSizePolicy,
    QSplitter, QVBoxLayout, QWidget,
)

from . import __version__
from .engine import AUDIO_EXTS, MODES, JobSettings, default_output_dir
from .spectrogram import load_mono, spectrogram_rgb

ACCENT = "#ff7a2f"
ACCENT2 = "#b0279a"

STYLE = f"""
QWidget {{ background: #121016; color: #e9e6ef; font-family: 'Segoe UI', sans-serif; font-size: 10pt; }}
QLabel#title {{ font-size: 18pt; font-weight: 700; color: white; }}
QLabel#subtitle {{ color: #8d86a0; }}
QLabel#section {{ color: {ACCENT}; font-weight: 700; letter-spacing: 1px; font-size: 9pt; margin-top: 8px; }}
QLabel#gpu {{ color: #9be39b; }}
QLabel#gpuoff {{ color: #e3c39b; }}
QFrame#panel {{ background: #1a1720; border: 1px solid #2a2533; border-radius: 10px; }}
QListWidget {{ background: #17141c; border: 1px solid #2a2533; border-radius: 8px; padding: 4px; outline: 0; }}
QListWidget::item {{ padding: 7px; border-radius: 6px; }}
QListWidget::item:selected {{ background: #2c2238; color: white; }}
QPushButton {{ background: #25202d; border: 1px solid #3a3346; border-radius: 7px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #5d5768; border-color: #2a2533; }}
QPushButton#go {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT2}, stop:1 {ACCENT});
                  color: white; font-weight: 700; border: none; padding: 10px 22px; font-size: 11pt; }}
QPushButton#go:disabled {{ background: #2a2533; color: #5d5768; }}
QComboBox {{ background: #25202d; border: 1px solid #3a3346; border-radius: 7px; padding: 6px 10px; }}
QComboBox QAbstractItemView {{ background: #1f1b26; selection-background-color: #3a2a48; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #4a4256; background: #1f1b26; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QProgressBar {{ background: #1f1b26; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT2}, stop:1 {ACCENT}); }}
QSplitter::handle {{ background: #121016; }}
QFrame#panel QLabel, QFrame#panel QCheckBox {{ background: transparent; }}
QComboBox:disabled, QCheckBox:disabled {{ color: #5d5768; }}
"""


def resource(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(__file__), ".."))
    return os.path.join(base, "assets", name)


# ---------------------------------------------------------------- widgets
class DropList(QListWidget):
    """Song queue: accepts dropped files/folders."""
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.DropOnly)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        self.filesDropped.emit([u.toLocalFile() for u in e.mimeData().urls()])
        e.acceptProposedAction()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor("#6d6680"))
            p.drawText(self.viewport().rect(), Qt.AlignCenter,
                       "Drop songs or folders here\n\nWAV · MP3 · FLAC · AIFF · M4A · OGG")


class StemList(QListWidget):
    """Finished stems. Drag a stem straight into FL Studio's playlist or a channel."""

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setDragDropMode(QListWidget.DragOnly)
        self.setIconSize(QSize(18, 18))

    def mimeData(self, items):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(i.data(Qt.UserRole)) for i in items if i.data(Qt.UserRole)])
        return md

    def startDrag(self, actions):
        items = self.selectedItems()
        if not items:
            return
        d = QDrag(self)
        d.setMimeData(self.mimeData(items))
        d.exec(Qt.CopyAction)


class SpectroView(QLabel):
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._pix: QPixmap | None = None
        self._pos = -1.0
        self._msg = "Select a stem to see its spectrogram"
        self.setCursor(Qt.PointingHandCursor)

    def set_image(self, pix: QPixmap | None, msg: str = ""):
        self._pix, self._msg = pix, msg
        self.update()

    def set_position(self, frac: float):
        self._pos = frac
        self.update()

    def mousePressEvent(self, e):
        if self._pix is not None and self.width() > 0:
            self.seek.emit(max(0.0, min(1.0, e.position().x() / self.width())))

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0b0a0f"))
        if self._pix is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), self._pix)
            if self._pos >= 0:
                x = int(self._pos * self.width())
                p.setPen(QPen(QColor("white"), 2))
                p.drawLine(x, 0, x, self.height())
        else:
            p.setPen(QColor("#6d6680"))
            p.drawText(self.rect(), Qt.AlignCenter, self._msg)


class _SpecSignals(QObject):
    ready = Signal(str, QImage)


class SpecTask(QRunnable):
    def __init__(self, path, sig):
        super().__init__()
        self.path, self.sig = path, sig

    def run(self):
        try:
            y, sr = load_mono(self.path)
            rgb = spectrogram_rgb(y, sr)
            h, w, _ = rgb.shape
            img = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
            self.sig.ready.emit(self.path, img)
        except Exception:
            self.sig.ready.emit(self.path, QImage())


# ---------------------------------------------------------------- main window
class Job:
    def __init__(self, path):
        self.id = id(self)
        self.path = path
        self.status = "Waiting"
        self.frac = 0.0
        self.result: dict | None = None
        self.settings: JobSettings | None = None


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Vega Stems {__version__}")
        self.setWindowIcon(QIcon(resource("vega-stems.ico")))
        self.resize(1280, 800)
        self.settings = QSettings("Vega Productions", "Vega Stems")
        self.jobs: list[Job] = []
        self.running: Job | None = None
        self.proc = None
        self.cmd_q = self.evt_q = None
        self.gpu = {}
        self.pool = QThreadPool.globalInstance()
        self.spec_sig = _SpecSignals()
        self.spec_sig.ready.connect(self._spec_ready)
        self.spec_cache: dict[str, QPixmap] = {}
        self.current_stem = ""

        self._build_ui()
        self._load_prefs()
        self._start_worker()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(100)

        self._setup_player()

    # ------------------------------------------------------------ UI
    def _build_ui(self):
        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(18, 14, 18, 14)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QIcon(resource("vega-stems.ico")).pixmap(40, 40))
        t = QVBoxLayout()
        title = QLabel("VEGA STEMS")
        title.setObjectName("title")
        sub = QLabel("Vega Productions · AI stem separation")
        sub.setObjectName("subtitle")
        t.addWidget(title)
        t.addWidget(sub)
        head.addWidget(logo)
        head.addLayout(t)
        head.addStretch()
        self.gpu_label = QLabel("Checking GPU…")
        self.gpu_label.setObjectName("gpuoff")
        head.addWidget(self.gpu_label)
        lay.addLayout(head)

        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)

        # ---- left: queue
        left = QFrame()
        left.setObjectName("panel")
        ll = QVBoxLayout(left)
        sec = QLabel("QUEUE")
        sec.setObjectName("section")
        ll.addWidget(sec)
        self.queue = DropList()
        self.queue.filesDropped.connect(self.add_paths)
        self.queue.currentRowChanged.connect(self._show_job)
        ll.addWidget(self.queue, 1)
        row = QHBoxLayout()
        b_add = QPushButton("Add songs…")
        b_add.clicked.connect(self._pick_files)
        b_folder = QPushButton("Add folder…")
        b_folder.clicked.connect(self._pick_folder)
        b_clear = QPushButton("Clear finished")
        b_clear.clicked.connect(self._clear_done)
        row.addWidget(b_add)
        row.addWidget(b_folder)
        row.addWidget(b_clear)
        ll.addLayout(row)
        split.addWidget(left)

        # ---- middle: settings
        mid = QFrame()
        mid.setObjectName("panel")
        ml = QVBoxLayout(mid)
        g = QGridLayout()
        r = 0

        def section(text):
            nonlocal r
            l = QLabel(text)
            l.setObjectName("section")
            g.addWidget(l, r, 0, 1, 2)
            r += 1

        section("SEPARATION")
        self.mode = QComboBox()
        for k, v in MODES.items():
            self.mode.addItem(v, k)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        g.addWidget(QLabel("Split into"), r, 0)
        g.addWidget(self.mode, r, 1)
        r += 1
        self.quality = QComboBox()
        self.quality.addItem("Fast — 2 MDX-Net models on the Radeon (~2 min)", "fast")
        self.quality.addItem("Best — BS-Roformer (cleanest)", "best")
        self.quality.addItem("Max — BS-Roformer, extra overlap (slowest)", "max")
        g.addWidget(QLabel("Quality"), r, 0)
        g.addWidget(self.quality, r, 1)
        r += 1
        self.clean = QCheckBox("Clean mode — 2-pass, less bleed (slower)")
        g.addWidget(self.clean, r, 0, 1, 2)
        r += 1
        self.roformer_gpu = QCheckBox("Try Best / clean-up models on the Radeon (experimental)")
        self.roformer_gpu.setToolTip("BS-Roformer normally runs on the CPU. This tries the GPU first and\n"
                                     "finishes on the CPU automatically if it runs out of GPU memory.")
        g.addWidget(self.roformer_gpu, r, 0, 1, 2)
        r += 1

        section("VOCAL CLEAN-UP")
        self.dereverb = QCheckBox("Remove reverb")
        self.deecho = QCheckBox("Remove echo / delay")
        self.denoise = QCheckBox("Remove noise / hiss")
        self.backing = QCheckBox("Split lead and backing vocals")
        self.keep_removed = QCheckBox("Also save what was removed (reverb, echo, noise)")
        for w in (self.dereverb, self.deecho, self.denoise, self.backing, self.keep_removed):
            g.addWidget(w, r, 0, 1, 2)
            r += 1

        section("OUTPUT")
        self.device = QComboBox()
        self.device.addItem("Auto — GPU, fall back to CPU", "auto")
        self.device.addItem("GPU only (Radeon via DirectML)", "gpu")
        self.device.addItem("CPU only", "cpu")
        g.addWidget(QLabel("Processor"), r, 0)
        g.addWidget(self.device, r, 1)
        r += 1
        self.fmt = QComboBox()
        self.fmt.addItem("FLAC (lossless, smaller files)", "FLAC")
        self.fmt.addItem("WAV", "WAV")
        g.addWidget(QLabel("Format"), r, 0)
        g.addWidget(self.fmt, r, 1)
        r += 1
        self.match_rate = QCheckBox("Match the song's sample rate (e.g. 96 / 192 kHz)")
        self.match_rate.setToolTip("Separation runs at 44.1 kHz. This converts the finished stems back to the\n"
                                   "song's own rate so they drop into a hi-res FL Studio project without conversion.")
        g.addWidget(self.match_rate, r, 0, 1, 2)
        r += 1
        self.out_btn = QPushButton()
        self.out_btn.clicked.connect(self._pick_out)
        self.out_dir = ""
        g.addWidget(QLabel("Save to"), r, 0)
        g.addWidget(self.out_btn, r, 1)
        r += 1
        ml.addLayout(g)
        ml.addStretch()

        self.status = QLabel("Ready")
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        ml.addWidget(self.status)
        ml.addWidget(self.bar)
        brow = QHBoxLayout()
        self.go = QPushButton("Separate")
        self.go.setObjectName("go")
        self.go.clicked.connect(self.start)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        brow.addWidget(self.go, 1)
        brow.addWidget(self.stop_btn)
        ml.addLayout(brow)
        split.addWidget(mid)

        # ---- right: results
        right = QFrame()
        right.setObjectName("panel")
        rl = QVBoxLayout(right)
        s2 = QLabel("STEMS  ·  drag into FL Studio")
        s2.setObjectName("section")
        rl.addWidget(s2)
        self.stems = StemList()
        self.stems.currentItemChanged.connect(self._stem_selected)
        self.stems.itemDoubleClicked.connect(lambda _: self._toggle_play())
        rl.addWidget(self.stems, 1)
        prow = QHBoxLayout()
        self.play_btn = QPushButton("▶  Play")
        self.play_btn.clicked.connect(self._toggle_play)
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(self._open_folder)
        prow.addWidget(self.play_btn)
        prow.addWidget(self.open_btn)
        rl.addLayout(prow)
        self.spec = SpectroView()
        self.spec.seek.connect(self._seek)
        rl.addWidget(self.spec, 1)
        self.info = QLabel("")
        self.info.setObjectName("subtitle")
        rl.addWidget(self.info)
        split.addWidget(right)
        split.setSizes([330, 360, 590])

        self.setCentralWidget(root)
        self._mode_changed()

        act = QAction(self)
        act.setShortcut("Space")
        act.triggered.connect(self._toggle_play)
        self.addAction(act)

    def _mode_changed(self):
        mode = self.mode.currentData()
        self.quality.setEnabled(mode != "cleanup")
        self.clean.setEnabled(mode != "cleanup")
        if mode in ("four", "six"):
            self.clean.setText("Clean mode — pull vocals first, then split the rest")
        else:
            self.clean.setText("Clean mode — 2-pass, less bleed (slower)")

    def _update_out_btn(self):
        self.out_btn.setText(self.out_dir or "Next to each song (\u201cVega Stems\u201d folder)")

    # ------------------------------------------------------------ prefs
    def _load_prefs(self):
        s = self.settings
        def idx(combo, val):
            i = combo.findData(val)
            if i >= 0:
                combo.setCurrentIndex(i)
        idx(self.mode, s.value("mode", "vocals"))
        idx(self.quality, s.value("quality2", "fast"))
        idx(self.device, s.value("device", "auto"))
        idx(self.fmt, s.value("fmt2", "FLAC"))
        self.match_rate.setChecked(s.value("match_rate", "true") in (True, "true"))
        for name in ("clean", "dereverb", "deecho", "denoise", "backing", "keep_removed", "roformer_gpu"):
            getattr(self, name).setChecked(s.value(name, "false") in (True, "true"))
        self.out_dir = s.value("out_dir", "") or ""
        self._update_out_btn()
        geo = s.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)

    def _save_prefs(self):
        s = self.settings
        s.setValue("mode", self.mode.currentData())
        s.setValue("quality2", self.quality.currentData())
        s.setValue("device", self.device.currentData())
        s.setValue("fmt2", self.fmt.currentData())
        s.setValue("match_rate", self.match_rate.isChecked())
        for name in ("clean", "dereverb", "deecho", "denoise", "backing", "keep_removed", "roformer_gpu"):
            s.setValue(name, getattr(self, name).isChecked())
        s.setValue("out_dir", self.out_dir)
        s.setValue("geometry", self.saveGeometry())

    def current_settings(self) -> JobSettings:
        return JobSettings(
            mode=self.mode.currentData(), quality=self.quality.currentData(),
            clean=self.clean.isChecked() and self.mode.currentData() != "cleanup",
            dereverb=self.dereverb.isChecked(), deecho=self.deecho.isChecked(),
            denoise=self.denoise.isChecked(), split_backing=self.backing.isChecked(),
            keep_removed=self.keep_removed.isChecked(), device=self.device.currentData(),
            roformer_gpu=self.roformer_gpu.isChecked(),
            output_format=self.fmt.currentData(), output_dir=self.out_dir,
            match_source_rate=self.match_rate.isChecked(),
        )

    # ------------------------------------------------------------ queue
    def add_paths(self, paths):
        added = 0
        for p in paths:
            pp = Path(p)
            files = [pp] if pp.is_file() else sorted(x for x in pp.rglob("*") if x.is_file()) if pp.is_dir() else []
            for f in files:
                if f.suffix.lower() in AUDIO_EXTS and "Vega Stems" not in f.parts:
                    job = Job(str(f))
                    self.jobs.append(job)
                    it = QListWidgetItem()
                    it.setData(Qt.UserRole, job.id)
                    self.queue.addItem(it)
                    self._refresh_item(job)
                    added += 1
        if added and self.queue.currentRow() < 0:
            self.queue.setCurrentRow(0)
        self.status.setText(f"{added} song(s) added" if added else "No audio files found there")

    def _pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add songs", self.settings.value("last_dir", ""),
                                                "Audio (" + " ".join("*" + e for e in sorted(AUDIO_EXTS)) + ")")
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self.add_paths(files)

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add a folder of songs", self.settings.value("last_dir", ""))
        if d:
            self.settings.setValue("last_dir", d)
            self.add_paths([d])

    def _pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "Save stems to", self.out_dir or "")
        self.out_dir = d or ""
        self._update_out_btn()

    def _clear_done(self):
        keep = [j for j in self.jobs if j.status in ("Waiting", "Working") or j is self.running]
        self.jobs = keep
        self.queue.clear()
        for j in keep:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, j.id)
            self.queue.addItem(it)
            self._refresh_item(j)

    def _job_item(self, job):
        for i in range(self.queue.count()):
            if self.queue.item(i).data(Qt.UserRole) == job.id:
                return self.queue.item(i)
        return None

    def _refresh_item(self, job):
        it = self._job_item(job)
        if it is None:
            return
        name = Path(job.path).stem
        if job.status == "Working":
            it.setText(f"⏳  {name}\n      {int(job.frac * 100)}%")
        elif job.status == "Done":
            it.setText(f"✅  {name}\n      {len(job.result['stems'])} stems · {job.result['seconds']:.0f}s")
        elif job.status == "Failed":
            it.setText(f"⚠️  {name}\n      failed — click for details")
        elif job.status == "Stopped":
            it.setText(f"⏹  {name}\n      stopped")
        else:
            it.setText(f"•  {name}\n      waiting")

    # ------------------------------------------------------------ worker
    def _start_worker(self):
        from .worker import worker_main

        ctx = mp.get_context("spawn")
        self.cmd_q, self.evt_q = ctx.Queue(), ctx.Queue()
        self.proc = ctx.Process(target=worker_main, args=(self.cmd_q, self.evt_q), daemon=True)
        self.proc.start()

    def start(self):
        s = self.current_settings()
        if s.mode == "cleanup" and not (s.dereverb or s.deecho or s.denoise or s.split_backing):
            QMessageBox.information(self, "Vega Stems", "Pick at least one vocal clean-up option.")
            return
        waiting = [j for j in self.jobs if j.status in ("Waiting", "Stopped", "Failed")]
        if not waiting:
            self.status.setText("Add some songs first")
            return
        for j in waiting:
            j.status, j.settings = "Waiting", s
            self._refresh_item(j)
        self._save_prefs()
        self._release_player()
        self.go.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._next()

    def _next(self):
        nxt = next((j for j in self.jobs if j.status == "Waiting"), None)
        if nxt is None:
            self.running = None
            self.go.setEnabled(True)
            self.stop_btn.setEnabled(False)
            done = sum(1 for j in self.jobs if j.status == "Done")
            self.status.setText(f"All done — {done} song(s) separated")
            self.bar.setValue(1000)
            return
        if self.proc is None or not self.proc.is_alive():
            self._start_worker()
        self.running = nxt
        nxt.status, nxt.frac = "Working", 0.0
        self._refresh_item(nxt)
        self.cmd_q.put(("job", nxt.id, nxt.path, asdict(nxt.settings)))
        self.status.setText(f"Loading models for {Path(nxt.path).stem}… (first run downloads them)")

    def stop(self):
        if self.running:
            self.running.status = "Stopped"
            self._refresh_item(self.running)
        for j in self.jobs:
            if j.status == "Waiting":
                j.status = "Stopped"
                self._refresh_item(j)
        if self.proc is not None:
            self.proc.terminate()
            self.proc.join(3)
        self.proc = None
        self.running = None
        self.go.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.status.setText("Stopped")
        self.bar.setValue(0)
        self._start_worker()

    def _poll(self):
        if self.evt_q is None:
            return
        import queue as _q
        while True:
            try:
                ev = self.evt_q.get_nowait()
            except (_q.Empty, OSError, EOFError):
                break
            try:
                self._event(ev)
            except Exception as ex:  # never let one bad event kill the UI loop
                self.status.setText(f"UI error: {ex}")
        if self.running and self.proc is not None and not self.proc.is_alive():
            job = self.running
            job.status = "Failed"
            job.result = {"error": "The separation engine crashed (see vega-stems.log).", "stems": {}, "seconds": 0}
            self._refresh_item(job)
            self.proc = None
            self._next()

    def _event(self, ev):
        kind = ev[0]
        if kind == "gpu":
            self.gpu = ev[1]
            if self.gpu.get("directml"):
                self.gpu_label.setText(f"⚡ GPU ready: {self.gpu.get('name') or 'DirectML'}")
                self.gpu_label.setObjectName("gpu")
            else:
                self.gpu_label.setText("CPU mode (no DirectML GPU found)")
                self.gpu_label.setObjectName("gpuoff")
            self.gpu_label.setStyleSheet("")
            self.gpu_label.style().unpolish(self.gpu_label)
            self.gpu_label.style().polish(self.gpu_label)
        elif kind == "progress":
            _, jid, msg, frac = ev
            job = self._by_id(jid)
            if job and job is self.running:
                job.frac = frac
                self._refresh_item(job)
                waiting = sum(1 for j in self.jobs if j.status == "Waiting")
                self.status.setText(f"{Path(job.path).stem}: {msg}" + (f"   ({waiting} more in queue)" if waiting else ""))
                self.bar.setValue(int(frac * 1000))
        elif kind == "done":
            _, jid, res = ev
            job = self._by_id(jid)
            if job is None or job.status == "Stopped":
                return
            job.result = res
            job.status = "Failed" if res.get("error") else "Done"
            self._refresh_item(job)
            if self.queue.currentItem() is self._job_item(job):
                self._show_job(self.queue.currentRow())
            self._next()

    def _by_id(self, jid):
        return next((j for j in self.jobs if j.id == jid), None)

    # ------------------------------------------------------------ results
    def _show_job(self, row):
        self.stems.clear()
        self.spec.set_image(None, "Select a stem to see its spectrogram")
        self.info.setText("")
        if row < 0:
            return
        jid = self.queue.item(row).data(Qt.UserRole)
        job = self._by_id(jid)
        if not job:
            return
        if job.status == "Failed" and job.result:
            self.info.setText("Error: " + str(job.result.get("error", ""))[-400:])
            return
        if not job.result:
            self.info.setText(Path(job.path).name)
            return
        for name, path in job.result["stems"].items():
            it = QListWidgetItem(f"🎚  {name}")
            it.setData(Qt.UserRole, path)
            it.setToolTip(path)
            self.stems.addItem(it)
        self.info.setText(f"{job.result['folder']}   ·   {job.result.get('device_used', '')}   ·   {job.result['seconds']:.0f}s")
        if self.stems.count():
            self.stems.setCurrentRow(0)

    def _stem_selected(self, cur, _prev=None):
        if cur is None:
            return
        path = cur.data(Qt.UserRole)
        self.current_stem = path
        if self.player is not None:
            self.player.stop()
            self.play_btn.setText("▶  Play")
            self.player.setSource(QUrl.fromLocalFile(path))
        if path in self.spec_cache:
            self.spec.set_image(self.spec_cache[path])
        else:
            self.spec.set_image(None, "Drawing spectrogram…")
            self.pool.start(SpecTask(path, self.spec_sig))

    def _spec_ready(self, path, img):
        if img.isNull():
            if path == self.current_stem:
                self.spec.set_image(None, "Couldn't read this file")
            return
        pix = QPixmap.fromImage(img)
        self.spec_cache[path] = pix
        if path == self.current_stem:
            self.spec.set_image(pix)

    def _open_folder(self):
        it = self.queue.currentItem()
        job = self._by_id(it.data(Qt.UserRole)) if it else None
        folder = (job.result or {}).get("folder") if job else None
        if not folder and job:
            folder = job.settings.output_dir if job.settings and job.settings.output_dir else default_output_dir(job.path)
        if folder and os.path.isdir(folder):
            if os.name == "nt":
                os.startfile(folder)  # noqa
            else:
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # ------------------------------------------------------------ playback
    def _setup_player(self):
        self.player = None
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        except Exception:  # playback is optional: never let it stop the app from opening
            self.play_btn.setEnabled(False)
            self.play_btn.setToolTip("Playback unavailable in this build")
            return
        self.player = QMediaPlayer(self)
        self.audio_out = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_out)
        self.player.positionChanged.connect(self._pos_changed)
        self.player.playbackStateChanged.connect(self._state_changed)

    def _release_player(self):
        """Let go of the open stem file so a re-run can overwrite it."""
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        self.current_stem = ""
        self.stems.clear()

    def _toggle_play(self):
        if not self.current_stem or self.player is None:
            return
        from PySide6.QtMultimedia import QMediaPlayer

        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _state_changed(self, st):
        from PySide6.QtMultimedia import QMediaPlayer

        self.play_btn.setText("⏸  Pause" if st == QMediaPlayer.PlayingState else "▶  Play")

    def _pos_changed(self, ms):
        dur = self.player.duration()
        self.spec.set_position(ms / dur if dur > 0 else -1)

    def _seek(self, frac):
        if self.player is None:
            return
        dur = self.player.duration()
        if dur > 0:
            self.player.setPosition(int(frac * dur))
            if self.player.playbackState() != self.player.PlaybackState.PlayingState:
                self.player.play()

    def closeEvent(self, e):
        self._save_prefs()
        try:
            if self.proc is not None and self.proc.is_alive():
                self.cmd_q.put(("quit",))
                self.proc.join(1)
                if self.proc.is_alive():
                    self.proc.terminate()
        except Exception:
            pass
        super().closeEvent(e)


def run_gui(argv):
    app = QApplication(argv)
    app.setApplicationName("Vega Stems")
    app.setOrganizationName("Vega Productions")
    app.setStyle("Fusion")
    pal = app.palette()
    pal.setColor(QPalette.Window, QColor("#121016"))
    pal.setColor(QPalette.Base, QColor("#17141c"))
    pal.setColor(QPalette.Text, QColor("#e9e6ef"))
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)
    w = MainWindow()
    w.show()
    if "--selftest" in argv:
        # CI check: the real window opens, the worker starts and reports the GPU, then quit.
        result = {"ok": False}

        def check():
            result["ok"] = bool(w.gpu) and w.player is not None
            print("selftest gpu:", w.gpu, "player:", w.player is not None, flush=True)
            w.close()
            app.exit(0 if result["ok"] else 3)

        QTimer.singleShot(int(os.environ.get("VEGA_SELFTEST_MS", "20000")), check)
        return app.exec()
    files = [a for a in argv[1:] if os.path.exists(a)]
    if files:
        w.add_paths(files)
    return app.exec()
