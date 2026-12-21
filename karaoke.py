"""
Вкладка «Караоке» (внутри раздела «Упражнения»):
  - список минусовок (встроенные демо + свои);
  - плеер QMediaPlayer, текст с закраской слов в такт музыке;
  - добавление своей минусовки (mp3/wav/...) с текстом: LRC с метками времени или обычный текст;
  - ручная разметка обычного текста под музыку (нажимать Пробел на начале каждой строки).
"""
import os
import time

from PySide6.QtCore import Qt, QTimer, QUrl, QRectF, QPointF
from PySide6.QtGui import (QPainter, QColor, QPen, QFont, QFontMetricsF, QPainterPath, QLinearGradient,
                           QBrush)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem, QSlider,
    QCheckBox, QDialog, QLineEdit, QPlainTextEdit, QFileDialog, QMessageBox, QFormLayout, QTabWidget,
    QStackedWidget)

import karaoke_store as store
from demo_songs import ensure_demo_songs
from pages import BasePage, CatalogPage, title_label
from video_player import VideoPlayerWidget
from widgets import TunerWidget

AUDIO_FILTER = ("Минусовки и видео (*.mp3 *.wav *.m4a *.aac *.ogg *.flac *.mp4 *.mkv *.avi *.mov "
                "*.webm *.wmv *.m4v);;Все файлы (*.*)")
SUNG = QColor("#ff6a3d")        # уже спетые слова
ACTIVE = QColor("#ffd23f")      # слово, которое поётся сейчас


