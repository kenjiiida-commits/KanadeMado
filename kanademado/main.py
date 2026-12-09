"""かなで窓（KanadeMado）— 動画BGMをかんたんに作るUbuntu用ソフト"""
import copy
import datetime
import os
import random
import shutil
import subprocess
import sys
import tempfile

from PySide6.QtCore import Qt, QThread, Signal, QProcess, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QPushButton, QRadioButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from . import composer, kanade, render
from .seekbar import SeekPlayer
from .hum_dialog import HumDialog

VERSION = "0.3.0"
APP_NAME = "かなで窓"
SAVE_DIR = os.path.join(os.path.expanduser("~"), "Music", "KanadeMado")
KANADE_FILTER = "かなで窓の指示ファイル (*.kanade *.kanade.json *.json);;すべて (*)"
CHAT_DIR = os.path.join(SAVE_DIR, "チャット用")
HUM_DIR = os.path.join(SAVE_DIR, "鼻歌")
DOWNLOAD_DIRS = [os.path.expanduser("~/ダウンロード"), os.path.expanduser("~/Downloads")]


def show_in_file_manager(path):
    """ファイルマネージャーでファイルを選んだ状態で開く（だめならフォルダを開く）"""
    uri = QUrl.fromLocalFile(path).toString()
    r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                        "--object-path", "/org/freedesktop/FileManager1",
                        "--method", "org.freedesktop.FileManager1.ShowItems", f"['{uri}']", ""],
                       capture_output=True)
    if r.returncode != 0:
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


def newest_download():
    """ダウンロードフォルダでいちばん新しい指示ファイルを探す"""
    found = []
    for d in DOWNLOAD_DIRS:
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            if name.endswith((".kanade", ".kanade.json", ".json")):
                p = os.path.join(d, name)
                found.append((os.path.getmtime(p), p))
    for _, p in sorted(found, reverse=True):
        try:
            return p, kanade.load(p)
        except (OSError, kanade.KanadeError):
            continue  # かなで窓のファイルでない .json は飛ばす
    return None, None


class MakeWorker(QThread):
    done = Signal(str, float, object)
    failed = Signal(str)

    def __init__(self, doc, seconds, ending, seed, workdir):
        super().__init__()
        self.doc, self.seconds, self.ending, self.seed = doc, seconds, ending, seed
        self.workdir = workdir

    def run(self):
        try:
            markers = []
            path, dur = render.render_doc(self.doc, self.workdir, f"song_{self.seed}.wav",
                                          self.seconds, self.ending, self.seed, markers)
            self.done.emit(path, dur, markers)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class PresetCard(QRadioButton):
    def __init__(self, key, p):
        super().__init__(f"{p['label']}\n{p['desc']}")
        self.key = key
        self.setMinimumHeight(60)
        self.setStyleSheet(
            "QRadioButton{padding:8px;border:1px solid #c9c9c9;border-radius:8px;}"
            "QRadioButton:checked{border:2px solid #3a7bd5;background:#eaf2ff;}"
        )


