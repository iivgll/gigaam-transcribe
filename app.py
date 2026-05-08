#!/usr/bin/env python3
"""GigaAM Transcribe — GUI с очередью, отменой и историей."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QAction, QFont, QIcon
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gigaam_core import Cancelled, TranscriptionMeta, transcribe
from history import History, HistoryEntry


VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mp3", ".wav", ".m4a", ".flac", ".ogg"}


# ─────────────────────────── модель данных ────────────────────────────


@dataclass
class Job:
    id: int
    video_path: Path
    out_dir: Optional[Path]
    diarize: bool                 # делать ли разделение по спикерам
    speakers: Optional[int]       # точное число (None → авто, игнорируется если diarize=False)
    state: str = "queued"         # queued | running | done | failed | cancelled
    phase: int = 0
    total_phases: int = 5
    phase_label: str = ""
    sub_progress: float = 0.0
    txt_path: Optional[Path] = None
    srt_path: Optional[Path] = None
    error: str = ""
    meta: Optional[TranscriptionMeta] = None


# ─────────────────────────── воркер ────────────────────────────


class JobWorker(QThread):
    """Один поток, тянет из очереди, шлёт сигналы."""
    started_job = pyqtSignal(int)
    phase_changed = pyqtSignal(int, int, int, str)   # job_id, phase, total_phases, label
    sub_progress = pyqtSignal(int, float)            # job_id, 0..1
    finished_job = pyqtSignal(int, object)           # job_id, meta
    failed_job = pyqtSignal(int, str)                # job_id, traceback
    cancelled_job = pyqtSignal(int)
    queue_empty = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.q: queue.Queue[Job] = queue.Queue()
        self.cancel_current = threading.Event()
        self._stop = threading.Event()
        self.current_job_id: Optional[int] = None

    def submit(self, job: Job):
        self.q.put(job)

    def cancel(self, job_id: int):
        if self.current_job_id == job_id:
            self.cancel_current.set()

    def stop(self):
        self._stop.set()
        self.cancel_current.set()
        self.q.put(None)  # type: ignore

    def run(self):
        while not self._stop.is_set():
            try:
                job = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            if job is None:
                break

            self.current_job_id = job.id
            self.cancel_current.clear()
            self.started_job.emit(job.id)

            try:
                txt, srt, meta = transcribe(
                    job.video_path,
                    out_dir=job.out_dir,
                    diarize=job.diarize,
                    speakers=job.speakers,
                    on_phase=lambda n, total, label, jid=job.id: self.phase_changed.emit(jid, n, total, label),
                    on_progress=lambda p, jid=job.id: self.sub_progress.emit(jid, p),
                    is_cancelled=self.cancel_current.is_set,
                )
                job.txt_path = txt
                job.srt_path = srt
                job.meta = meta
                self.finished_job.emit(job.id, meta)
            except Cancelled:
                self.cancelled_job.emit(job.id)
            except Exception:
                self.failed_job.emit(job.id, traceback.format_exc())
            finally:
                self.current_job_id = None
                if self.q.empty():
                    self.queue_empty.emit()


# ─────────────────────────── UI: строка задачи ────────────────────────────


class JobRow(QWidget):
    cancel_clicked = pyqtSignal(int)
    open_clicked = pyqtSignal(int)
    reveal_clicked = pyqtSignal(int)
    remove_clicked = pyqtSignal(int)

    def __init__(self, job: Job):
        super().__init__()
        self.job_id = job.id

        L = QVBoxLayout(self)
        L.setContentsMargins(10, 8, 10, 8)
        L.setSpacing(4)

        top = QHBoxLayout()
        self.name_label = QLabel(f"📹 {job.video_path.name}")
        f = QFont(); f.setBold(True)
        self.name_label.setFont(f)
        top.addWidget(self.name_label, 1)

        self.state_label = QLabel("в очереди")
        self.state_label.setStyleSheet("color: #888;")
        top.addWidget(self.state_label)

        self.cancel_btn = QPushButton("Отменить")
        self.cancel_btn.setFixedHeight(24)
        self.cancel_btn.clicked.connect(lambda: self.cancel_clicked.emit(self.job_id))
        self.cancel_btn.setVisible(False)
        top.addWidget(self.cancel_btn)

        self.open_btn = QPushButton("Открыть .txt")
        self.open_btn.setFixedHeight(24)
        self.open_btn.clicked.connect(lambda: self.open_clicked.emit(self.job_id))
        self.open_btn.setVisible(False)
        top.addWidget(self.open_btn)

        self.reveal_btn = QPushButton("В Finder")
        self.reveal_btn.setFixedHeight(24)
        self.reveal_btn.clicked.connect(lambda: self.reveal_clicked.emit(self.job_id))
        self.reveal_btn.setVisible(False)
        top.addWidget(self.reveal_btn)

        self.remove_btn = QPushButton("✕")
        self.remove_btn.setFixedSize(24, 24)
        self.remove_btn.setStyleSheet("QPushButton { color: #999; border: none; }")
        self.remove_btn.clicked.connect(lambda: self.remove_clicked.emit(self.job_id))
        top.addWidget(self.remove_btn)

        L.addLayout(top)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p%")
        self.progress.setFixedHeight(8)
        L.addWidget(self.progress)

        self.phase_label = QLabel("")
        self.phase_label.setStyleSheet("color: #555; font-size: 12px;")
        L.addWidget(self.phase_label)

    def update_from_job(self, job: Job):
        # суммарный прогресс: завершённые фазы + sub_progress текущей
        total = 0.0
        if job.phase > 0:
            total = ((job.phase - 1) + job.sub_progress) / max(1, job.total_phases)
        self.progress.setValue(int(total * 1000))

        if job.state == "queued":
            self.state_label.setText("в очереди")
            self.state_label.setStyleSheet("color: #888;")
            self.phase_label.setText("")
            self.cancel_btn.setVisible(False)
        elif job.state == "running":
            self.state_label.setText("идёт")
            self.state_label.setStyleSheet("color: #0a7;")
            pct = int(job.sub_progress * 100)
            self.phase_label.setText(f"[{job.phase}/{job.total_phases}] {job.phase_label}… {pct}%")
            self.cancel_btn.setVisible(True)
            self.open_btn.setVisible(False)
            self.reveal_btn.setVisible(False)
            self.remove_btn.setVisible(False)
        elif job.state == "done":
            self.state_label.setText("✓ готово")
            self.state_label.setStyleSheet("color: #0a7;")
            extra = ""
            if job.meta:
                extra = f" · {int(job.meta.duration_sec // 60)}:{int(job.meta.duration_sec % 60):02d}"
                if job.meta.num_speakers:
                    extra += f" · {job.meta.num_speakers} спикер(ов)"
                else:
                    extra += " · без разделения"
            self.phase_label.setText(f"Готово{extra}")
            self.progress.setValue(1000)
            self.cancel_btn.setVisible(False)
            self.open_btn.setVisible(True)
            self.reveal_btn.setVisible(True)
            self.remove_btn.setVisible(True)
        elif job.state == "cancelled":
            self.state_label.setText("отменено")
            self.state_label.setStyleSheet("color: #999;")
            self.phase_label.setText("Отменено пользователем")
            self.cancel_btn.setVisible(False)
            self.remove_btn.setVisible(True)
        elif job.state == "failed":
            self.state_label.setText("✗ ошибка")
            self.state_label.setStyleSheet("color: #c33;")
            first_line = job.error.strip().split("\n")[-1][:120]
            self.phase_label.setText(first_line)
            self.cancel_btn.setVisible(False)
            self.remove_btn.setVisible(True)


# ─────────────────────────── главное окно ────────────────────────────


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("GigaAM Transcribe")
        self.setMinimumSize(720, 560)
        self.setAcceptDrops(True)

        self.jobs: dict[int, Job] = {}
        self.rows: dict[int, JobRow] = {}
        self.next_job_id = 1
        self.history = History.load()

        self.worker = JobWorker()
        self.worker.started_job.connect(self.on_started)
        self.worker.phase_changed.connect(self.on_phase)
        self.worker.sub_progress.connect(self.on_subprogress)
        self.worker.finished_job.connect(self.on_finished)
        self.worker.failed_job.connect(self.on_failed)
        self.worker.cancelled_job.connect(self.on_cancelled)
        self.worker.start()

        # ─── tabs
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(self._build_queue_tab(), "Очередь")
        self.tabs.addTab(self._build_history_tab(), "История")
        self._refresh_history_list()

    # ─── Queue tab
    def _build_queue_tab(self) -> QWidget:
        w = QWidget()
        L = QVBoxLayout(w)
        L.setContentsMargins(16, 16, 16, 16)
        L.setSpacing(10)

        # Drop hint
        self.drop_hint = QLabel("Перетащи видео в окно, или нажми «Добавить файл…»")
        self.drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_hint.setStyleSheet(
            "QLabel { padding: 14px; border: 2px dashed #bbb; border-radius: 10px; "
            "color: #666; background: #fafafa; }"
        )
        L.addWidget(self.drop_hint)

        # settings row
        s_row = QHBoxLayout()
        s_row.addWidget(QLabel("Спикеры:"))
        self.sp_combo = QComboBox()
        self.sp_combo.setMinimumWidth(220)
        # (label, diarize, speakers)
        self.sp_combo.addItem("Без разделения (просто текст)", ("none",))
        self.sp_combo.addItem("Авто (определить число)",       ("auto",))
        for n in range(2, 11):
            self.sp_combo.addItem(f"Точно {n}",                ("exact", n))
        self.sp_combo.setCurrentIndex(0)
        s_row.addWidget(self.sp_combo)

        s_row.addSpacing(20)
        s_row.addWidget(QLabel("Сохранять в:"))
        self.save_label = QLabel("рядом с видео")
        self.save_label.setStyleSheet("color: #666;")
        self.save_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        s_row.addWidget(self.save_label)
        s_row.addStretch(1)

        self.choose_dir_btn = QPushButton("Выбрать…")
        self.choose_dir_btn.clicked.connect(self.choose_dir)
        s_row.addWidget(self.choose_dir_btn)
        self.reset_dir_btn = QPushButton("×")
        self.reset_dir_btn.setFixedWidth(28)
        self.reset_dir_btn.clicked.connect(self.reset_dir)
        self.reset_dir_btn.setEnabled(False)
        s_row.addWidget(self.reset_dir_btn)

        self.out_dir: Optional[Path] = None
        L.addLayout(s_row)

        # add file button
        b_row = QHBoxLayout()
        self.add_btn = QPushButton("Добавить файл…")
        self.add_btn.clicked.connect(self.add_via_dialog)
        b_row.addWidget(self.add_btn)
        b_row.addStretch()
        self.clear_done_btn = QPushButton("Очистить завершённые")
        self.clear_done_btn.clicked.connect(self.clear_done)
        b_row.addWidget(self.clear_done_btn)
        L.addLayout(b_row)

        # job list
        self.job_list = QListWidget()
        self.job_list.setSpacing(4)
        self.job_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.job_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.job_list.setStyleSheet("""
            QListWidget {
                background: transparent;
                border: none;
            }
            QListWidget::item {
                background: #ffffff;
                border: 1px solid #e2e2e2;
                border-radius: 10px;
            }
            QListWidget::item:hover {
                background: #fafafa;
                border: 1px solid #d0d0d0;
            }
        """)
        L.addWidget(self.job_list, 1)

        return w

    # ─── History tab
    def _build_history_tab(self) -> QWidget:
        w = QWidget()
        L = QVBoxLayout(w)
        L.setContentsMargins(16, 16, 16, 16)

        top = QHBoxLayout()
        top.addWidget(QLabel("История транскрипций"))
        top.addStretch()
        self.clear_history_btn = QPushButton("Очистить историю")
        self.clear_history_btn.clicked.connect(self.clear_history)
        top.addWidget(self.clear_history_btn)
        L.addLayout(top)

        self.history_list = QListWidget()
        self.history_list.itemDoubleClicked.connect(self.history_open)
        L.addWidget(self.history_list, 1)

        h_btn_row = QHBoxLayout()
        self.h_open_btn = QPushButton("Открыть .txt")
        self.h_open_btn.clicked.connect(self.history_open)
        self.h_reveal_btn = QPushButton("Показать в Finder")
        self.h_reveal_btn.clicked.connect(self.history_reveal)
        h_btn_row.addWidget(self.h_open_btn)
        h_btn_row.addWidget(self.h_reveal_btn)
        h_btn_row.addStretch()
        L.addLayout(h_btn_row)

        return w

    def _refresh_history_list(self):
        self.history_list.clear()
        for e in self.history.entries:
            ts = datetime.fromisoformat(e.timestamp).strftime("%d.%m.%Y %H:%M")
            name = Path(e.video_path).name
            extra = []
            if e.duration_sec:
                extra.append(f"{int(e.duration_sec // 60)}:{int(e.duration_sec % 60):02d}")
            if e.num_speakers:
                extra.append(f"{e.num_speakers} спикер(ов)")
            extra_str = " · " + " · ".join(extra) if extra else ""
            item = QListWidgetItem(f"{ts}   {name}{extra_str}")
            item.setData(Qt.ItemDataRole.UserRole, e)
            if not Path(e.txt_path).exists():
                item.setForeground(Qt.GlobalColor.gray)
                item.setText(item.text() + "  (файл удалён)")
            self.history_list.addItem(item)

    def history_open(self):
        item = self.history_list.currentItem()
        if not item:
            return
        e: HistoryEntry = item.data(Qt.ItemDataRole.UserRole)
        if Path(e.txt_path).exists():
            subprocess.run(["open", e.txt_path])

    def history_reveal(self):
        item = self.history_list.currentItem()
        if not item:
            return
        e: HistoryEntry = item.data(Qt.ItemDataRole.UserRole)
        if Path(e.txt_path).exists():
            subprocess.run(["open", "-R", e.txt_path])

    def clear_history(self):
        if QMessageBox.question(self, "GigaAM", "Очистить историю?") == QMessageBox.StandardButton.Yes:
            self.history.clear()
            self._refresh_history_list()

    # ─── drag-drop
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.suffix.lower() in VIDEO_EXTS:
                self.add_job(p)

    # ─── settings
    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(
            self, "Папка для сохранения",
            str(self.out_dir or Path.home() / "Desktop"),
        )
        if d:
            self.out_dir = Path(d)
            self.save_label.setText(str(self.out_dir))
            self.reset_dir_btn.setEnabled(True)

    def reset_dir(self):
        self.out_dir = None
        self.save_label.setText("рядом с видео")
        self.reset_dir_btn.setEnabled(False)

    # ─── jobs
    def add_via_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выбери видео", str(Path.home() / "Desktop"),
            "Видео и аудио (*.mp4 *.mov *.m4v *.mkv *.avi *.webm *.mp3 *.wav *.m4a *.flac *.ogg);;Все файлы (*.*)"
        )
        for p in paths:
            self.add_job(Path(p))

    def add_job(self, video: Path):
        # читаем выбор из combo
        choice = self.sp_combo.currentData()
        if choice[0] == "none":
            diarize = False
            speakers = None
        elif choice[0] == "auto":
            diarize = True
            speakers = None
        else:  # ("exact", N)
            diarize = True
            speakers = choice[1]

        if diarize and not os.environ.get("HF_TOKEN"):
            QMessageBox.critical(self, "GigaAM",
                                 "Для разделения по спикерам нужен HF_TOKEN.\n\n"
                                 "Добавь в ~/.zshrc:\nexport HF_TOKEN=hf_xxxxx\n\n"
                                 "и перезапусти приложение.\n\n"
                                 "Либо выбери «Без разделения» — токен не понадобится.")
            return

        job = Job(
            id=self.next_job_id,
            video_path=video,
            out_dir=self.out_dir,
            diarize=diarize,
            speakers=speakers,
        )
        self.next_job_id += 1
        self.jobs[job.id] = job

        item = QListWidgetItem(self.job_list)
        row = JobRow(job)
        row.cancel_clicked.connect(self.on_cancel_clicked)
        row.open_clicked.connect(self.on_open_clicked)
        row.reveal_clicked.connect(self.on_reveal_clicked)
        row.remove_clicked.connect(self.on_remove_clicked)
        item.setSizeHint(row.sizeHint())
        self.job_list.setItemWidget(item, row)
        self.rows[job.id] = row
        row.update_from_job(job)

        self.worker.submit(job)

    def clear_done(self):
        for jid in list(self.jobs.keys()):
            if self.jobs[jid].state in ("done", "cancelled", "failed"):
                self._remove_row(jid)

    def _remove_row(self, jid: int):
        if jid not in self.rows:
            return
        row = self.rows.pop(jid)
        for i in range(self.job_list.count()):
            it = self.job_list.item(i)
            if self.job_list.itemWidget(it) is row:
                self.job_list.takeItem(i)
                break
        self.jobs.pop(jid, None)

    # ─── worker callbacks
    def on_started(self, jid: int):
        job = self.jobs.get(jid)
        if not job: return
        job.state = "running"
        self.rows[jid].update_from_job(job)

    def on_phase(self, jid: int, n: int, total: int, label: str):
        job = self.jobs.get(jid)
        if not job: return
        job.phase = n
        job.total_phases = total
        job.phase_label = label
        job.sub_progress = 0.0
        self.rows[jid].update_from_job(job)

    def on_subprogress(self, jid: int, p: float):
        job = self.jobs.get(jid)
        if not job: return
        job.sub_progress = p
        self.rows[jid].update_from_job(job)

    def on_finished(self, jid: int, meta: TranscriptionMeta):
        job = self.jobs.get(jid)
        if not job: return
        job.state = "done"
        job.meta = meta
        self.rows[jid].update_from_job(job)

        # история
        if not job.diarize:
            sp_arg = "off"
        elif job.speakers is None:
            sp_arg = "auto"
        else:
            sp_arg = str(job.speakers)
        self.history.add(
            video_path=str(job.video_path),
            txt_path=str(job.txt_path),
            srt_path=str(job.srt_path),
            duration_sec=meta.duration_sec,
            num_speakers=meta.num_speakers,
            num_segments=meta.num_segments,
            speakers_arg=sp_arg,
        )
        self._refresh_history_list()

    def on_failed(self, jid: int, tb: str):
        job = self.jobs.get(jid)
        if not job: return
        job.state = "failed"
        job.error = tb
        self.rows[jid].update_from_job(job)

    def on_cancelled(self, jid: int):
        job = self.jobs.get(jid)
        if not job: return
        job.state = "cancelled"
        self.rows[jid].update_from_job(job)

    def on_cancel_clicked(self, jid: int):
        job = self.jobs.get(jid)
        if not job: return
        if job.state == "queued":
            job.state = "cancelled"
            self.rows[jid].update_from_job(job)
        elif job.state == "running":
            self.worker.cancel(jid)

    def on_open_clicked(self, jid: int):
        job = self.jobs.get(jid)
        if job and job.txt_path and job.txt_path.exists():
            subprocess.run(["open", str(job.txt_path)])

    def on_reveal_clicked(self, jid: int):
        job = self.jobs.get(jid)
        if job and job.txt_path and job.txt_path.exists():
            subprocess.run(["open", "-R", str(job.txt_path)])

    def on_remove_clicked(self, jid: int):
        self._remove_row(jid)

    def closeEvent(self, e):
        self.worker.stop()
        self.worker.wait(2000)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("GigaAM Transcribe")
    icon_path = Path(__file__).parent / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    w = MainWindow()
    w.show()
    # видео переданы как аргументы (drop на иконку app) → добавляем в очередь
    for arg in sys.argv[1:]:
        p = Path(arg)
        if p.exists() and p.suffix.lower() in VIDEO_EXTS:
            w.add_job(p)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
