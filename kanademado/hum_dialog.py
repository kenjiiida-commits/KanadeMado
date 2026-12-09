"""鼻歌から作る画面：録音（またはボイスメモ）→ 音符 → 指示ファイル"""
import datetime
import os
import shutil
import signal

from PySide6.QtCore import QElapsedTimer, QProcess, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QLabel, QPlainTextEdit, QPushButton, QRadioButton, QSpinBox, QVBoxLayout,
)

from . import hum

AUDIO_FILTER = "録音・ボイスメモ (*.wav *.m4a *.mp3 *.ogg *.oga *.opus *.webm *.3gp *.aac *.flac *.amr);;すべて (*)"
MAX_REC_SEC = 90


class TranscribeWorker(QThread):
    done = Signal(object, object)
    failed = Signal(str)

    def __init__(self, path, opts):
        super().__init__()
        self.path, self.opts = path, opts

    def run(self):
        try:
            doc, info = hum.transcribe(self.path, **self.opts)
            self.done.emit(doc, info)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


def recorder_command(path):
    """使える録音コマンドを選ぶ（arecord → ffmpegでPulseAudio/PipeWire）"""
    if shutil.which("arecord"):
        return "arecord", ["-q", "-f", "S16_LE", "-r", "44100", "-c", "1", path]
    if shutil.which("ffmpeg"):
        return "ffmpeg", ["-y", "-v", "error", "-f", "pulse", "-i", "default", "-ac", "1", path]
    return None, None


