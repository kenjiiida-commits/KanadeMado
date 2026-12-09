"""試聴プレイヤー：部分ごとに色分けしたシークバー（ffplayで再生、クリックで好きな所へ）"""
from PySide6.QtCore import QElapsedTimer, QProcess, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

COLORS = ["#cfe3ff", "#ffe2b8", "#d4f2d0", "#f6d3ec", "#e3dcff", "#fff3b0", "#d1f0f0"]


def fmt_time(sec):
    sec = max(0, int(sec))
    return f"{sec // 60}:{sec % 60:02d}"


class SectionBar(QWidget):
    """曲の部分（intro・A・B…）を色の帯で表示し、クリック・ドラッグで位置を選ぶ"""
    seek_requested = Signal(float)

    def __init__(self):
        super().__init__()
        self.duration = 0.0
        self.position = 0.0
        self.markers = []  # [(始まりの秒, 名前)]
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("クリックすると、その場所から再生します")

    def set_song(self, duration, markers):
        self.duration = max(0.1, duration)
        self.markers = list(markers or [])
        self.position = 0.0
        self.update()

    def set_position(self, pos):
        self.position = pos
        self.update()

    def section_at(self, pos):
        name = ""
        for start, n in self.markers:
            if start <= pos + 1e-3:
                name = n
        return name

    def _x(self, sec):
        return 4 + (self.width() - 8) * min(1.0, sec / self.duration) if self.duration else 4

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self.height()
        bar = QRectF(4, 6, self.width() - 8, h - 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#eeeeee"))
        p.drawRoundedRect(bar, 6, 6)
        if self.duration and self.markers:
            # 部分ごとの色の帯（同じ名前は同じ色）
            names = []
            for _, n in self.markers:
                if n not in names:
                    names.append(n)
            bounds = self.markers + [(self.duration, "")]
            f = QFont(self.font())
            f.setPointSizeF(f.pointSizeF() * 0.9)
            p.setFont(f)
            for (start, name), (end, _) in zip(bounds, bounds[1:]):
                x1, x2 = self._x(start), self._x(end)
                r = QRectF(x1 + 1, 6, max(1, x2 - x1 - 2), h - 12)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(COLORS[names.index(name) % len(COLORS)]))
                p.drawRoundedRect(r, 4, 4)
                if r.width() > 22:
                    p.setPen(QColor("#444444"))
                    p.drawText(r, Qt.AlignCenter, name)
        if self.duration:
            # 再生した所までを少し暗く、今の位置に線
            x = self._x(self.position)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 40))
            p.drawRoundedRect(QRectF(4, 6, x - 4, h - 12), 6, 6)
            p.setPen(QPen(QColor("#d0303a"), 3))
            p.drawLine(int(x), 2, int(x), h - 2)

    def _seek_from(self, ev):
        if not self.duration:
            return
        frac = (ev.position().x() - 4) / max(1, self.width() - 8)
        self.seek_requested.emit(max(0.0, min(1.0, frac)) * self.duration)

    def mousePressEvent(self, ev):
        self._seek_from(ev)

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.LeftButton:
            self._seek_from(ev)


class SeekPlayer(QWidget):
    """再生・一時停止ボタン＋シークバー＋時間表示"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = None
        self.duration = 0.0
        self.pos = 0.0          # 一時停止中の位置、または再生を始めた位置
        self.playing = False
        self._killing = False
        self.proc = QProcess(self)
        self.proc.finished.connect(self._finished)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        self.restart_timer = QTimer(self)  # ドラッグ中に何度も再生し直さないため
        self.restart_timer.setSingleShot(True)
        self.restart_timer.setInterval(180)
        self.restart_timer.timeout.connect(self._start_proc)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.btn = QPushButton("▶")
        self.btn.setFixedSize(48, 40)
        self.btn.setEnabled(False)
        self.btn.setToolTip("再生／一時停止（スペースキー）")
        self.btn.clicked.connect(self.toggle)
        self.back_btn = QPushButton("⏮")
        self.back_btn.setFixedSize(40, 40)
        self.back_btn.setEnabled(False)
        self.back_btn.setToolTip("最初から")
        self.back_btn.clicked.connect(lambda: self.seek(0))
        self.bar = SectionBar()
        self.bar.seek_requested.connect(self.seek)
        self.time = QLabel("0:00 / 0:00")
        self.time.setMinimumWidth(90)
        row.addWidget(self.back_btn)
        row.addWidget(self.btn)
        row.addWidget(self.bar, 1)
        row.addWidget(self.time)
        lay.addLayout(row)
        self.where = QLabel("")
        self.where.setStyleSheet("color:#555;")
        lay.addWidget(self.where)

    # ---- 外から使う ----
    def load(self, path, duration, markers):
        self.stop()
        self.path, self.duration, self.pos = path, duration, 0.0
        self.bar.set_song(duration, markers)
        self.btn.setEnabled(True)
        self.back_btn.setEnabled(True)
        self._show()

    def toggle(self):
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self):
        if not self.path:
            return
        if self.pos >= self.duration - 0.2:
            self.pos = 0.0
        self.playing = True
        self.btn.setText("⏸")
        self._start_proc()
        self.timer.start()

    def pause(self):
        if self.playing:
            self.pos = self._now()
        self.playing = False
        self.timer.stop()
        self._kill()
        self.btn.setText("▶")
        self._show()

    def stop(self):
        self.pause()

    def seek(self, sec):
        if self.playing:
            self._kill()
            self.restart_timer.start()
        self.pos = max(0.0, min(self.duration, sec))
        self._show()

    # ---- 中の動き ----
    def _now(self):
        if self.playing and self.clock.isValid() and self.proc.state() != QProcess.NotRunning:
            return min(self.duration, self.pos + self.clock.elapsed() / 1000.0)
        return self.pos

    def _start_proc(self):
        if not self.playing:
            return
        self._kill()
        self.proc.start("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet",
                                   "-ss", f"{self.pos:.2f}", self.path])
        self.clock.restart()

    def _kill(self):
        if self.proc.state() != QProcess.NotRunning:
            # 止めた位置を確定させてから止める
            if self.playing and self.clock.isValid():
                self.pos = min(self.duration, self.pos + self.clock.elapsed() / 1000.0)
                self.clock.invalidate()
            self._killing = True
            self.proc.kill()
            self.proc.waitForFinished(1000)
            self._killing = False

    def _finished(self, *_):
        if self._killing:
            return
        # 最後まで再生した
        self.playing = False
        self.timer.stop()
        self.pos = self.duration
        self.btn.setText("▶")
        self._show()

    def _tick(self):
        self._show()

    def _show(self):
        now = self._now()
        self.bar.set_position(now)
        self.time.setText(f"{fmt_time(now)} / {fmt_time(self.duration)}")
        sec = self.bar.section_at(now)
        self.where.setText(f"いま：{sec}" if sec else "")
