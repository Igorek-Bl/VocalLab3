"""Главное окно: переливающийся фон, главный экран-меню, разделы с кнопкой «Назад», мишка и фоновая музыка."""
import os
import time

from PySide6.QtCore import QSettings, QTimer, Qt, QEvent
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QPushButton,
                               QStackedWidget, QMessageBox, QInputDialog)

from audio_service import AudioService
from background_music import BackgroundMusic
from database import DatabaseRepository
from pages import (HomePage, TrainingPage, ProfilePage, RangePage, StatsPage, SettingsPage)
from karaoke import ExercisesPage
from music_rules import music_blocked
from widgets import GradientBackground, MascotOverlay

STYLE = """
QWidget { background: transparent; color: #f4f5f9; font-family: 'Segoe UI'; font-size: 15px; }

QLabel#logo    { font-size: 50px; font-weight: bold; color: #ffffff; }
QLabel#tagline { font-size: 18px; color: #f0e9ee; }
QLabel#title { font-size: 26px; font-weight: bold; padding: 4px 0 8px 0; }
QLabel#card  { background-color: rgba(16, 18, 26, 175); border-radius: 10px; padding: 14px; font-size: 18px; }
QLabel#hint  { color: #cfd3de; font-size: 12px; }
QLabel#key   { font-weight: bold; }
QLabel#muted { color: #c3c7d4; }
QLabel#small { font-size: 13px; }
QLabel#profile_name { font-size: 24px; font-weight: bold; }

QFrame#panel { background-color: rgba(16, 18, 26, 175); border-radius: 12px; }
QFrame#sep   { background-color: rgba(255, 255, 255, 40); }

QPushButton { background-color: rgba(28, 30, 44, 190); border: none; border-radius: 8px; padding: 9px 16px; }
QPushButton:hover { background-color: rgba(60, 64, 90, 215); }
QPushButton:checked { background-color: #ff6b4a; }
QPushButton#big { background-color: #ff6b4a; font-size: 17px; font-weight: bold; padding: 12px 22px; }
QPushButton#big:hover { background-color: #ff8466; }
QPushButton#accent { background-color: #ff6b4a; font-weight: bold; }
QPushButton#accent:hover { background-color: #ff8466; }
QPushButton#outline { background-color: transparent; border: 1px solid #ff6b4a; }
QPushButton#outline:hover { background-color: rgba(255, 107, 74, 70); }
QPushButton#back { background-color: rgba(16, 18, 26, 190); border-radius: 18px; padding: 8px 20px;
                   font-size: 16px; font-weight: bold; }
QPushButton#back:hover { background-color: #ff6b4a; }

QComboBox, QLineEdit, QSpinBox { background-color: rgba(24, 26, 38, 225); border: 1px solid rgba(255, 255, 255, 60);
                                 border-radius: 6px; padding: 6px; }
QComboBox QAbstractItemView { background-color: #23263a; selection-background-color: #ff6b4a; }
QCheckBox { spacing: 8px; }

QTableWidget { background-color: rgba(16, 18, 26, 175); gridline-color: rgba(255, 255, 255, 30); border: none;
               border-radius: 8px; }
QHeaderView::section { background-color: rgba(40, 44, 62, 230); padding: 6px; border: none; font-weight: bold; }
QTableWidget::item:selected { background-color: #ff6b4a; }

QProgressBar { background-color: rgba(255, 255, 255, 45); border-radius: 6px; text-align: center; height: 14px; }
QProgressBar::chunk { background-color: #3ddc84; border-radius: 6px; }
QProgressBar#thin { max-height: 6px; min-height: 6px; border-radius: 3px; }
QProgressBar#thin::chunk { background-color: #4f8cff; border-radius: 3px; }

QSlider::groove:horizontal { height: 6px; background: rgba(255, 255, 255, 60); border-radius: 3px; }
QSlider::handle:horizontal { background: #ff6b4a; width: 18px; margin: -6px 0; border-radius: 9px; }

QTabWidget::pane { border: none; }
QTabBar::tab { background-color: rgba(28, 30, 44, 190); padding: 10px 28px; margin-right: 6px; font-size: 16px;
               border-top-left-radius: 8px; border-top-right-radius: 8px; }
QTabBar::tab:selected { background-color: #ff6b4a; font-weight: bold; }
QTabBar::tab:hover:!selected { background-color: rgba(60, 64, 90, 215); }

QListWidget { background-color: rgba(16, 18, 26, 175); border: none; border-radius: 8px; padding: 4px; }
QListWidget::item { padding: 10px; border-radius: 6px; }
QListWidget::item:selected { background-color: #ff6b4a; }
QPlainTextEdit { background-color: rgba(24, 26, 38, 225); border: 1px solid rgba(255, 255, 255, 60);
                 border-radius: 6px; padding: 6px; }

QDialog, QMessageBox, QInputDialog { background-color: #1d1f2e; }
"""