# ------------------------------------------------------------ Claudeに頼む
class ClaudeDialog(QDialog):
    """Claudeに渡す頼み文を作ってコピーし、返事を貼り付けてもらう"""

    def __init__(self, parent, mood, seconds, tempo, current_doc):
        super().__init__(parent)
        self.setWindowTitle("Claudeに頼む")
        self.resize(620, 560)
        self.result_doc = None
        self.current_doc = current_doc
        lay = QVBoxLayout(self)

        lay.addWidget(QLabel("<b>① 何を頼みますか？</b>"))
        self.kind = QButtonGroup(self)
        self.k_new = QRadioButton("新しく曲を作ってもらう")
        self.k_fix = QRadioButton("今の曲を整えてもらう（メロディや伴奏をよくする）")
        self.k_cont = QRadioButton("今の曲の続きを作ってもらう")
        for i, b in enumerate((self.k_new, self.k_fix, self.k_cont)):
            self.kind.addButton(b, i)
            lay.addWidget(b)
        self.k_new.setChecked(True)
        if current_doc is None:
            self.k_fix.setEnabled(False)
            self.k_cont.setEnabled(False)
        self.kind.idToggled.connect(self._fill_request)

        lay.addWidget(QLabel("<b>② お願いの内容</b>（自由に書き直せます）"))
        self.req = QPlainTextEdit()
        self.req.setFixedHeight(110)
        lay.addWidget(self.req)
        self.mood, self.seconds, self.tempo = mood, seconds, tempo
        self._fill_request()

        brow = QHBoxLayout()
        file_btn = QPushButton("📎 チャット用ファイルを作る（添付して送る）")
        file_btn.setMinimumHeight(38)
        file_btn.clicked.connect(self._make_chat_file)
        copy_btn = QPushButton("📋 頼み文をコピー（貼って送る）")
        copy_btn.setMinimumHeight(38)
        copy_btn.clicked.connect(self._copy)
        brow.addWidget(file_btn)
        brow.addWidget(copy_btn)
        lay.addLayout(brow)

        lay.addWidget(QLabel("<b>③ 返事を受け取る</b>　ファイルで返ってきたら、閉じてから「⬇ ダウンロードから開く」。"
                             "<br>文字で返ってきたら、ここに貼り付け（返事をまるごとでOK）"))
        self.answer = QPlainTextEdit()
        self.answer.setPlaceholderText("```json\n{ \"format\": \"kanade\", ... }\n```")
        lay.addWidget(self.answer, 1)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)

        btns = QDialogButtonBox()
        ok = btns.addButton("🎵 読み込む", QDialogButtonBox.AcceptRole)
        btns.addButton("閉じる", QDialogButtonBox.RejectRole)
        ok.clicked.connect(self._load)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _fill_request(self, *_):
        k = self.kind.checkedId()
        if k == 0:
            text = (f"YouTube動画のBGMを作ってください。\n雰囲気：{self.mood}\n"
                    f"長さ：約{self.seconds}秒（テンポ{self.tempo}くらい）\n"
                    "intro・A・B・ending のように部分を分けて、覚えやすいメロディにしてください。")
        elif k == 1:
            text = ("次の曲を、雰囲気はそのままで整えてください。"
                    "メロディを自然な流れにし、伴奏や楽器も合うように直してください。")
        else:
            text = ("次の曲の続きを作ってください。今ある部分はそのまま残し、"
                    "続きの部分（8小節くらい）を新しく加えて structure にも入れてください。")
        self.req.setPlainText(text)

    def _copy(self):
        request = self.req.toPlainText()
        if self.kind.checkedId() != 0 and self.current_doc is not None:
            request += "\n\n【今の曲】\n```json\n" + kanade.to_text(self.current_doc) + "\n```"
        QGuiApplication.clipboard().setText(kanade.claude_prompt(request))
        self.msg.setText("📋 コピーしました。Claudeのチャットに貼り付けて送ってください。")

    def _make_chat_file(self):
        use_current = self.kind.checkedId() != 0 and self.current_doc is not None
        doc = kanade.chat_doc(self.req.toPlainText(), self.current_doc if use_current else None)
        os.makedirs(CHAT_DIR, exist_ok=True)
        title = str(doc.get("title", "新しい曲"))
        title = "".join(c for c in title if c.isalnum() or c in " _-")[:30].strip() or "曲"
        kind = ["新しく", "整えて", "続き"][self.kind.checkedId()]
        path = os.path.join(CHAT_DIR, f"Claudeへ_{kind}_{title}.kanade.json")
        kanade.dump(doc, path)
        QGuiApplication.clipboard().setText(kanade.CHAT_MESSAGE)
        show_in_file_manager(path)
        self.msg.setText(
            f"📎 作りました：{os.path.basename(path)}\n"
            "このファイルをClaudeのチャットに添付して送ってください。"
            "「添付のファイルを読んで…」という一言もコピー済みなので、貼り付けて一緒に送れます。")

    def _load(self):
        try:
            self.result_doc = kanade.loads(self.answer.toPlainText())
        except kanade.KanadeError as e:
            self.msg.setText(f"❌ 読み込めませんでした：{e}\n"
                             "（このメッセージをClaudeに伝えると直してくれます）")
            return
        self.accept()


