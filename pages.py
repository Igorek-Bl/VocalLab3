"""
Экраны приложения (раздел 2.3 курсовой работы):
Главная, Каталог упражнений, Тренировка, Определение диапазона, Статистика, Настройки аудио.
"""
import json
import math
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QHeaderView, QSpinBox, QCheckBox, QSlider, QProgressBar,
    QMessageBox, QFileDialog, QDialog, QFormLayout, QFrame, QInputDialog, QGridLayout)

from audio_service import AudioService
from evaluation import SessionEvaluator, smooth_color_by_cents, color_by_cents
from widgets import (PitchCanvas, TunerWidget, LineChart, MenuTile, circular_avatar, save_avatar,
                     avatar_path)
from yin import note_label, midi_to_freq, name_to_midi, cents_from_midi, voice_type_by_range

DIFFICULTY_NAMES = {1: "Лёгкий", 2: "Средний", 3: "Сложный"}


def smooth_level(old, new):
    """Индикатор уровня: быстро растёт и медленно опускается (как у настоящих индикаторов)."""
    return old + (new - old) * (0.6 if new > old else 0.12)


def level_percent(db):
    return max(0.0, min(100.0, (db + 80) / 80 * 100))


def make_table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    return table


def add_row(table, values, user_data=None):
    row = table.rowCount()
    table.insertRow(row)
    for col, value in enumerate(values):
        item = QTableWidgetItem(str(value))
        if col == 0 and user_data is not None:
            item.setData(Qt.UserRole, user_data)
        table.setItem(row, col, item)


def title_label(text):
    label = QLabel(text)
    label.setObjectName("title")
    return label


class BasePage(QWidget):
    """Общий предок всех экранов."""
    def __init__(self, main):
        super().__init__()
        self.main = main

    def on_enter(self):
        pass

    def on_leave(self):
        pass