class PageFrame(QWidget):
    """Обёртка раздела: сверху кнопка «← Назад», под ней сам раздел."""
    def __init__(self, page, on_back):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 16, 26, 14)
        top = QHBoxLayout()
        back = QPushButton("←  Назад")
        back.setObjectName("back")
        back.setCursor(Qt.PointingHandCursor)
        back.clicked.connect(on_back)
        top.addWidget(back)
        top.addStretch(1)
        layout.addLayout(top)
        layout.addWidget(page, 1)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VocalLab Desktop – тренажёр вокала")
        icon_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")
        self.setWindowIcon(QIcon(icon_file))                 # значок перед названием в заголовке и на панели задач
        self.setMinimumSize(1100, 720)
        self.resize(1200, 780)

        self.db = DatabaseRepository()
        self.audio = AudioService()
        self.user_id = None
        self.settings = QSettings("VocalLab", "VocalLab")
        self.current_page = None
        self.music = BackgroundMusic(self.settings, parent=self)
        self._music_block_until = 0.0

        # --- центральный виджет с переливающимся фоном ---
        central = GradientBackground()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)

        # --- разделы: главный экран без рамки, остальные с кнопкой «Назад» ---
        self.stack = QStackedWidget()
        root.addWidget(self.stack)
        self.pages = {
            "home": HomePage(self),
            "profile": ProfilePage(self),
            "catalog": ExercisesPage(self),          # вкладки: Распевки и Караоке
            "training": TrainingPage(self),
            "range": RangePage(self),
            "stats": StatsPage(self),
            "settings": SettingsPage(self),
        }
        self.screens = {}                            # то, что реально лежит в стопке
        for name, page in self.pages.items():
            screen = page if name == "home" else PageFrame(page, self.go_home)
            self.screens[name] = screen
            self.stack.addWidget(screen)

        # --- мишка-маскот поверх всего окна (в левом нижнем углу) ---
        self.mascot = MascotOverlay(central)

        # --- первый запуск / выбор профиля ---
        users = self.db.get_users()
        if users:
            last = self.settings.value("last_user", type=int)
            ids = [u["user_id"] for u in users]
            self.set_user(last if last in ids else ids[0])
        self.show_page("home")
        if not users:
            QTimer.singleShot(300, self.first_run)

        # --- раз в четверть секунды решаем, нужна ли сейчас фоновая музыка ---
        self.music_timer = QTimer(self)
        self.music_timer.setInterval(250)
        self.music_timer.timeout.connect(self.update_music)
        self.music_timer.start()

    # ---------- навигация ----------
    def show_page(self, name):
        if self.current_page:
            self.pages[self.current_page].on_leave()
        self.current_page = name
        self.stack.setCurrentWidget(self.screens[name])
        self.pages[name].on_enter()

        # мишка появляется только перед началом упражнения
        training = self.pages["training"]
        if name == "training":
            ready = training.exercise is not None and training.state == "idle"
            training.mascot_space.setVisible(ready)
            if ready:
                self.mascot.appear("Готов начинать?")
            else:
                self.mascot.disappear()
        else:
            self.mascot.disappear()
        self.update_music()                          # музыка реагирует на смену раздела сразу

    def go_home(self):
        self.show_page("home")

    def start_exercise(self, exercise_id):
        self.pages["training"].set_exercise(self.db.get_exercise(exercise_id))
        self.show_page("training")

    def open_training(self):
        """Плитка «Тренировка»: открываем выбранное упражнение, а если его нет - последнее или первое."""
        if not self.require_user():
            return
        if self.pages["training"].exercise is None:
            sessions = self.db.get_sessions(self.user_id, 1)
            exercise_id = sessions[0]["exercise_id"] if sessions else self.db.get_exercises()[0]["exercise_id"]
            self.start_exercise(exercise_id)
        else:
            self.show_page("training")

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:    # нажали «свернуть» или развернули окно
            self.update_music()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "mascot"):
            self.mascot.reposition()

    # ---------- фоновая музыка ----------
    def update_music(self):
        """Решает, нужна ли сейчас фоновая музыка (правила - в music_rules.py).
        Вызывается сразу при нажатии «Старт», запуске видео, открытии полного экрана, смене раздела,
        а также по таймеру на всякий случай."""
        if not hasattr(self, "screens"):            # окно ещё собирается
            return
        catalog = self.pages["catalog"]
        minimized = self.isMinimized()
        blocked = music_blocked(self.current_page, self.pages["training"].state,
                                catalog.karaoke_playing(), catalog.karaoke_fullscreen(),
                                self.pages["settings"].testing, minimized)
        now = time.monotonic()
        if blocked and not minimized:
            self._music_block_until = now + 2.5                    # после паузы вернёмся не сразу
        # окно свернули - музыка на паузе; развернули - сразу продолжается
        self.music.set_wanted(not minimized and now >= self._music_block_until)

    # ---------- профили ----------
    def get_user(self):
        return self.db.get_user(self.user_id) if self.user_id else None

    def set_user(self, user_id):
        self.user_id = user_id
        self.settings.setValue("last_user", user_id)
        self.apply_audio_profile()
        if self.current_page:
            self.show_page(self.current_page)

    def apply_audio_profile(self):
        """Применяет сохранённые настройки аудио текущего профиля (или значения по умолчанию)."""
        profile = self.db.get_audio_profile(self.user_id) if self.user_id else None
        if profile:
            self.audio.configure(profile["input_device"], profile["output_device"],
                                 profile["buffer_size"], profile["noise_gate_db"])
        else:
            self.audio.configure(None, None, 512, -40)

    def create_user_dialog(self):
        name, ok = QInputDialog.getText(self, "Новый профиль", "Имя ученика:")
        name = name.strip()
        if not ok or not name:
            return
        self.set_user(self.db.add_user(name))
        answer = QMessageBox.question(self, "Диапазон",
                                      "Определить диапазон голоса сейчас? (займёт около минуты)")
        if answer == QMessageBox.Yes:
            self.show_page("range")

    def first_run(self):
        QMessageBox.information(self, "Добро пожаловать",
                                "Это первый запуск VocalLab.\nСоздайте профиль ученика, чтобы начать.")
        self.create_user_dialog()

    def require_user(self):
        if self.user_id is not None:
            return True
        QMessageBox.information(self, "Профиль", "Сначала создайте профиль ученика.")
        self.create_user_dialog()
        return False

    def closeEvent(self, event):
        if getattr(self, "_closed", False):                   # повторное закрытие ничего не делает
            event.accept()
            return
        self._closed = True
        if self.current_page:
            self.pages[self.current_page].on_leave()      # в т.ч. закрывает видео на весь экран
        self.music.stop()
        self.audio.stop_all()
        self.db.close()
        event.accept()