class HumDialog(QDialog):
    def __init__(self, parent, hum_dir, workdir):
        super().__init__(parent)
        self.setWindowTitle("🎤 鼻歌から作る")
        self.resize(640, 640)
        self.hum_dir = hum_dir
        self.workdir = workdir
        self.audio = None          # 使う録音ファイル
        self.result_doc = None
        self.worker = None
        self.rec = QProcess(self)
        self.rec.finished.connect(self._rec_finished)
        self.rec_clock = QElapsedTimer()
        self.rec_timer = QTimer(self)
        self.rec_timer.setInterval(200)
        self.rec_timer.timeout.connect(self._rec_tick)
        self.player = QProcess(self)
        self.player.finished.connect(lambda *_: self.listen_btn.setText("▶ 聴く"))

        lay = QVBoxLayout(self)
        tip = QLabel("「ルー」「ラー」など同じ言葉で、はっきり歌うと読み取りやすくなります。"
                     "最初に歌った音が1小節目の1拍目になります。")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        # ① 録音
        lay.addWidget(self._head("① 鼻歌を用意する"))
        row = QHBoxLayout()
        self.rec_btn = QPushButton("🎙 録音する")
        self.rec_btn.setMinimumHeight(42)
        self.rec_btn.clicked.connect(self._toggle_rec)
        file_btn = QPushButton("📂 ボイスメモを選ぶ")
        file_btn.setMinimumHeight(42)
        file_btn.clicked.connect(self._pick_file)
        self.listen_btn = QPushButton("▶ 聴く")
        self.listen_btn.setMinimumHeight(42)
        self.listen_btn.setEnabled(False)
        self.listen_btn.clicked.connect(self._listen)
        row.addWidget(self.rec_btn)
        row.addWidget(file_btn)
        row.addWidget(self.listen_btn)
        lay.addLayout(row)
        self.rec_lbl = QLabel("まだ鼻歌がありません")
        lay.addWidget(self.rec_lbl)

        # ② 設定
        lay.addWidget(self._head("② 読み取り方"))
        r1 = QHBoxLayout()
        self.auto_tempo = QCheckBox("テンポは自動")
        self.auto_tempo.setChecked(True)
        self.tempo = QSpinBox()
        self.tempo.setRange(40, 200)
        self.tempo.setValue(90)
        self.tempo.setSuffix(" BPM")
        self.tempo.setEnabled(False)
        self.auto_tempo.toggled.connect(lambda on: self.tempo.setEnabled(not on))
        r1.addWidget(self.auto_tempo)
        r1.addWidget(self.tempo)
        r1.addSpacing(16)
        r1.addWidget(QLabel("音の細かさ"))
        self.g8 = QRadioButton("8分音符まで")
        self.g16 = QRadioButton("16分音符まで")
        self.grid_group = QButtonGroup(self)
        self.grid_group.addButton(self.g8)
        self.grid_group.addButton(self.g16)
        self.g8.setChecked(True)
        r1.addWidget(self.g8)
        r1.addWidget(self.g16)
        r1.addStretch()
        lay.addLayout(r1)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("高さ"))
        self.octave = QComboBox()
        for label, key in (("自動（聴きやすい高さ）", "auto"), ("歌ったまま", "same"),
                           ("1オクターブ上げる", "up"), ("1オクターブ下げる", "down")):
            self.octave.addItem(label, key)
        r2.addWidget(self.octave)
        self.snap = QCheckBox("音階に合わせる（音程のずれを直す）")
        self.snap.setChecked(True)
        r2.addWidget(self.snap)
        r2.addStretch()
        lay.addLayout(r2)

        # ③ 結果
        self.go_btn = QPushButton("🎵 音符にする")
        self.go_btn.setMinimumHeight(42)
        self.go_btn.setEnabled(False)
        self.go_btn.clicked.connect(self._transcribe)
        lay.addWidget(self.go_btn)
        self.result_lbl = QLabel("")
        self.result_lbl.setWordWrap(True)
        lay.addWidget(self.result_lbl)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.preview.setPlaceholderText("ここに読み取った音符が出ます")
        lay.addWidget(self.preview, 1)

        btns = QDialogButtonBox()
        self.use_btn = btns.addButton("✅ この曲を使う", QDialogButtonBox.AcceptRole)
        self.use_btn.setEnabled(False)
        btns.addButton("閉じる", QDialogButtonBox.RejectRole)
        self.use_btn.clicked.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _head(self, text):
        lbl = QLabel(text)
        lbl.setFont(QFont("", 11, QFont.Bold))
        return lbl

    # ---------- 録音 ----------
    def _new_path(self, ext=".wav"):
        os.makedirs(self.hum_dir, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        return os.path.join(self.hum_dir, f"鼻歌_{stamp}{ext}")

    def _toggle_rec(self):
        if self.rec.state() != QProcess.NotRunning:
            self._stop_rec()
            return
        self._stop_listen()
        path = self._new_path()
        prog, args = recorder_command(path)
        if not prog:
            self.rec_lbl.setText("❌ 録音の部品がありません（sudo apt install alsa-utils）。"
                                 "スマホのボイスメモを使ってください。")
            return
        self._rec_path = path
        self.rec.start(prog, args)
        if not self.rec.waitForStarted(2000):
            self.rec_lbl.setText("❌ 録音を始められませんでした")
            return
        self.rec_clock.restart()
        self.rec_timer.start()
        self.rec_btn.setText("⏹ 止める")
        self.rec_lbl.setText("🔴 録音中… 0秒")

    def _stop_rec(self):
        if self.rec.state() == QProcess.NotRunning:
            return
        # arecordもffmpegも Ctrl+C（SIGINT）でファイルをきちんと閉じる
        os.kill(int(self.rec.processId()), signal.SIGINT)
        if not self.rec.waitForFinished(3000):
            self.rec.kill()

    def _rec_tick(self):
        sec = self.rec_clock.elapsed() / 1000
        self.rec_lbl.setText(f"🔴 録音中… {sec:.0f}秒（もう一度押すと止まります）")
        if sec >= MAX_REC_SEC:
            self._stop_rec()

    def _rec_finished(self, *_):
        self.rec_timer.stop()
        self.rec_btn.setText("🎙 録音し直す")
        path = getattr(self, "_rec_path", None)
        if path and os.path.exists(path) and os.path.getsize(path) > 2000:
            self._set_audio(path, f"🎙 録音しました（{self.rec_clock.elapsed() / 1000:.0f}秒）："
                                  f"{os.path.basename(path)}")
            self._transcribe()
        else:
            self.rec_lbl.setText("❌ 録音できませんでした。マイクの設定を確かめるか、"
                                 "スマホのボイスメモを使ってください。")

    def _pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "鼻歌の録音を選ぶ", os.path.expanduser("~"),
                                              AUDIO_FILTER)
        if not path:
            return
        # 大切な鼻歌なので、かなで窓のフォルダにも控えを残す
        keep = self._new_path(os.path.splitext(path)[1].lower() or ".wav")
        try:
            shutil.copyfile(path, keep)
        except OSError:
            keep = path
        self._set_audio(keep, f"📂 {os.path.basename(path)}（控えを「鼻歌」フォルダに保存）")
        self._transcribe()

    def _set_audio(self, path, text):
        self.audio = path
        self.rec_lbl.setText(text)
        self.listen_btn.setEnabled(True)
        self.go_btn.setEnabled(True)

    def _listen(self):
        if self.player.state() != QProcess.NotRunning:
            self._stop_listen()
            return
        self.player.start("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet", self.audio])
        self.listen_btn.setText("■ 止める")

    def _stop_listen(self):
        if self.player.state() != QProcess.NotRunning:
            self.player.kill()
            self.player.waitForFinished(1000)
        self.listen_btn.setText("▶ 聴く")

    # ---------- 音符にする ----------
    def _opts(self):
        return {
            "grid": "eighth" if self.g8.isChecked() else "sixteenth",
            "tempo": None if self.auto_tempo.isChecked() else self.tempo.value(),
            "octave": self.octave.currentData(),
            "snap": self.snap.isChecked(),
        }

    def _transcribe(self):
        if not self.audio or (self.worker and self.worker.isRunning()):
            return
        self.go_btn.setEnabled(False)
        self.use_btn.setEnabled(False)
        self.result_lbl.setText("🎵 読み取り中…")
        self.worker = TranscribeWorker(self.audio, self._opts())
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _done(self, doc, info):
        self.go_btn.setEnabled(True)
        mode = "長調" if info["mode"] == "major" else "短調"
        tune = info["tuning_cents"]
        tune_txt = f"／全体の音程のずれ {tune:+d}セントを直しました" if abs(tune) >= 10 else ""
        octv = {1: "／1オクターブ上げました", 2: "／2オクターブ上げました",
                -1: "／1オクターブ下げました", -2: "／2オクターブ下げました"}.get(info["octave_shift"], "")
        self.result_lbl.setText(
            f"✅ 音 {info['notes']}個・{info['bars']}小節／調 {info['key']}（{mode}）／"
            f"テンポ {info['tempo']}{tune_txt}{octv}\n"
            "違っていたら、テンポを手で決めたり、細かさを変えて「音符にする」をもう一度。")
        if self.auto_tempo.isChecked():
            self.tempo.setValue(info["tempo"])
        sec = doc["sections"]["hum"]
        bars = sec["melody"].split(" | ")
        lines = [f"{i + 1:>2}小節  {c:<6} {m}" for i, (c, m) in enumerate(zip(sec["chords"], bars))]
        self.preview.setPlainText("\n".join(lines))
        stamp = datetime.datetime.now().strftime("%m/%d %H:%M")
        doc["title"] = f"鼻歌の曲（{stamp}）"
        self.result_doc = doc
        self.use_btn.setEnabled(True)

    def _failed(self, msg):
        self.go_btn.setEnabled(True)
        self.result_lbl.setText(f"❌ {msg}")

    def done(self, r):
        self._stop_rec()
        self._stop_listen()
        super().done(r)