def format_time(ms):
    s = max(0, int(ms // 1000))
    return "%d:%02d" % (s // 60, s % 60)


# =====================================================================
#  Экран с текстом
# =====================================================================
class KaraokeView(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(320)
        self.title = ""
        self.lines = []
        self.pos = 0.0

    def set_song(self, title, lines):
        self.title = title
        self.lines = lines
        self.pos = 0.0
        self.update()

    def set_lines(self, lines):
        self.lines = lines
        self.update()

    def set_position(self, sec):
        self.pos = sec
        self.update()

    # --- какие строки показывать ---
    def _top_index(self):
        """Индекс строки на верхней позиции: текущая, а если она допета - уже следующая."""
        n = len(self.lines)
        cur = -1
        for i, line in enumerate(self.lines):
            if line.start <= self.pos:
                cur = i
            else:
                break
        if cur < 0:
            return 0
        if self.pos > self.lines[cur].end + 0.6 and cur + 1 < n:
            return cur + 1
        return cur

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        # фон: тёмный градиент, как заставка в видео-караоке
        bg = QLinearGradient(0, 0, 0, h)
        bg.setColorAt(0, QColor("#1a1d3a"))
        bg.setColorAt(1, QColor("#3b1d4d"))
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 12, 12)
        p.fillPath(path, QBrush(bg))
        p.setClipPath(path)

        # название песни и нота
        p.setPen(QColor(255, 255, 255, 40))
        p.setFont(QFont("Segoe UI Symbol", int(h * 0.38)))
        p.drawText(QRectF(0, 0, w, h * 0.7), Qt.AlignCenter, "♪")
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("Segoe UI", 20, QFont.Bold))
        p.drawText(QRectF(20, 14, w - 40, 40), Qt.AlignCenter, self.title or "Выберите песню в списке слева")

        if not self.lines:                      # текст необязателен - просто показываем заставку
            return

        # тёмная полоса снизу, на ней текст
        band_h = max(130.0, h * 0.34)
        band_top = h - band_h - 14
        p.fillRect(QRectF(0, band_top, w, band_h), QColor(0, 0, 0, 175))

        top = self._top_index()
        shown = [top] + ([top + 1] if top + 1 < len(self.lines) else [])

        # размер шрифта подбираем так, чтобы самая длинная из двух строк влезла по ширине
        size = int(min(44, band_h / 3.0))
        while size > 16:
            font = self._font(size)
            fm = QFontMetricsF(font)
            if max(fm.horizontalAdvance(self.lines[i].text) for i in shown) <= w * 0.92:
                break
            size -= 2
        font = self._font(size)

        row_h = band_h / 2
        for slot, idx in enumerate(shown):
            baseline = band_top + row_h * slot + row_h * 0.68
            self._draw_line(p, self.lines[idx], baseline, font, dim=(slot == 1))

        self._draw_countdown(p, top, band_top)

    @staticmethod
    def _font(size):
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(size)
        return font

    def _draw_line(self, p, line, baseline, font, dim):
        fm = QFontMetricsF(font)
        left = (self.width() - fm.horizontalAdvance(line.text)) / 2
        text_path = QPainterPath()
        text_path.addText(left, baseline, font, line.text)

        # чёрная обводка и белая заливка
        p.setPen(QPen(QColor(0, 0, 0, 230), font.pixelSize() * 0.16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(text_path)
        p.fillPath(text_path, QColor("#cfd3de") if dim else QColor("#ffffff"))

        # какая часть строки уже спета
        done_x, active, chars = left, None, 0
        for word in line.words:
            x0 = left + fm.horizontalAdvance(line.text[:chars])
            x1 = left + fm.horizontalAdvance(line.text[:chars + len(word.text.rstrip())])
            chars += len(word.text)
            if self.pos >= word.t1:
                done_x = x1
            elif self.pos > word.t0:
                part = (self.pos - word.t0) / (word.t1 - word.t0)
                active = (x0, x0 + (x1 - x0) * part)
                break
            else:
                break

        top_y = baseline - fm.height()
        if done_x > left:
            p.save()
            p.setClipRect(QRectF(left - 4, top_y, done_x - left + 4, fm.height() * 1.6))
            p.fillPath(text_path, SUNG)
            p.restore()
        if active:
            p.save()
            p.setClipRect(QRectF(active[0], top_y, active[1] - active[0], fm.height() * 1.6))
            p.fillPath(text_path, ACTIVE)
            p.restore()

    def _draw_countdown(self, p, top_idx, band_top):
        """Три точки перед вступлением после паузы - показывают, когда начинать петь."""
        line = self.lines[top_idx]
        remaining = line.start - self.pos
        if not (0 < remaining <= 3.0):
            return
        prev_end = self.lines[top_idx - 1].end if top_idx > 0 else None
        if prev_end is not None and line.start - prev_end < 3.5:
            return
        count = int(remaining) + 1
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffd23f"))
        for i in range(count):
            p.drawEllipse(QPointF(self.width() / 2 - 24 + i * 24, band_top - 18), 7, 7)


# =====================================================================
#  Диалог добавления минусовки
# =====================================================================
class AddSongDialog(QDialog):
    """Добавление минусовки или караоке-видео. Нужны только название и файл, текст необязателен."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Добавить минусовку")
        self.resize(620, 250)
        self.is_video = False
        layout = QVBoxLayout(self)
        layout.addWidget(title_label("Добавить минусовку или видео"))

        form = QFormLayout()
        self.title_edit = QLineEdit()
        self.audio_edit = QLineEdit()
        self.audio_edit.setReadOnly(True)
        self.audio_edit.setPlaceholderText("Минусовка (mp3, wav...) или караоке-видео (mp4...)")
        btn_audio = QPushButton("Выбрать файл...")
        btn_audio.clicked.connect(self.pick_audio)
        audio_row = QHBoxLayout()
        audio_row.addWidget(self.audio_edit, 1)
        audio_row.addWidget(btn_audio)
        form.addRow("Название:", self.title_edit)
        form.addRow("Файл:", audio_row)
        layout.addLayout(form)

        # текст песни - по желанию
        self.text_check = QCheckBox("Добавить текст песни (необязательно)")
        self.text_check.toggled.connect(self.on_text_toggled)
        layout.addWidget(self.text_check)
        self.video_note = QLabel("В видео текст уже есть, добавлять его не нужно.")
        self.video_note.setObjectName("hint")
        self.video_note.setVisible(False)
        layout.addWidget(self.video_note)

        self.text_box = QWidget()
        box = QVBoxLayout(self.text_box)
        box.setContentsMargins(0, 0, 0, 0)
        hint = QLabel("Вставьте текст (одна строка песни = одна строка) или загрузите .lrc с метками "
                      "времени [мм:сс.хх]. Если меток нет, текст можно разметить под музыку.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.lyrics_edit = QPlainTextEdit()
        box.addWidget(self.lyrics_edit, 1)
        btn_file = QPushButton("Загрузить текст из файла (.lrc / .txt)")
        btn_file.clicked.connect(self.load_lyrics_file)
        box.addWidget(btn_file)
        self.text_box.setVisible(False)
        layout.addWidget(self.text_box, 1)
        layout.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)
        btn_ok = QPushButton("Добавить")
        btn_ok.setObjectName("accent")
        btn_ok.clicked.connect(self.check_and_accept)
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(btn_ok)
        row.addWidget(btn_cancel)
        layout.addLayout(row)

    def pick_audio(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выберите файл", "", AUDIO_FILTER)
        if not path:
            return
        self.audio_edit.setText(path)
        if not self.title_edit.text().strip():
            self.title_edit.setText(os.path.splitext(os.path.basename(path))[0])
        self.is_video = store.is_video(path)
        # в видео текст уже "вшит" в картинку
        self.text_check.setVisible(not self.is_video)
        self.video_note.setVisible(self.is_video)
        if self.is_video:
            self.text_check.setChecked(False)

    def on_text_toggled(self, checked):
        self.text_box.setVisible(checked)
        self.resize(self.width(), 560 if checked else 250)

    def load_lyrics_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Файл с текстом", "", "Текст (*.lrc *.txt);;Все файлы (*.*)")
        if not path:
            return
        try:
            text = store.read_text_file(path)
        except OSError as e:
            QMessageBox.warning(self, "Текст", "Не удалось прочитать файл:\n%s" % e)
            return
        self.lyrics_edit.setPlainText(text)

    def check_and_accept(self):
        if not os.path.isfile(self.audio_edit.text()):
            QMessageBox.information(self, "Файл", "Выберите файл с минусовкой или видео.")
            return
        self.accept()

    def values(self):
        """(название, путь к файлу, текст). Текст пустой, если его не добавляли."""
        text = self.lyrics_edit.toPlainText() if self.text_check.isChecked() and not self.is_video else ""
        return self.title_edit.text().strip(), self.audio_edit.text(), text


# =====================================================================
#  Диалог ручной разметки текста под музыку
# =====================================================================
class SyncDialog(QDialog):
    REACTION = 0.15      # секунд: поправка на время реакции человека

    def __init__(self, parent, audio_path, texts):
        super().__init__(parent)
        self.setWindowTitle("Разметка текста")
        self.resize(640, 380)
        self.texts = texts
        self.times = []

        self.player = QMediaPlayer(self)
        self.audio_out = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_out)
        self.player.setSource(QUrl.fromLocalFile(audio_path))

        layout = QVBoxLayout(self)
        layout.addWidget(title_label("Разметка текста"))
        info = QLabel("Нажмите «Старт», а затем «Пробел» в тот момент, когда певец начинает очередную строку.")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.current = QLabel()
        self.current.setObjectName("card")
        self.current.setWordWrap(True)
        self.current.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.current, 1)
        self.next_label = QLabel()
        self.next_label.setObjectName("hint")
        self.next_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.next_label)
        self.progress = QLabel()
        self.progress.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.progress)

        row = QHBoxLayout()
        self.btn_play = QPushButton("Старт")
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_mark = QPushButton("Отметить строку (Пробел)")
        self.btn_mark.setObjectName("accent")
        self.btn_mark.clicked.connect(self.mark)
        self.btn_undo = QPushButton("Отменить отметку")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_done = QPushButton("Готово")
        self.btn_done.clicked.connect(self.accept)
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        for b in (self.btn_play, self.btn_mark, self.btn_undo, self.btn_done, btn_cancel):
            b.setFocusPolicy(Qt.NoFocus)          # чтобы Пробел не нажимал кнопки
            row.addWidget(b)
        layout.addLayout(row)
        self.refresh()

    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.btn_play.setText("Старт")
        else:
            self.player.play()
            self.btn_play.setText("Пауза")

    def mark(self):
        if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            return
        if len(self.times) >= len(self.texts):
            return
        t = max(0.0, self.player.position() / 1000 - self.REACTION)
        if self.times:
            t = max(t, self.times[-1] + 0.1)
        self.times.append(t)
        self.refresh()

    def undo(self):
        if self.times:
            self.times.pop()
            self.refresh()

    def refresh(self):
        n, total = len(self.times), len(self.texts)
        if n < total:
            self.current.setText(self.texts[n])
            self.next_label.setText("Дальше: " + self.texts[n + 1] if n + 1 < total else "")
        else:
            self.current.setText("Все строки отмечены. Нажмите «Готово».")
            self.next_label.setText("")
        self.progress.setText("Отмечено строк: %d из %d" % (n, total))
        self.btn_done.setEnabled(n == total)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space:
            self.mark()
        elif event.key() == Qt.Key_Backspace:
            self.undo()
        else:
            super().keyPressEvent(event)

    def done(self, result):
        self.player.stop()
        super().done(result)


# =====================================================================
#  Вкладка «Караоке»
# =====================================================================
class KaraokeTab(BasePage):
    def __init__(self, main):
        super().__init__(main)
        ensure_demo_songs()
        self.song_id = None
        self.raw_lines = []
        self.untimed = False
        self.last_pos_ms = 0
        self.last_pos_time = 0.0
        self.error_shown = False

        # --- плеер ---
        self.player = QMediaPlayer(self)
        self.audio_out = QAudioOutput(self)
        self.audio_out.setVolume(0.8)
        self.player.setAudioOutput(self.audio_out)
        self.player.durationChanged.connect(self.on_duration)
        self.player.playbackStateChanged.connect(self.on_state)
        self.player.errorOccurred.connect(self.on_error)

        # --- интерфейс ---
        root = QHBoxLayout(self)

        left_box = QWidget()
        left_box.setFixedWidth(320)
        left = QVBoxLayout(left_box)
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(title_label("Минусовки"))
        self.song_list = QListWidget()
        self.song_list.currentItemChanged.connect(self.on_song_selected)
        left.addWidget(self.song_list, 1)
        btn_add = QPushButton("+ Добавить свою минусовку")
        btn_add.setObjectName("big")
        btn_add.clicked.connect(self.add_song)
        self.btn_sync = QPushButton("Разметить текст заново")
        self.btn_sync.clicked.connect(self.resync)
        self.btn_delete = QPushButton("Удалить песню")
        self.btn_delete.clicked.connect(self.delete_song)
        for b in (btn_add, self.btn_sync, self.btn_delete):
            left.addWidget(b)
        root.addWidget(left_box)

        right = QVBoxLayout()
        self.view = KaraokeView()
        # видео: свой плеер в стиле YouTube (кадры берём через QVideoSink)
        self.video_sink = QVideoSink(self)
        self.player.setVideoSink(self.video_sink)
        self.video_panel = VideoPlayerWidget(self.player, self.audio_out, self.video_sink)
        self.fs_video = VideoPlayerWidget(self.player, self.audio_out, self.video_sink, is_fullscreen=True)
        self.video_panel.fullscreen_requested.connect(self.toggle_fullscreen_window)
        self.fs_video.fullscreen_requested.connect(self.toggle_fullscreen_window)
        self.fs_video.closed.connect(self.on_fullscreen_closed)

        self.screen = QStackedWidget()                 # страница 0 - текст, страница 1 - видео
        self.screen.addWidget(self.view)
        self.screen.addWidget(self.video_panel)
        right.addWidget(self.screen, 1)

        self.controls_box = QWidget()                  # обычные кнопки (для звуковых минусовок)
        controls = QHBoxLayout(self.controls_box)
        controls.setContentsMargins(0, 0, 0, 0)
        self.btn_play = QPushButton("▶ Играть")
        self.btn_play.setObjectName("accent")
        self.btn_play.setFixedWidth(130)
        self.btn_play.clicked.connect(self.toggle_play)
        btn_stop = QPushButton("■ Стоп")
        btn_stop.clicked.connect(self.stop)
        self.time_label = QLabel("0:00")
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.total_label = QLabel("0:00")
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setFixedWidth(90)
        self.volume.valueChanged.connect(lambda v: self.audio_out.setVolume(v / 100))
        self.audio_out.volumeChanged.connect(self.on_volume_changed)
        controls.addWidget(self.btn_play)
        controls.addWidget(btn_stop)
        controls.addWidget(self.time_label)
        controls.addWidget(self.slider, 1)
        controls.addWidget(self.total_label)
        controls.addWidget(QLabel("Громкость"))
        controls.addWidget(self.volume)
        right.addWidget(self.controls_box)

        options = QHBoxLayout()
        self.tuner_check = QCheckBox("Показывать тюнер (микрофон)")
        self.tuner_check.toggled.connect(self.on_tuner_toggled)
        options.addWidget(self.tuner_check)
        hint = QLabel("С тюнером пойте в наушниках, иначе микрофон услышит минусовку из колонок.")
        hint.setObjectName("hint")
        options.addWidget(hint, 1)
        right.addLayout(options)
        self.tuner = TunerWidget()
        self.tuner.setVisible(False)
        right.addWidget(self.tuner)
        root.addLayout(right, 1)

        self.setAcceptDrops(True)                      # файлы можно просто перетащить в окно
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)
        self.refresh_list()

    # ---------- жизненный цикл вкладки ----------
    def on_enter(self):
        self.refresh_list(self.song_id)
        if self.song_id is None and self.song_list.count():
            self.song_list.setCurrentRow(0)            # сразу выбираем первую песню
        self.timer.start()
        if self.tuner_check.isChecked() and not self.main.audio.input_ok():
            self.main.audio.start_input()

    def on_leave(self):
        self.timer.stop()
        self.fs_video.hide()
        self.player.pause()
        self.main.audio.stop_input()

    # ---------- список песен ----------
    def refresh_list(self, select_id=None):
        self.song_list.blockSignals(True)
        self.song_list.clear()
        for s in store.list_songs():
            label = s["title"] + ("\n" + s["artist"] if s["artist"] else "")
            if not s["builtin"]:
                label += "  (моё видео)" if s["video"] else "  (моя)"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, s["id"])
            item.setData(Qt.UserRole + 1, s["builtin"])
            item.setData(Qt.UserRole + 2, s["video"])
            self.song_list.addItem(item)
            if s["id"] == select_id:
                self.song_list.setCurrentItem(item)
        self.song_list.blockSignals(False)
        self.update_buttons()

    def update_buttons(self):
        item = self.song_list.currentItem()
        user_song = item is not None and not item.data(Qt.UserRole + 1)
        is_video = item is not None and bool(item.data(Qt.UserRole + 2))
        self.btn_sync.setEnabled(user_song and not is_video)     # у видео текст уже внутри
        self.btn_delete.setEnabled(user_song)

    def on_song_selected(self, current, previous):
        self.update_buttons()
        if current is None:
            return
        self.load_song(current.data(Qt.UserRole))

    def load_song(self, song_id):
        self.player.stop()
        try:
            data = store.load_song(song_id)
        except (OSError, ValueError, KeyError):
            QMessageBox.warning(self, "Караоке", "Не удалось открыть песню.")
            return
        if not os.path.exists(data["audio_path"]):
            QMessageBox.warning(self, "Караоке", "Файл минусовки не найден.")
            return
        self.song_id = song_id
        self.raw_lines = data["lines"]
        self.untimed = bool(data.get("untimed"))
        self.error_shown = False
        self.slider.setRange(0, 0)
        self.view.set_song(data["title"], [] if self.untimed else store.build_lines(self.raw_lines))
        self.screen.setCurrentIndex(1 if data["video"] else 0)   # видео или экран с текстом
        self.controls_box.setVisible(not data["video"])          # у видео свои кнопки, как на YouTube
        self.video_panel.clear()
        self.player.setSource(QUrl.fromLocalFile(data["audio_path"]))
        if data["video"]:
            self.player.pause()                                  # чтобы сразу показать первый кадр

    # ---------- плеер ----------
    def is_playing(self):
        return self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def is_fullscreen(self):
        return self.fs_video.isVisible()

    def toggle_play(self):
        if self.song_id is None:
            QMessageBox.information(self, "Караоке", "Сначала выберите песню в списке.")
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def toggle_fullscreen_window(self):
        """Полный экран: отдельное окно со своим плеером, кадры рисует только оно."""
        if self.fs_video.isVisible():
            self.fs_video.hide()
        else:
            self.video_panel.rendering = False
            self.fs_video.showFullScreen()
            self.fs_video.setFocus()
            self.fs_video.activateWindow()
        self.main.update_music()                     # полный экран: музыки нет, даже если видео на паузе

    def on_fullscreen_closed(self):
        self.main.update_music()
        self.video_panel.rendering = True
        self.video_panel.update()
        self.video_panel.setFocus()

    def on_volume_changed(self, volume):
        self.volume.blockSignals(True)
        self.volume.setValue(int(round(volume * 100)))
        self.volume.blockSignals(False)

    def stop(self):
        self.player.stop()
        self.view.set_position(0.0)

    def on_state(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.btn_play.setText("⏸ Пауза" if playing else "▶ Играть")
        self.main.update_music()                     # включили видео/минусовку - фоновая музыка сразу глохнет

    def on_duration(self, ms):
        self.slider.setRange(0, ms)
        self.total_label.setText(format_time(ms))
        if self.untimed and ms > 0:            # текст без разметки: раскладываем строки равномерно
            self.view.set_lines(store.build_lines(store.spread_evenly(self.raw_lines, ms / 1000)))

    def on_error(self, error, message):
        if self.error_shown:
            return
        self.error_shown = True
        QMessageBox.warning(self, "Караоке",
                            "Не удалось воспроизвести минусовку.\n%s\n\nПопробуйте файл в формате mp3 или wav."
                            % message)

    def tick(self):
        ms = self.player.position()
        now = time.perf_counter()
        if ms != self.last_pos_ms:
            self.last_pos_ms, self.last_pos_time = ms, now
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        # позиция плеера обновляется «скачками», поэтому между ними добавляем прошедшее время
        est = ms + min((now - self.last_pos_time) * 1000, 120) if playing else ms
        self.view.set_position(est / 1000)
        if not self.slider.isSliderDown():
            self.slider.setValue(ms)
        self.time_label.setText(format_time(ms))

        if self.tuner_check.isChecked():
            freq = self.main.audio.read_pitch() if self.main.audio.input_ok() else None
            self.tuner.set_freq(freq)

    def on_tuner_toggled(self, checked):
        self.tuner.setVisible(checked)
        if checked:
            if not self.main.audio.start_input():
                self.tuner_check.setChecked(False)
                QMessageBox.warning(self, "Микрофон", "Не удалось открыть микрофон. Проверьте настройки.")
        else:
            self.main.audio.stop_input()

    # ---------- свои песни ----------
    def add_song(self):
        dialog = AddSongDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        title, audio_src, text = dialog.values()
        parsed = store.parse_lyrics(text)
        title = title or parsed["title"] or os.path.splitext(os.path.basename(audio_src))[0]
        lines, timed = parsed["lines"], parsed["timed"]

        if lines and not timed:
            answer = QMessageBox.question(
                self, "Разметка текста",
                "В тексте нет меток времени.\n\nРазметить строки под музыку сейчас?\n"
                "(Если нажать «Нет», строки равномерно распределятся по песне.)")
            if answer == QMessageBox.Yes:
                sync = SyncDialog(self, audio_src, [l["text"] for l in lines])
                if sync.exec() == QDialog.Accepted:
                    lines = [dict(l, time=round(t, 3)) for l, t in zip(lines, sync.times)]
                    timed = True
        try:
            song_id = store.add_song(title, "", audio_src, lines, timed)
        except OSError as e:
            QMessageBox.warning(self, "Караоке", "Не удалось сохранить песню:\n%s" % e)
            return
        self.refresh_list(song_id)
        self.load_song(song_id)

    # ---------- перетаскивание файлов ----------
    @staticmethod
    def _media_files(event):
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        return [f for f in files if f.lower().endswith(store.AUDIO_EXTS + store.VIDEO_EXTS)]

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and self._media_files(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        files = self._media_files(event)
        if not files:
            return
        last_id = None
        for path in files:
            try:
                last_id = store.add_song(os.path.splitext(os.path.basename(path))[0], "", path, [], False)
            except OSError as e:
                QMessageBox.warning(self, "Караоке", "Не удалось добавить файл:\n%s\n%s" % (path, e))
        if last_id:
            self.refresh_list(last_id)
            self.load_song(last_id)
        event.acceptProposedAction()

    def resync(self):
        if self.song_id is None:
            return
        data = store.load_song(self.song_id)
        texts = [l["text"] for l in data["lines"]]
        if not texts:
            QMessageBox.information(self, "Разметка", "У этой песни нет текста.")
            return
        self.player.stop()
        sync = SyncDialog(self, data["audio_path"], texts)
        if sync.exec() == QDialog.Accepted:
            store.set_timing(self.song_id, sync.times)
            self.load_song(self.song_id)

    def delete_song(self):
        if self.song_id is None:
            return
        answer = QMessageBox.question(self, "Удаление", "Удалить выбранную песню?")
        if answer != QMessageBox.Yes:
            return
        self.player.stop()
        self.player.setSource(QUrl())
        try:
            deleted = store.delete_song(self.song_id)
        except OSError as e:
            QMessageBox.warning(self, "Удаление", "Не удалось удалить файлы песни:\n%s" % e)
            return
        if deleted:
            self.song_id = None
            self.view.set_song("", [])
            self.refresh_list()


# =====================================================================
#  Раздел «Упражнения»: две вкладки
# =====================================================================
class ExercisesPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.karaoke = KaraokeTab(main)
        self.tabs.addTab(CatalogPage(main), "Распевки")
        self.tabs.addTab(self.karaoke, "Караоке")
        layout.addWidget(self.tabs)
        self.current = 0
        self.tabs.currentChanged.connect(self.on_tab_changed)

    def karaoke_playing(self):
        return self.karaoke.is_playing()

    def karaoke_fullscreen(self):
        return self.karaoke.is_fullscreen()

    def on_enter(self):
        self.current = self.tabs.currentIndex()
        self.tabs.widget(self.current).on_enter()

    def on_leave(self):
        self.tabs.widget(self.current).on_leave()

    def on_tab_changed(self, index):
        self.tabs.widget(self.current).on_leave()
        self.current = index
        self.tabs.widget(index).on_enter()