# ------------------------------------------------------------ 中身を見る・直す
class EditDialog(QDialog):
    def __init__(self, parent, doc):
        super().__init__(parent)
        self.setWindowTitle("指示ファイルの中身")
        self.resize(700, 560)
        self.result_doc = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("書き直して「反映」を押すと、その内容で鳴らせます。"))
        self.edit = QPlainTextEdit(kanade.to_text(doc))
        self.edit.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        lay.addWidget(self.edit, 1)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        btns = QDialogButtonBox()
        ok = btns.addButton("反映", QDialogButtonBox.AcceptRole)
        btns.addButton("閉じる", QDialogButtonBox.RejectRole)
        ok.clicked.connect(self._apply)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _apply(self):
        try:
            self.result_doc = kanade.loads(self.edit.toPlainText())
        except kanade.KanadeError as e:
            self.msg.setText(f"❌ {e}")
            return
        self.accept()


# ------------------------------------------------------------ メイン画面
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME}  v{VERSION}")
        self.resize(760, 820)
        self.workdir = tempfile.mkdtemp(prefix="kanademado_")
        self.current = None       # 作った音（一時ファイル）
        self.doc = None           # いま鳴らしている指示ファイル
        self.file_doc = None      # 読み込んだ指示ファイル（あれば「指示ファイルから作る」）
        self.seed = random.randint(1, 9999)
        self.worker = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        root = QVBoxLayout(body)

        title = QLabel(f"🎵 {APP_NAME}")
        title.setFont(QFont("", 18, QFont.Bold))
        root.addWidget(title)
        root.addWidget(QLabel("雰囲気と長さを選んで「曲を作る」を押すだけで、動画のBGMができます。"))

        # ① 曲のもと
        root.addWidget(self._head("① 曲のもとを選ぶ"))
        self.preset_box = QWidget()
        grid = QGridLayout(self.preset_box)
        grid.setContentsMargins(0, 0, 0, 0)
        self.group = QButtonGroup(self)
        for i, (k, p) in enumerate(composer.PRESETS.items()):
            card = PresetCard(k, p)
            self.group.addButton(card)
            grid.addWidget(card, i // 2, i % 2)
            if i == 0:
                card.setChecked(True)
        self.group.buttonToggled.connect(self._preset_changed)
        root.addWidget(self.preset_box)

        self.file_banner = QLabel("")
        self.file_banner.setWordWrap(True)
        self.file_banner.setStyleSheet(
            "padding:10px;border:2px solid #2e9d5b;border-radius:8px;background:#eafaf0;")
        self.file_banner.hide()
        root.addWidget(self.file_banner)

        frow = QHBoxLayout()
        b_hum = QPushButton("🎤 鼻歌から作る")
        b_hum.setStyleSheet("font-weight:bold;")
        b_hum.clicked.connect(self._from_hum)
        b_open = QPushButton("📂 指示ファイルを開く")
        b_open.clicked.connect(self._open_kanade)
        b_claude = QPushButton("🤖 Claudeに頼む")
        b_claude.clicked.connect(self._ask_claude)
        b_paste = QPushButton("📋 貼り付けて読み込む")
        b_paste.clicked.connect(self._paste_kanade)
        b_dl = QPushButton("⬇ ダウンロードから開く")
        b_dl.setToolTip("ダウンロードフォルダに届いた、いちばん新しい指示ファイルを開きます")
        b_dl.clicked.connect(self._open_download)
        self.b_back = QPushButton("↩ 雰囲気から作るに戻る")
        self.b_back.clicked.connect(self._back_to_preset)
        self.b_back.hide()
        for b in (b_hum, b_open, b_claude, b_dl, b_paste, self.b_back):
            frow.addWidget(b)
        frow.addStretch()
        root.addLayout(frow)

        # ② 長さ・テンポ
        root.addWidget(self._head("② 長さとテンポ"))
        row = QHBoxLayout()
        row.addWidget(QLabel("長さ"))
        self.sec = QSpinBox()
        self.sec.setRange(10, 900)
        self.sec.setValue(60)
        self.sec.setSuffix(" 秒")
        row.addWidget(self.sec)
        vbtn = QPushButton("🎬 動画から長さを取る")
        vbtn.clicked.connect(self._from_video)
        row.addWidget(vbtn)
        self.fit = QCheckBox("この長さに合わせる（くり返す・切る）")
        self.fit.setChecked(True)
        self.fit.hide()
        row.addWidget(self.fit)
        row.addStretch()
        root.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("テンポ"))
        self.tempo = QSlider(Qt.Horizontal)
        self.tempo.setRange(40, 200)
        self.tempo_lbl = QLabel()
        self.tempo.valueChanged.connect(lambda v: self.tempo_lbl.setText(f"{v} BPM"))
        row2.addWidget(self.tempo, 1)
        row2.addWidget(self.tempo_lbl)
        root.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("終わり方"))
        self.end_fade = QRadioButton("だんだん小さく（フェードアウト）")
        self.end_stop = QRadioButton("最後の和音で終わる")
        self.end_group = QButtonGroup(self)
        self.end_group.addButton(self.end_fade)
        self.end_group.addButton(self.end_stop)
        self.end_fade.setChecked(True)
        row3.addWidget(self.end_fade)
        row3.addWidget(self.end_stop)
        row3.addStretch()
        root.addLayout(row3)

        # ③ 作る・聴く
        root.addWidget(self._head("③ 作って聴く"))
        row4 = QHBoxLayout()
        self.make_btn = QPushButton("🎼 曲を作る")
        self.make_btn.clicked.connect(lambda: self._make(new=False))
        self.again_btn = QPushButton("🎲 別の曲にする")
        self.again_btn.clicked.connect(lambda: self._make(new=True))
        for b in (self.make_btn, self.again_btn):
            b.setMinimumHeight(44)
            row4.addWidget(b)
        root.addLayout(row4)
        self.player = SeekPlayer()
        root.addWidget(self.player)
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self._space)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        # ④ 保存
        root.addWidget(self._head("④ 保存する"))
        row5 = QHBoxLayout()
        self.fmt_mp3 = QRadioButton("MP3")
        self.fmt_wav = QRadioButton("WAV")
        self.fmt_group = QButtonGroup(self)
        self.fmt_group.addButton(self.fmt_mp3)
        self.fmt_group.addButton(self.fmt_wav)
        self.fmt_mp3.setChecked(True)
        row5.addWidget(self.fmt_mp3)
        row5.addWidget(self.fmt_wav)
        self.save_btn = QPushButton("💾 音を保存")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save)
        row5.addWidget(self.save_btn)
        row5.addStretch()
        root.addLayout(row5)

        row6 = QHBoxLayout()
        self.save_k_btn = QPushButton("📄 指示ファイルで保存")
        self.save_k_btn.setEnabled(False)
        self.save_k_btn.clicked.connect(self._save_kanade)
        self.view_btn = QPushButton("🔍 中身を見る・直す")
        self.view_btn.setEnabled(False)
        self.view_btn.clicked.connect(self._view_doc)
        folder_btn = QPushButton("📂 保存フォルダを開く")
        folder_btn.clicked.connect(self._open_folder)
        credit_btn = QPushButton("📋 クレジット文をコピー")
        credit_btn.clicked.connect(self._copy_credit)
        for b in (self.save_k_btn, self.view_btn, folder_btn, credit_btn):
            row6.addWidget(b)
        row6.addStretch()
        root.addLayout(row6)
        note = QLabel(f"保存先：{SAVE_DIR}\n（きりはり窓のBGMに、ここから曲を選んでください）")
        note.setStyleSheet("color:#666;")
        root.addWidget(note)
        root.addStretch()

        self._preset_changed()
        self._check_tools()

    # ---------- 画面の部品 ----------
    def _head(self, text):
        lbl = QLabel(text)
        lbl.setFont(QFont("", 12, QFont.Bold))
        return lbl

    def _preset_key(self):
        return self.group.checkedButton().key

    def _preset_changed(self, *_):
        if self.file_doc is None:
            self.tempo.setValue(composer.PRESETS[self._preset_key()]["tempo"])

    def _check_tools(self):
        miss = render.missing_tools()
        if not miss:
            return
        pkgs = " ".join(m[1] for m in miss)
        names = "\n".join("・" + m[0] for m in miss)
        cmd = f"sudo apt install {pkgs}"
        QGuiApplication.clipboard().setText(cmd)
        QMessageBox.warning(
            self, "部品が足りません",
            f"BGMを作るのに必要な部品が見つかりません。\n{names}\n\n"
            f"端末で次のコマンドを打ってください（コピー済みです）：\n{cmd}")
        self.make_btn.setEnabled(False)
        self.again_btn.setEnabled(False)

    # ---------- 指示ファイル ----------
    def _use_file_doc(self, doc, source):
        self._stop()
        self.file_doc = doc
        secs = kanade.song_seconds(doc)
        self.preset_box.hide()
        self.file_banner.setText(
            f"📄 指示ファイルから作ります：<b>{doc.get('title', '（題名なし）')}</b><br>"
            f"{source}／テンポ {doc.get('tempo', 100)}／そのままだと約 {secs:.0f} 秒")
        self.file_banner.show()
        self.b_back.show()
        self.fit.show()
        self.fit.setChecked(False)
        self.again_btn.setEnabled(False)
        self.tempo.setValue(int(doc.get("tempo", 100)))
        self.status.setText("「曲を作る」を押すと鳴らします。")

    def _back_to_preset(self):
        self.file_doc = None
        self.preset_box.show()
        self.file_banner.hide()
        self.b_back.hide()
        self.fit.hide()
        self.fit.setChecked(True)
        self.again_btn.setEnabled(True)
        self._preset_changed()

    def _open_kanade(self):
        path, _ = QFileDialog.getOpenFileName(self, "指示ファイルを開く", SAVE_DIR, KANADE_FILTER)
        if not path:
            return
        try:
            self._use_file_doc(kanade.load(path), os.path.basename(path))
        except (OSError, kanade.KanadeError) as e:
            QMessageBox.warning(self, "読み込めませんでした", str(e))

    def _open_download(self):
        path, doc = newest_download()
        if doc is None:
            QMessageBox.information(
                self, "見つかりません",
                "ダウンロードフォルダに、かなで窓の指示ファイル（.kanade）が見つかりませんでした。\n"
                "Claudeが返したファイルをダウンロードしてから押してください。")
            return
        when = datetime.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%m/%d %H:%M")
        self._use_file_doc(doc, f"ダウンロード：{os.path.basename(path)}（{when}）")
        self._make(new=False)

    def _paste_kanade(self):
        try:
            doc = kanade.loads(QGuiApplication.clipboard().text())
        except kanade.KanadeError as e:
            QMessageBox.warning(self, "読み込めませんでした",
                                f"{e}\n\nClaudeの返事をコピーしてから押してください。")
            return
        self._use_file_doc(doc, "貼り付け")
        self._make(new=False)

    def _from_hum(self):
        self._stop()
        dlg = HumDialog(self, HUM_DIR, self.workdir)
        if dlg.exec() and dlg.result_doc:
            self._use_file_doc(dlg.result_doc, "鼻歌")
            self.end_stop.setChecked(True)
            self._make(new=False)

    def _ask_claude(self):
        mood = (composer.PRESETS[self._preset_key()]["label"] if self.file_doc is None
                else "今の曲に近い雰囲気")
        dlg = ClaudeDialog(self, mood, self.sec.value(), self.tempo.value(), self.doc)
        if dlg.exec() and dlg.result_doc:
            self._use_file_doc(dlg.result_doc, "Claudeの返事")
            self._make(new=False)

    def _view_doc(self):
        if self.doc is None:
            return
        dlg = EditDialog(self, self.doc)
        if dlg.exec() and dlg.result_doc:
            self._use_file_doc(dlg.result_doc, "書き直した曲")
            self._make(new=False)

    def _save_kanade(self):
        if self.doc is None:
            return
        os.makedirs(SAVE_DIR, exist_ok=True)
        name = self._base_name() + ".kanade"
        path, _ = QFileDialog.getSaveFileName(self, "指示ファイルで保存",
                                              os.path.join(SAVE_DIR, name), KANADE_FILTER)
        if not path:
            return
        if not path.endswith(".kanade"):
            path += ".kanade"
        kanade.dump(self.doc, path)
        self.status.setText(f"📄 指示ファイルを保存しました：{path}")

    # ---------- 動作 ----------
    def _from_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "動画を選ぶ", os.path.expanduser("~"),
            "動画・音声 (*.mp4 *.mkv *.webm *.mov *.avi *.mp3 *.wav);;すべて (*)")
        if not path:
            return
        d = render.media_duration(path)
        if d:
            self.sec.setValue(max(10, min(900, round(d))))
            self.fit.setChecked(True)
            self.status.setText(f"動画の長さ {d:.1f} 秒に合わせました。")
        else:
            self.status.setText("動画の長さを調べられませんでした。")

    def _make(self, new):
        if self.worker and self.worker.isRunning():
            return
        self._stop()
        if self.file_doc is not None:
            doc = copy.deepcopy(self.file_doc)
        else:
            if new:
                self.seed = random.randint(1, 9999)
            doc = composer.make_doc(self._preset_key(), self.seed)
        doc["tempo"] = self.tempo.value()
        seconds = self.sec.value() if (self.file_doc is None or self.fit.isChecked()) else None
        ending = "fade" if self.end_fade.isChecked() else "end"
        if ending == "fade" and seconds is None:
            seconds = round(kanade.song_seconds(doc))
        self.doc = doc
        self.make_btn.setEnabled(False)
        self.again_btn.setEnabled(False)
        self.status.setText("🎼 作曲中…（数秒〜数十秒かかります）")
        self.worker = MakeWorker(doc, seconds, ending, self.seed, self.workdir)
        self.worker.done.connect(self._made)
        self.worker.failed.connect(self._fail)
        self.worker.start()

    def _space(self):
        if self.player.btn.isEnabled():
            self.player.toggle()

    def _made(self, path, dur, markers=None):
        self.current = path
        self.make_btn.setEnabled(True)
        self.again_btn.setEnabled(self.file_doc is None)
        for b in (self.save_btn, self.save_k_btn, self.view_btn):
            b.setEnabled(True)
        if self.file_doc is None:
            label = composer.PRESETS[self._preset_key()]["label"]
            what = f"「{label}」曲番号 {self.seed}"
        else:
            what = f"「{self.doc.get('title', '指示ファイルの曲')}」"
        self.status.setText(f"✅ できました：{what}（{dur:.1f} 秒）")
        self.player.load(path, dur, markers)
        self._toggle_play()

    def _fail(self, msg):
        self.make_btn.setEnabled(True)
        self.again_btn.setEnabled(self.file_doc is None)
        self.status.setText("❌ 作れませんでした")
        QMessageBox.critical(self, "エラー", msg)

    def _toggle_play(self):
        self.player.play()

    def _stop(self):
        self.player.stop()

    def _base_name(self):
        if self.file_doc is not None:
            t = str(self.doc.get("title", "曲"))
            t = "".join(c for c in t if c.isalnum() or c in " _-")[:30].strip() or "曲"
            return f"かなで窓_{t}"
        label = composer.PRESETS[self._preset_key()]["label"]
        return f"かなで窓_{label}_{self.seed}"

    def _save(self):
        if not self.current:
            return
        os.makedirs(SAVE_DIR, exist_ok=True)
        ext = ".mp3" if self.fmt_mp3.isChecked() else ".wav"
        name = self._base_name() + ext
        path, _ = QFileDialog.getSaveFileName(self, "音を保存", os.path.join(SAVE_DIR, name),
                                              f"音声 (*{ext})")
        if not path:
            return
        if not path.lower().endswith(ext):
            path += ext
        try:
            if ext == ".wav":
                shutil.copyfile(self.current, path)
            else:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", self.current,
                                "-codec:a", "libmp3lame", "-b:a", "192k", path], check=True)
            self.status.setText(f"💾 保存しました：{path}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "保存できませんでした", str(e))

    def _open_folder(self):
        os.makedirs(SAVE_DIR, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(SAVE_DIR))

    def _copy_credit(self):
        QGuiApplication.clipboard().setText("BGM：自作曲（かなで窓で作成）")
        self.status.setText("📋 クレジット文「BGM：自作曲（かなで窓で作成）」をコピーしました。")

    def closeEvent(self, e):
        self._stop()
        shutil.rmtree(self.workdir, ignore_errors=True)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("KanadeMado")
    app.setDesktopFileName("kanademado")
    w = MainWindow()
    # ファイルを渡して起動したら、その指示ファイルを開く
    if len(sys.argv) > 1 and sys.argv[1].endswith((".kanade", ".kanade.json", ".json")):
        try:
            w._use_file_doc(kanade.load(sys.argv[1]), os.path.basename(sys.argv[1]))
        except (OSError, kanade.KanadeError) as e:
            QMessageBox.warning(w, "読み込めませんでした", str(e))
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