# =====================================================================
#  Главный экран (меню): отсюда можно попасть во все разделы
# =====================================================================
class HomePage(BasePage):
    TILES = [
        ("profile", "👤", "Профиль", "Фото, данные и прогресс"),
        ("catalog", "🎼", "Упражнения", "Распевки и караоке"),
        ("training", "🎤", "Тренировка", "Начать или продолжить занятие"),
        ("range", "🎹", "Мой диапазон", "Определить свой голос"),
        ("stats", "📈", "Статистика", "История занятий"),
        ("settings", "⚙️", "Настройки", "Микрофон и звук"),
    ]

    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.setContentsMargins(46, 28, 46, 24)
        root.setSpacing(22)

        # --- шапка: название и профиль ---
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        logo = QLabel("VocalLab")
        logo.setObjectName("logo")
        tagline = QLabel("Тренажёр вокала")
        tagline.setObjectName("tagline")
        titles.addWidget(logo)
        titles.addWidget(tagline)
        header.addLayout(titles)
        header.addStretch(1)

        chip = panel()
        chip_layout = QHBoxLayout(chip)
        chip_layout.setSpacing(14)
        self.avatar = QLabel()
        self.avatar.setFixedSize(64, 64)
        info = QVBoxLayout()
        info.setSpacing(4)
        self.user_combo = QComboBox()
        self.user_combo.setMinimumWidth(210)
        self.user_combo.activated.connect(self.on_user_selected)
        self.voice_label = QLabel()
        self.voice_label.setObjectName("muted")
        info.addWidget(self.user_combo)
        info.addWidget(self.voice_label)
        btn_new = QPushButton("+ Новый")
        btn_new.setObjectName("outline")
        btn_new.clicked.connect(self.main.create_user_dialog)
        chip_layout.addWidget(self.avatar)
        chip_layout.addLayout(info)
        chip_layout.addWidget(btn_new)
        header.addWidget(chip)
        root.addLayout(header)

        # --- плитки разделов ---
        grid = QGridLayout()
        grid.setSpacing(18)
        for i, (name, icon, title, subtitle) in enumerate(self.TILES):
            tile = MenuTile(icon, title, subtitle)
            tile.clicked.connect(lambda n=name: self.open_section(n))
            grid.addWidget(tile, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        for r in range(2):
            grid.setRowStretch(r, 1)
        root.addLayout(grid, 1)

        # --- фоновая музыка ---
        music = QHBoxLayout()
        music.addStretch(1)
        music.addWidget(QLabel("Фоновая музыка"))
        self.btn_music = QPushButton()
        self.btn_music.setFixedWidth(90)
        self.btn_music.clicked.connect(self.toggle_music)
        self.music_slider = QSlider(Qt.Horizontal)
        self.music_slider.setRange(0, 100)
        self.music_slider.setFixedWidth(150)
        self.music_slider.valueChanged.connect(lambda v: self.main.music.set_volume(v / 100))
        music.addWidget(self.btn_music)
        music.addWidget(self.music_slider)
        root.addLayout(music)

    def on_enter(self):
        self.user_combo.blockSignals(True)
        self.user_combo.clear()
        for u in self.main.db.get_users():
            self.user_combo.addItem(u["username"], u["user_id"])
        idx = self.user_combo.findData(self.main.user_id)
        if idx >= 0:
            self.user_combo.setCurrentIndex(idx)
        self.user_combo.blockSignals(False)

        user = self.main.get_user()
        if user is None:
            self.avatar.setPixmap(circular_avatar(None, 64, "?"))
            self.voice_label.setText("Создайте профиль, нажав «+ Новый»")
        else:
            self.avatar.setPixmap(circular_avatar(avatar_path(user["user_id"]), 64, user["username"]))
            self.voice_label.setText("%s: %s – %s" % (user["voice_type"], note_label(user["min_note_midi"]),
                                                      note_label(user["max_note_midi"])))
        self.music_slider.blockSignals(True)
        self.music_slider.setValue(int(round(self.main.music.volume * 100)))
        self.music_slider.blockSignals(False)
        self.update_music_button()

    def update_music_button(self):
        self.btn_music.setText("🔊 Вкл" if self.main.music.enabled else "🔇 Выкл")

    def toggle_music(self):
        self.main.music.set_enabled(not self.main.music.enabled)
        self.update_music_button()

    def on_user_selected(self, index):
        self.main.set_user(self.user_combo.itemData(index))

    def open_section(self, name):
        if name == "training":
            self.main.open_training()
        else:
            self.main.show_page(name)


# =====================================================================
#  Каталог упражнений
# =====================================================================
class CatalogPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        layout = QVBoxLayout(self)
        layout.addWidget(title_label("Каталог упражнений"))

        filters = QHBoxLayout()
        self.cat_combo = QComboBox()
        self.diff_combo = QComboBox()
        self.diff_combo.addItem("Любая сложность", None)
        for level, name in DIFFICULTY_NAMES.items():
            self.diff_combo.addItem(name, level)
        self.voice_combo = QComboBox()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию...")
        for w in (self.cat_combo, self.diff_combo, self.voice_combo):
            filters.addWidget(w)
            w.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.search, 1)
        self.search.textChanged.connect(self.refresh)
        layout.addLayout(filters)

        self.table = make_table(["Название", "Категория", "Сложность", "Тип голоса",
                                 "Темп", "Тональность", "Лучший результат"])
        self.table.doubleClicked.connect(self.start_selected)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        btn_start = QPushButton("Начать тренировку")
        btn_start.setObjectName("big")
        btn_start.clicked.connect(self.start_selected)
        btn_import = QPushButton("Импорт JSON")
        btn_import.clicked.connect(self.import_json)
        btn_export = QPushButton("Экспорт JSON")
        btn_export.clicked.connect(self.export_json)
        buttons.addWidget(btn_start, 1)
        buttons.addWidget(btn_import)
        buttons.addWidget(btn_export)
        layout.addLayout(buttons)

    def fill_filters(self):
        """Заполняем списки категорий и типов голоса (сигналы на время отключаем)."""
        for combo in (self.cat_combo, self.voice_combo):
            combo.blockSignals(True)
            combo.clear()
        self.cat_combo.addItem("Все категории", None)
        for c in self.main.db.get_categories():
            self.cat_combo.addItem(c["name"], c["category_id"])
        self.voice_combo.addItem("Любой тип голоса", None)
        for v in self.main.db.get_voice_types():
            self.voice_combo.addItem(v, v)
        for combo in (self.cat_combo, self.voice_combo):
            combo.blockSignals(False)

    def on_enter(self):
        self.fill_filters()
        self.refresh()

    def refresh(self):
        db = self.main.db
        rows = db.get_exercises(self.cat_combo.currentData(), self.diff_combo.currentData(),
                                self.voice_combo.currentData(), self.search.text())
        best = db.get_best_results(self.main.user_id) if self.main.user_id else {}
        self.table.setRowCount(0)
        for r in rows:
            result = "%.0f%%" % best[r["exercise_id"]] if r["exercise_id"] in best else "-"
            add_row(self.table, [r["title"], r["category_name"], DIFFICULTY_NAMES[r["difficulty_level"]],
                                 r["target_voice_type"], r["default_bpm"], note_label(name_to_midi(r["base_key"])), result],
                    user_data=r["exercise_id"])

    def start_selected(self):
        row = self.table.currentRow()
        item = self.table.item(row, 0) if 0 <= row < self.table.rowCount() else None
        if item is None:
            QMessageBox.information(self, "Каталог", "Выберите упражнение в списке.")
            return
        if not self.main.require_user():
            return
        self.main.start_exercise(item.data(Qt.UserRole))

    def import_json(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорт упражнений", "", "JSON (*.json)")
        if not path:
            return
        try:
            added, errors = self.main.db.import_exercises(path)
        except (OSError, ValueError, json.JSONDecodeError) as e:
            QMessageBox.warning(self, "Импорт", "Не удалось прочитать файл:\n%s" % e)
            return
        text = "Добавлено упражнений: %d" % added
        if errors:
            text += "\n\nПропущены записи с ошибками:\n" + "\n".join(errors[:10])
        QMessageBox.information(self, "Импорт", text)
        self.on_enter()

    def export_json(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт упражнений", "exercises.json", "JSON (*.json)")
        if not path:
            return
        try:
            count = self.main.db.export_exercises(path)
            QMessageBox.information(self, "Экспорт", "Сохранено упражнений: %d" % count)
        except OSError as e:
            QMessageBox.warning(self, "Экспорт", "Не удалось сохранить файл:\n%s" % e)


# =====================================================================
#  Итоговое окно после упражнения
# =====================================================================
class ResultDialog(QDialog):
    def __init__(self, parent, title, results):
        super().__init__(parent)
        self.setWindowTitle("Итоги упражнения")
        self.resize(560, 460)
        layout = QVBoxLayout(self)
        layout.addWidget(title_label(title))

        acc = results["accuracy"]
        color = "#3ddc84" if acc >= 80 else "#ffd24a" if acc >= 50 else "#ff5252"
        big = QLabel("Точность: %.1f%%" % acc)
        big.setStyleSheet("font-size: 28px; font-weight: bold; color: %s;" % color)
        layout.addWidget(big)
        layout.addWidget(QLabel("Среднее отклонение: %.1f цента" % results["avg_cents"]))

        table = make_table(["Нота", "Точность, %", "Отклонение, центы", "Подсказка"])
        for n in results["per_note"]:
            if n["avg_cents"] < -15:
                hint = "занижаете"
            elif n["avg_cents"] > 15:
                hint = "завышаете"
            else:
                hint = "точно"
            add_row(table, [n["note_name"], "%.0f" % n["accuracy"], "%+.0f" % n["avg_cents"], hint])
        layout.addWidget(table, 1)

        btn = QPushButton("Закрыть")
        btn.clicked.connect(self.accept)
        layout.addWidget(btn)


# =====================================================================
#  Тренировка
# =====================================================================
class TrainingPage(BasePage):
    COUNT_IN = 4        # долей вступительного отсчёта

    def __init__(self, main):
        super().__init__(main)
        self.exercise = None
        self.raw_notes = []         # [[смещение, доли], ...]
        self.timeline = []          # ноты с учётом сдвига тональности
        self.total_beats = 0
        self.state = "idle"         # idle / running / paused
        self.pos_beats = -self.COUNT_IN
        self.elapsed = 0.0
        self.last_time = 0.0
        self.evaluator = SessionEvaluator()
        self.level_shown = 0.0

        outer = QHBoxLayout(self)
        self.mascot_space = QWidget()              # свободное место слева, где «живёт» мишка перед стартом
        self.mascot_space.setFixedWidth(210)
        outer.addWidget(self.mascot_space)
        layout = QVBoxLayout()
        outer.addLayout(layout, 1)
        self.title = title_label("Тренировка: выберите упражнение в каталоге")
        layout.addWidget(self.title)

        # --- панель управления ---
        controls = QHBoxLayout()
        self.btn_start = QPushButton("Старт")
        self.btn_start.setObjectName("big")
        self.btn_start.clicked.connect(self.on_start_clicked)
        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.clicked.connect(self.stop)
        controls.addWidget(self.btn_start)
        controls.addWidget(self.btn_stop)

        controls.addWidget(QLabel("Темп (BPM):"))
        self.bpm_spin = QSpinBox()
        self.bpm_spin.setRange(40, 180)
        self.bpm_spin.setValue(90)
        controls.addWidget(self.bpm_spin)

        controls.addWidget(QLabel("Тональность:"))
        btn_minus = QPushButton("-1")
        btn_minus.setFixedWidth(44)
        btn_minus.clicked.connect(lambda: self.shift_spin.setValue(self.shift_spin.value() - 1))
        self.shift_spin = QSpinBox()
        self.shift_spin.setRange(-12, 12)
        self.shift_spin.setSuffix(" полут.")
        self.shift_spin.valueChanged.connect(self.rebuild_timeline)
        btn_plus = QPushButton("+1")
        btn_plus.setFixedWidth(44)
        btn_plus.clicked.connect(lambda: self.shift_spin.setValue(self.shift_spin.value() + 1))
        btn_fit = QPushButton("Под мой диапазон")
        btn_fit.clicked.connect(self.fit_to_range)
        for w in (btn_minus, self.shift_spin, btn_plus, btn_fit):
            controls.addWidget(w)
        layout.addLayout(controls)

        options = QHBoxLayout()
        self.metro_check = QCheckBox("Метроном")
        self.metro_check.setChecked(True)
        self.tone_check = QCheckBox("Опорные ноты")
        self.tone_check.setChecked(True)
        options.addWidget(self.metro_check)
        options.addWidget(self.tone_check)
        hint = QLabel("Для опорных нот и метронома лучше надеть наушники, иначе микрофон «услышит» колонки.")
        hint.setObjectName("hint")
        options.addWidget(hint, 1)
        layout.addLayout(options)

        # --- живая оценка: попадание в ноту и общий процент ---
        live = QHBoxLayout()
        self.live_note = QLabel("")
        self.live_note.setStyleSheet("font-size: 20px; font-weight: bold;")
        live.addWidget(self.live_note, 1)
        live.addWidget(QLabel("Точность:"))
        self.live_bar = QProgressBar()
        self.live_bar.setRange(0, 100)
        self.live_bar.setTextVisible(False)
        self.live_bar.setFixedWidth(200)
        live.addWidget(self.live_bar)
        self.live_total = QLabel("-")
        self.live_total.setMinimumWidth(70)
        self.live_total.setStyleSheet("font-size: 24px; font-weight: bold;")
        live.addWidget(self.live_total)
        layout.addLayout(live)

        # --- полотно и тюнер ---
        self.canvas = PitchCanvas()
        layout.addWidget(self.canvas, 1)
        self.tuner = TunerWidget()
        layout.addWidget(self.tuner)

        status_row = QHBoxLayout()
        self.status = QLabel("")
        status_row.addWidget(self.status, 1)
        status_row.addWidget(QLabel("Уровень:"))
        self.level = QProgressBar()
        self.level.setRange(0, 100)
        self.level.setTextVisible(False)
        self.level.setFixedWidth(160)
        status_row.addWidget(self.level)
        layout.addLayout(status_row)

        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self.tick)

    # ----- выбор упражнения -----
    def set_exercise(self, exercise):
        self.stop(silent=True)
        self.exercise = exercise
        self.raw_notes = json.loads(exercise["notes_sequence_json"])
        self.title.setText("Тренировка: " + exercise["title"])
        self.bpm_spin.setValue(exercise["default_bpm"])
        self.shift_spin.blockSignals(True)
        self.shift_spin.setValue(0)
        self.shift_spin.blockSignals(False)
        self.rebuild_timeline()

    def rebuild_timeline(self):
        """Строим список нот с учётом сдвига тональности."""
        if self.exercise is None:
            return
        base = name_to_midi(self.exercise["base_key"]) + self.shift_spin.value()
        self.timeline, start = [], 0.0
        for offset, beats in self.raw_notes:
            midi = None if offset is None else base + offset
            self.timeline.append({"start": start, "beats": beats, "midi": midi})
            start += beats
        self.total_beats = start
        self.canvas.set_exercise(self.timeline)

    def fit_to_range(self):
        """Подбираем сдвиг так, чтобы середина упражнения попала в середину диапазона ученика."""
        user = self.main.get_user()
        if self.exercise is None or user is None:
            return
        base = name_to_midi(self.exercise["base_key"])
        sung = [base + o for o, _ in self.raw_notes if o is not None]
        center = (min(sung) + max(sung)) / 2
        wanted = (user["min_note_midi"] + user["max_note_midi"]) / 2
        self.shift_spin.setValue(max(-12, min(12, round(wanted - center))))

    # ----- вход / выход со страницы -----
    def on_enter(self):
        self.timer.start()
        self.last_time = time.perf_counter()
        if not self.main.audio.input_ok():
            self.main.audio.start_input()

    def on_leave(self):
        if self.state == "running":
            self.pause()
        self.timer.stop()
        self.main.audio.stop_input()
        self.main.audio.stop_output()

    # ----- управление -----
    def ensure_audio(self):
        audio = self.main.audio
        if not audio.input_ok() and not audio.start_input():
            QMessageBox.warning(self, "Микрофон",
                                "Не удалось открыть микрофон.\nПроверьте подключение или выберите "
                                "другое устройство в разделе «Настройки».")
            return False
        if not audio.output_ok() and not audio.start_output():
            self.status.setText("Не удалось открыть устройство вывода - опорных нот и метронома не будет")
        return True

    def on_start_clicked(self):
        if self.state == "running":
            self.pause()
            return
        if self.exercise is None:
            QMessageBox.information(self, "Тренировка", "Сначала выберите упражнение в каталоге.")
            return
        if not self.main.require_user() or not self.ensure_audio():
            return
        if self.state == "idle":
            self.main.mascot.say_and_leave("Поехали!")      # мишка прощается и уезжает вниз
            QTimer.singleShot(1400, self.hide_mascot_space)
            self.pos_beats = -self.COUNT_IN
            self.elapsed = 0.0
            self.evaluator = SessionEvaluator()
            self.reset_live()
            self.canvas.set_exercise(self.timeline)
            self.main.audio.click()
        self.state = "running"
        self.main.update_music()                   # «Старт» - фоновая музыка сразу глохнет
        self.last_time = time.perf_counter()
        self.btn_start.setText("Пауза")
        self.set_settings_enabled(False)
        self.status.setText("")

    def reset_live(self):
        self.live_note.setText("")
        self.live_bar.setValue(0)
        self.live_total.setText("-")
        self.live_total.setStyleSheet("font-size: 24px; font-weight: bold;")

    def update_live(self, idx):
        """Обновляем «живую» оценку: попали ли в текущую ноту и общий процент."""
        text, color = self.evaluator.live_status(idx)
        note_acc = self.evaluator.note_accuracy(idx)
        if note_acc is not None:
            text += "   (нота: %.0f%%)" % note_acc
        self.live_note.setText(text)
        self.live_note.setStyleSheet("font-size: 20px; font-weight: bold; color: %s;" % color)
        total = self.evaluator.live_accuracy()
        if total is not None:
            tc = "#3ddc84" if total >= 80 else "#ffd24a" if total >= 50 else "#ff5252"
            self.live_bar.setValue(int(round(total)))
            self.live_total.setText("%.0f%%" % total)
            self.live_total.setStyleSheet("font-size: 24px; font-weight: bold; color: %s;" % tc)

    def hide_mascot_space(self):
        if self.state != "idle":                   # упражнение идёт - освобождаем место под нотную сетку
            self.mascot_space.setVisible(False)

    def show_mascot(self):
        """Мишка возвращается: резервируем место слева и зовём его."""
        self.mascot_space.setVisible(True)
        self.main.mascot.appear("Готов начинать?")

    def pause(self):
        self.canvas.dot = None
        self.state = "paused"
        self.main.audio.tone_freq = 0.0
        self.btn_start.setText("Продолжить")

    def stop(self, silent=False):
        was_active = self.state != "idle"
        self.state = "idle"
        self.mascot_space.setVisible(True)
        self.main.audio.tone_freq = 0.0
        self.btn_start.setText("Старт")
        self.set_settings_enabled(True)
        if self.timeline:
            self.canvas.set_exercise(self.timeline)
        self.main.update_music()
        if was_active and not silent:
            self.status.setText("Тренировка остановлена, результат не сохранён")
            self.show_mascot()

    def set_settings_enabled(self, enabled):
        self.bpm_spin.setEnabled(enabled)
        self.shift_spin.setEnabled(enabled)

    # ----- главный цикл (каждые 20 мс) -----
    def tick(self):
        now = time.perf_counter()
        dt = now - self.last_time
        self.last_time = now
        audio = self.main.audio

        self.level_shown = smooth_level(self.level_shown, level_percent(audio.get_level_db()))
        self.level.setValue(int(self.level_shown))

        mic_ok = audio.input_ok()
        freq = audio.read_pitch() if mic_ok else None
        self.tuner.set_freq(freq)

        if not mic_ok and self.state == "running":
            self.pause()                       # микрофон отключили - не падаем, а ставим на паузу
            QMessageBox.warning(self, "Микрофон",
                                "Микрофон отключён. Тренировка поставлена на паузу.\n"
                                "Подключите его и нажмите «Продолжить».")
            return
        if self.state != "running":
            return

        bpm = self.bpm_spin.value()
        prev = self.pos_beats
        self.pos_beats += dt * bpm / 60
        self.elapsed += dt

        # метроном (во время отсчёта щелкает всегда)
        if math.floor(self.pos_beats) > math.floor(prev):
            if self.pos_beats < 0 or self.metro_check.isChecked():
                audio.click()

        if self.pos_beats >= self.total_beats:
            self.finish()
            return

        idx = self.find_note(self.pos_beats)
        note = self.timeline[idx] if idx >= 0 else None
        if note is None or note["midi"] is None:
            audio.tone_freq = 0.0
            self.canvas.dot = None
            self.canvas.set_state(self.pos_beats, idx)
            if note is not None:
                self.live_note.setText("Пауза - отдохните")
                self.live_note.setStyleSheet("font-size: 20px; font-weight: bold; color: #ffffff;")
            return

        audio.tone_freq = midi_to_freq(note["midi"]) if self.tone_check.isChecked() else 0.0
        seconds_in_note = (self.pos_beats - note["start"]) * 60 / bpm
        self.evaluator.add_measure(idx, note["midi"], seconds_in_note, freq)   # баллы - по сырым данным
        self.update_live(idx)

        # на экране рисуем СГЛАЖЕННЫЙ голос: кружок плывёт, а за ним тянется линия
        value, strength = self.tuner.smoother.value, self.tuner.smoother.strength
        if value is not None and strength > 0.02:
            cents = cents_from_midi(value, note["midi"])
            shown = note["midi"] + max(-3.0, min(3.0, cents / 100))
            rgb = smooth_color_by_cents(cents)
            self.canvas.add_point(self.pos_beats, shown, rgb, strength)
            self.canvas.dot = (shown, rgb, strength)
        else:
            self.canvas.dot = None
        self.canvas.set_state(self.pos_beats, idx)

    def find_note(self, beat):
        for i, n in enumerate(self.timeline):
            if n["start"] <= beat < n["start"] + n["beats"]:
                return i
        return -1

    def finish(self):
        results = self.evaluator.results()
        title = self.exercise["title"]
        self.stop(silent=True)
        if not results["per_note"]:
            QMessageBox.information(self, "Итоги", "Звук не был распознан - результат не сохранён.")
            return
        self.main.db.save_session(
            self.main.user_id, self.exercise["exercise_id"], self.shift_spin.value(),
            self.bpm_spin.value(), results["accuracy"], results["avg_cents"], self.elapsed,
            results["per_note"])
        self.status.setText("Результат сохранён")
        ResultDialog(self, title, results).exec()
        self.show_mascot()


# =====================================================================
#  Профиль пользователя
# =====================================================================
def panel():
    """Тёмная полупрозрачная карточка (как в образце профиля)."""
    frame = QFrame()
    frame.setObjectName("panel")
    return frame


def separator(layout):
    line = QFrame()
    line.setObjectName("sep")
    line.setFixedHeight(1)
    layout.addWidget(line)


def kv_row(layout, key, key_width=None, value_right=True):
    """Строка "название - значение". Возвращает QLabel со значением."""
    row = QHBoxLayout()
    k = QLabel(key)
    k.setObjectName("key")
    if key_width:
        k.setFixedWidth(key_width)
    v = QLabel("-")
    v.setObjectName("muted")
    if value_right:
        v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    row.addWidget(k)
    row.addWidget(v, 1)
    layout.addLayout(row)
    return v


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()


def fill_bars(layout, items):
    """items - список (подпись, процент). Рисует подпись и тонкую полоску."""
    clear_layout(layout)
    for text, value in items:
        label = QLabel(text)
        label.setObjectName("small")
        bar = QProgressBar()
        bar.setObjectName("thin")
        bar.setRange(0, 100)
        bar.setValue(int(round(value)))
        bar.setTextVisible(False)
        layout.addWidget(label)
        layout.addWidget(bar)


class ProfilePage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.addWidget(title_label("Профиль"))
        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)

        # ---------- левая колонка ----------
        left_box = QWidget()
        left_box.setFixedWidth(310)
        left = QVBoxLayout(left_box)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(14)

        card = panel()
        lay = QVBoxLayout(card)
        lay.setSpacing(6)
        self.avatar = QLabel()
        self.avatar.setFixedSize(150, 150)
        lay.addWidget(self.avatar, 0, Qt.AlignHCenter)
        self.name_label = QLabel()
        self.name_label.setObjectName("profile_name")
        self.name_label.setAlignment(Qt.AlignCenter)
        self.role_label = QLabel()
        self.role_label.setObjectName("muted")
        self.role_label.setAlignment(Qt.AlignCenter)
        self.range_label = QLabel()
        self.range_label.setObjectName("muted")
        self.range_label.setAlignment(Qt.AlignCenter)
        self.range_label.setWordWrap(True)
        for w in (self.name_label, self.role_label, self.range_label):
            lay.addWidget(w)
        buttons = QHBoxLayout()
        btn_photo = QPushButton("Сменить фото")
        btn_photo.setObjectName("accent")
        btn_photo.clicked.connect(self.change_photo)
        btn_rename = QPushButton("Переименовать")
        btn_rename.setObjectName("outline")
        btn_rename.clicked.connect(self.rename)
        buttons.addWidget(btn_photo)
        buttons.addWidget(btn_rename)
        lay.addSpacing(6)
        lay.addLayout(buttons)
        left.addWidget(card)

        stats = panel()
        slay = QVBoxLayout(stats)
        self.st_count = kv_row(slay, "Занятий")
        separator(slay)
        self.st_time = kv_row(slay, "Общее время")
        separator(slay)
        self.st_avg = kv_row(slay, "Средняя точность")
        separator(slay)
        self.st_best = kv_row(slay, "Лучший результат")
        separator(slay)
        self.st_last = kv_row(slay, "Последнее занятие")
        left.addWidget(stats)
        left.addStretch(1)
        body.addWidget(left_box)

        # ---------- правая колонка ----------
        right = QVBoxLayout()
        right.setSpacing(14)
        body.addLayout(right, 1)

        info = panel()
        ilay = QVBoxLayout(info)
        self.in_name = kv_row(ilay, "Имя", 150, False)
        separator(ilay)
        self.in_voice = kv_row(ilay, "Тип голоса", 150, False)
        separator(ilay)
        self.in_range = kv_row(ilay, "Диапазон", 150, False)
        separator(ilay)
        self.in_created = kv_row(ilay, "Профиль создан", 150, False)
        separator(ilay)
        self.in_mic = kv_row(ilay, "Микрофон", 150, False)
        right.addWidget(info)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        right.addLayout(cards, 1)
        self.cat_layout = self._bars_card(cards, "Точность по категориям")
        self.top_layout = self._bars_card(cards, "Лучшие упражнения")
        right.addStretch(0)

    @staticmethod
    def _bars_card(parent_layout, title):
        card = panel()
        lay = QVBoxLayout(card)
        header = QLabel("<i style='color:#4dd0e1'>прогресс</i>&nbsp;&nbsp;<b>%s</b>" % title)
        header.setTextFormat(Qt.RichText)
        lay.addWidget(header)
        bars = QVBoxLayout()
        bars.setSpacing(4)
        lay.addLayout(bars)
        lay.addStretch(1)
        parent_layout.addWidget(card, 1)
        return bars

    def on_enter(self):
        user = self.main.get_user()
        if user is None:
            self.name_label.setText("Профиль не выбран")
            self.avatar.setPixmap(circular_avatar(None, 150, "?"))
            return
        uid = user["user_id"]
        name = user["username"]
        low, high = note_label(user["min_note_midi"]), note_label(user["max_note_midi"])

        self.avatar.setPixmap(circular_avatar(avatar_path(uid), 150, name))
        self.name_label.setText(name)
        self.role_label.setText(user["voice_type"])
        self.range_label.setText("Диапазон:\n%s – %s" % (low, high))

        sessions = self.main.db.get_sessions(uid, 100000)
        if sessions:
            total = sum(s["duration_sec"] for s in sessions)
            self.st_count.setText(str(len(sessions)))
            self.st_time.setText("%d мин %d с" % (total // 60, total % 60))
            self.st_avg.setText("%.1f%%" % (sum(s["accuracy_percent"] for s in sessions) / len(sessions)))
            self.st_best.setText("%.1f%%" % max(s["accuracy_percent"] for s in sessions))
            self.st_last.setText(sessions[0]["local_time"][:10])
        else:
            for label in (self.st_count, self.st_time, self.st_avg, self.st_best, self.st_last):
                label.setText("-")

        profile = self.main.db.get_audio_profile(uid)
        self.in_name.setText(name)
        self.in_voice.setText(user["voice_type"])
        self.in_range.setText("%s – %s" % (low, high))
        self.in_created.setText(user["created_at"][:10])
        self.in_mic.setText(profile["input_device"] if profile and profile["input_device"] else "По умолчанию")

        fill_bars(self.cat_layout, [("%s (занятий: %d)" % (r["name"], r["cnt"]), r["avg_acc"])
                                    for r in self.main.db.get_category_stats(uid)])
        top = self.main.db.get_top_exercises(uid)
        fill_bars(self.top_layout, [("%s - %.0f%%" % (r["title"], r["best"]), r["best"]) for r in top]
                  or [("Пока нет результатов - пройдите упражнение", 0)])

    def change_photo(self):
        if not self.main.require_user():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Выберите фото", "",
                                              "Изображения (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        if not save_avatar(path, self.main.user_id):
            QMessageBox.warning(self, "Фото", "Не удалось открыть изображение.")
            return
        self.on_enter()

    def rename(self):
        user = self.main.get_user()
        if user is None:
            self.main.require_user()
            return
        name, ok = QInputDialog.getText(self, "Переименовать", "Имя ученика:", text=user["username"])
        name = name.strip()
        if ok and name:
            self.main.db.rename_user(user["user_id"], name)
            self.on_enter()


# =====================================================================
#  Определение диапазона
# =====================================================================
class RangePage(BasePage):
    HOLD_SECONDS = 2.0

    def __init__(self, main):
        super().__init__(main)
        self.step = 0           # 0 - ожидание, 1 - низкая нота, 2 - высокая, 3 - готово
        self.low = self.high = None
        self.candidate = None
        self.hold_start = 0.0

        layout = QVBoxLayout(self)
        layout.addWidget(title_label("Определение диапазона"))
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setObjectName("card")
        layout.addWidget(self.info)

        self.tuner = TunerWidget()
        layout.addWidget(self.tuner)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)           # мелкие шаги - полоса заполняется плавно
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(16)
        layout.addWidget(self.progress)
        self.shown = 0.0                          # то, что сейчас нарисовано на полосе (0..1)

        self.result = QLabel("")
        self.result.setObjectName("card")
        layout.addWidget(self.result)

        self.btn = QPushButton("Начать")
        self.btn.setObjectName("big")
        self.btn.clicked.connect(self.begin)
        layout.addWidget(self.btn)
        layout.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.tick)
        self.show_step_text()

    def show_step_text(self):
        texts = {
            0: "Нажмите «Начать». Сначала спойте самую НИЗКУЮ удобную ноту, затем самую ВЫСОКУЮ. "
               "Каждую ноту нужно держать 2 секунды.",
            1: "Спойте самую НИЗКУЮ удобную ноту и держите её 2 секунды...",
            2: "Теперь спойте самую ВЫСОКУЮ удобную ноту и держите её 2 секунды...",
            3: "Готово! Диапазон сохранён в профиль.",
        }
        self.info.setText(texts[self.step])

    def on_enter(self):
        if not self.main.audio.input_ok():
            self.main.audio.start_input()
        self.timer.start()

    def on_leave(self):
        self.timer.stop()
        self.main.audio.stop_input()

    def begin(self):
        if not self.main.require_user():
            return
        if not self.main.audio.input_ok() and not self.main.audio.start_input():
            QMessageBox.warning(self, "Микрофон", "Не удалось открыть микрофон. Проверьте настройки.")
            return
        self.step = 1
        self.low = self.high = None
        self.candidate = None
        self.shown = 0.0
        self.result.setText("")
        self.btn.setText("Заново")
        self.show_step_text()

    def tick(self):
        freq = self.main.audio.read_pitch() if self.main.audio.input_ok() else None
        self.tuner.set_freq(freq)

        # решение принимаем по СГЛАЖЕННОЙ ноте: короткие провалы звука не сбрасывают отсчёт
        m = self.tuner.current_midi() if self.step in (1, 2) else None
        target = 0.0
        if m is not None:
            now = time.perf_counter()
            if self.candidate is None or abs(m - self.candidate) > 0.7:
                self.candidate = round(m)       # нота "поплыла" - начинаем отсчёт заново
                self.hold_start = now
            held = now - self.hold_start
            target = min(held / self.HOLD_SECONDS, 1.0)
        else:
            self.candidate = None

        # полоса плавно догоняет цель: заполняется неспешно и так же плавно опустошается
        self.shown += (target - self.shown) * (0.22 if target >= self.shown else 0.10)
        self.progress.setValue(int(self.shown * 1000))

        if self.candidate is not None and target >= 1.0 and self.shown > 0.98:
            self.note_taken(self.candidate)

    def note_taken(self, midi):
        self.candidate = None
        if self.step == 1:
            self.low = midi
            self.result.setText("Нижняя нота: " + note_label(midi))
            self.step = 2
        else:
            if midi <= self.low:
                QMessageBox.information(self, "Диапазон", "Верхняя нота должна быть выше нижней. Попробуйте ещё раз.")
                return
            self.high = midi
            self.finish()
        self.show_step_text()

    def finish(self):
        voice = voice_type_by_range(self.low, self.high)
        self.main.db.update_user_range(self.main.user_id, self.low, self.high, voice)
        self.step = 3
        self.result.setText("%s: %s – %s" % (voice, note_label(self.low), note_label(self.high)))


# =====================================================================
#  Статистика
# =====================================================================
class StatsPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        layout = QVBoxLayout(self)
        layout.addWidget(title_label("Статистика и прогресс"))
        self.summary = QLabel()
        self.summary.setObjectName("card")
        layout.addWidget(self.summary)
        self.chart = LineChart()
        layout.addWidget(self.chart)
        self.problems = QLabel()
        self.problems.setWordWrap(True)
        layout.addWidget(self.problems)
        self.table = make_table(["Дата", "Упражнение", "Тональность", "BPM", "Точность, %",
                                 "Откл., центы", "Время, с"])
        layout.addWidget(self.table, 1)

    def on_enter(self):
        self.table.setRowCount(0)
        user = self.main.get_user()
        if user is None:
            self.summary.setText("Профиль не выбран.")
            self.chart.set_values([])
            self.problems.setText("")
            return
        sessions = self.main.db.get_sessions(user["user_id"], 100)
        if sessions:
            avg = sum(s["accuracy_percent"] for s in sessions) / len(sessions)
            total = sum(s["duration_sec"] for s in sessions)
            self.summary.setText("Занятий: %d    Общее время: %d мин %d с    Средняя точность: %.1f%%"
                                 % (len(sessions), total // 60, total % 60, avg))
        else:
            self.summary.setText("Занятий пока нет.")
        last = [s["accuracy_percent"] for s in sessions[:20]]
        self.chart.set_values(list(reversed(last)))      # от старых к новым

        for s in sessions:
            add_row(self.table, [s["local_time"], s["title"], "%+d" % s["transposition_shift"],
                                 s["actual_bpm"], "%.1f" % s["accuracy_percent"],
                                 "%.1f" % s["avg_cents_deviation"], s["duration_sec"]])

        problem_notes = self.main.db.get_problem_notes(user["user_id"])
        if problem_notes:
            parts = []
            for p in problem_notes:
                way = "занижаете" if p["avg_cents"] < 0 else "завышаете"
                parts.append("%s (%s на %d ц.)" % (note_label(p["midi"]), way, abs(round(p["avg_cents"]))))
            self.problems.setText("Проблемные ноты: " + ", ".join(parts))
        else:
            self.problems.setText("Проблемные ноты появятся после нескольких занятий.")


# =====================================================================
#  Настройки аудио
# =====================================================================
class SettingsPage(BasePage):
    BUFFERS = [256, 512, 1024]

    def __init__(self, main):
        super().__init__(main)
        layout = QVBoxLayout(self)
        layout.addWidget(title_label("Настройки аудио"))

        form = QFormLayout()
        self.in_combo = QComboBox()
        self.out_combo = QComboBox()
        self.buf_combo = QComboBox()
        for b in self.BUFFERS:
            self.buf_combo.addItem("%d сэмплов" % b, b)
        form.addRow("Микрофон:", self.in_combo)
        form.addRow("Устройство вывода:", self.out_combo)
        form.addRow("Размер буфера:", self.buf_combo)
        layout.addLayout(form)

        gate_row = QHBoxLayout()
        self.gate_slider = QSlider(Qt.Horizontal)
        self.gate_slider.setRange(-60, -10)
        self.gate_slider.setValue(-40)
        self.gate_label = QLabel()
        self.gate_slider.valueChanged.connect(self.on_gate_changed)
        gate_row.addWidget(QLabel("Noise Gate:"))
        gate_row.addWidget(self.gate_slider, 1)
        gate_row.addWidget(self.gate_label)
        layout.addLayout(gate_row)

        layout.addWidget(QLabel("Уровень входного сигнала:"))
        self.level = QProgressBar()
        self.level.setRange(0, 100)
        self.level.setTextVisible(False)
        layout.addWidget(self.level)
        self.level_label = QLabel("")
        layout.addWidget(self.level_label)
        self.btn_test = QPushButton("🎙  Проверить микрофон")
        self.btn_test.setObjectName("outline")
        self.btn_test.clicked.connect(self.toggle_test)
        layout.addWidget(self.btn_test)

        btn = QPushButton("Применить и сохранить")
        btn.setObjectName("big")
        btn.clicked.connect(self.apply)
        layout.addWidget(btn)
        layout.addStretch(1)

        self.testing = False                      # идёт ли сейчас проверка микрофона
        self.level_shown = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.update_level)
        self.on_gate_changed(-40)
        self.reset_level_view()

    def on_enter(self):
        inputs, outputs = AudioService.list_devices()
        self.in_combo.clear()
        self.out_combo.clear()
        self.in_combo.addItem("По умолчанию", None)
        self.out_combo.addItem("По умолчанию", None)
        for name in inputs:
            self.in_combo.addItem(name, name)
        for name in outputs:
            self.out_combo.addItem(name, name)

        profile = self.main.db.get_audio_profile(self.main.user_id) if self.main.user_id else None
        if profile:
            self.in_combo.setCurrentIndex(max(0, self.in_combo.findData(profile["input_device"])))
            self.out_combo.setCurrentIndex(max(0, self.out_combo.findData(profile["output_device"])))
            self.buf_combo.setCurrentIndex(max(0, self.buf_combo.findData(profile["buffer_size"])))
            self.gate_slider.setValue(int(profile["noise_gate_db"]))
        self.stop_test()                          # микрофон сам не включается - только по кнопке

    def on_leave(self):
        self.stop_test()
        self.main.apply_audio_profile()           # несохранённый выбор устройств не должен «прилипнуть»

    def on_gate_changed(self, value):
        self.gate_label.setText("%d дБ" % value)
        self.main.audio.noise_gate_db = float(value)

    # ----- проверка микрофона -----
    def reset_level_view(self):
        self.level_shown = 0.0
        self.level.setValue(0)
        self.level_label.setText("Нажмите «Проверить микрофон», затем скажите что-нибудь.")

    def toggle_test(self):
        if self.testing:
            self.stop_test()
        else:
            self.start_test()

    def start_test(self):
        # проверяем именно тот микрофон, который выбран в списке (даже если ещё не сохранён)
        self.main.audio.configure(self.in_combo.currentData(), self.out_combo.currentData(),
                                  self.buf_combo.currentData(), self.gate_slider.value())
        if not self.main.audio.start_input():
            QMessageBox.warning(self, "Микрофон", "Не удалось открыть выбранный микрофон.")
            return
        self.testing = True
        self.btn_test.setText("■  Остановить проверку")
        self.timer.start()
        self.main.update_music()                  # на время проверки фоновая музыка выключается

    def stop_test(self):
        self.testing = False
        self.timer.stop()
        self.main.audio.stop_input()
        self.btn_test.setText("🎙  Проверить микрофон")
        self.reset_level_view()
        self.main.update_music()

    def update_level(self):
        if not self.main.audio.input_ok():
            self.level_shown = 0.0
            self.level.setValue(0)
            self.level_label.setText("Микрофон не подключён")
            return
        db = self.main.audio.get_level_db()
        self.level_shown = smooth_level(self.level_shown, level_percent(db))
        self.level.setValue(int(self.level_shown))
        if db >= self.gate_slider.value():
            self.level_label.setText("%.0f дБ - выше порога, голос будет анализироваться" % db)
        else:
            self.level_label.setText("%.0f дБ - ниже порога, считается тишиной" % db)

    def apply(self):
        if not self.main.require_user():
            return
        self.main.audio.configure(self.in_combo.currentData(), self.out_combo.currentData(),
                                  self.buf_combo.currentData(), self.gate_slider.value())
        self.main.audio.stop_output()
        opened = self.main.audio.start_input()      # заодно проверяем, что микрофон открывается
        if not self.testing:
            self.main.audio.stop_input()            # без проверки микрофон держать открытым не нужно
        if not opened:
            self.stop_test()
            QMessageBox.warning(self, "Микрофон", "Не удалось открыть выбранный микрофон.")
            return
        self.main.db.save_audio_profile(
            self.main.user_id, self.in_combo.currentData(), self.out_combo.currentData(),
            self.main.audio.sample_rate, self.buf_combo.currentData(), self.gate_slider.value())
        QMessageBox.information(self, "Настройки", "Настройки сохранены.")
