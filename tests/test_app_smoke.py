"""
Сквозные проверки всего приложения на поддельном Qt (см. fake_qt.py): экраны создаются, переключаются,
рисуются, а сценарии (тренировка, диапазон, настройки, караоке, музыка) проходятся от начала до конца.
Запуск:  python -m unittest discover -v tests
"""
import json
import math
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import fake_qt                                    # noqa: E402  (должен стоять до импорта приложения)
sd = fake_qt.install()

import database                                   # noqa: E402
import karaoke_store as store                     # noqa: E402
import widgets                                    # noqa: E402
import main_window                                # noqa: E402
import karaoke                                    # noqa: E402
from fake_qt import (QTimer, QSettings, QMessageBox, QInputDialog, QFileDialog, QDialog, QMediaPlayer,  # noqa: E402
                     FakeFrame, _EnumVal)
from yin import midi_to_freq                      # noqa: E402


class Clock:
    """Управляемое время: тест сам решает, сколько секунд прошло."""
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Event:
    """Минимальная замена событий мыши/клавиатуры/окна."""
    def __init__(self, kind="", x=0, y=0, key=None, urls=()):
        self.kind, self._x, self._y, self._key, self._urls = kind, x, y, key, urls
        self.accepted = False

    def type(self): return _EnumVal(self.kind)
    def key(self): return self._key
    def button(self): return fake_qt.Qt.LeftButton
    def position(self): return fake_qt.QPointF(self._x, self._y)
    def accept(self): self.accepted = True
    def acceptProposedAction(self): self.accepted = True
    def mimeData(self): return self
    def hasUrls(self): return bool(self._urls)
    def urls(self): return [fake_qt.QUrl(u) for u in self._urls]


class AppCase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        for target in ("perf_counter", "monotonic"):
            p = mock.patch.object(time, target, self.clock)
            p.start()
            self.addCleanup(p.stop)

        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        store.KARAOKE_DIR = os.path.join(self.tmp, "karaoke")
        widgets.AVATAR_DIR = os.path.join(self.tmp, "avatars")
        db_file = os.path.join(self.tmp, "t.db")
        main_window.DatabaseRepository = lambda: database.DatabaseRepository(db_file)

        QSettings.store.clear()
        QTimer.pending.clear()
        QTimer.all.clear()
        QMessageBox.log.clear()
        QMessageBox.answers.clear()
        QDialog.hooks.clear()
        QInputDialog.next = ("Тестовый ученик", True)
        QFileDialog.open_path = QFileDialog.save_path = ""
        sd._Stream.fail_open = False
        sd.InputStream.instances.clear()
        sd.OutputStream.instances.clear()
        QMediaPlayer.default_duration = 120000

    def make_window(self, with_user=True):
        if with_user:
            db = database.DatabaseRepository(os.path.join(self.tmp, "t.db"))
            uid = db.add_user("Ирина")
            db.update_user_range(uid, 48, 69, "Тенор")
            db.close()
        win = main_window.MainWindow()
        win.show()
        self.addCleanup(win.close)
        return win

    def step(self, win, dt=0.02):
        self.clock.t += dt

    def warnings(self):
        return [m for m in QMessageBox.log if m[0] == "warning"]


# ======================================================================
class TestStartupAndNavigation(AppCase):
    def test_window_builds_and_home_is_shown(self):
        win = self.make_window()
        self.assertEqual(win.current_page, "home")
        self.assertTrue(win.pages["home"].isVisible())
        self.assertFalse(win.pages["profile"].isVisible())
        self.assertEqual(win.windowTitle(), "VocalLab Desktop – тренажёр вокала")
        self.assertEqual(win.pages["home"].user_combo.currentText(), "Ирина")

    def test_every_page_opens_and_back_returns_home(self):
        win = self.make_window()
        for name in ("profile", "catalog", "training", "range", "stats", "settings"):
            win.show_page(name)
            self.assertEqual(win.current_page, name)
            self.assertTrue(win.pages[name].isVisible(), name)
            self.assertFalse(win.pages["home"].isVisible(), name)
            win.go_home()                                   # то же, что кнопка «Назад»
            self.assertEqual(win.current_page, "home")
            self.assertTrue(win.pages["home"].isVisible())
            self.assertFalse(win.pages[name].isVisible(), name)
        self.assertEqual(self.warnings(), [])

    def test_back_button_exists_on_every_section(self):
        win = self.make_window()
        for name, screen in win.screens.items():
            if name == "home":
                continue
            self.assertIsInstance(screen, main_window.PageFrame)
            back = [c for c in screen._children if getattr(c, "_name", "") == "back"]
            self.assertEqual(len(back), 1, name)
            win.show_page(name)
            back[0].click()
            self.assertEqual(win.current_page, "home", name)

    def test_home_tiles_open_sections(self):
        win = self.make_window()
        home = win.pages["home"]
        tiles = [c for c in home._children if isinstance(c, widgets.MenuTile)]
        self.assertEqual(len(tiles), 6)
        expected = ["profile", "catalog", "training", "range", "stats", "settings"]
        for tile, page in zip(tiles, expected):
            win.go_home()
            tile.mouseReleaseEvent(Event(x=1, y=1))        # без нажатия клик не считается
            self.assertEqual(win.current_page, "home")
            tile.mousePressEvent(Event(x=1, y=1))
            tile.mouseReleaseEvent(Event(x=1, y=1))
            self.assertEqual(win.current_page, page)
        self.assertIsNotNone(win.pages["training"].exercise)    # «Тренировка» сама выбрала упражнение

    def test_first_run_creates_profile(self):
        win = self.make_window(with_user=False)
        self.assertIsNone(win.user_id)
        QMessageBox.answers.append(_EnumVal("Yes"))             # «определить диапазон сейчас?»
        QTimer.run_pending()                                    # окно приветствия
        self.assertIsNotNone(win.user_id)
        self.assertEqual(win.current_page, "range")
        self.assertEqual(win.get_user()["username"], "Тестовый ученик")

    def test_sections_without_user_ask_to_create(self):
        win = self.make_window(with_user=False)
        QMessageBox.answers.append(_EnumVal("No"))
        QInputDialog.next = ("Оля", True)
        win.pages["home"].open_section("training")              # плитка «Тренировка» без профиля
        self.assertEqual(win.get_user()["username"], "Оля")

    def test_switch_profile_from_home(self):
        win = self.make_window()
        QInputDialog.next = ("Пётр", True)
        QMessageBox.answers.append(_EnumVal("No"))
        win.create_user_dialog()
        self.assertEqual(win.get_user()["username"], "Пётр")
        home = win.pages["home"]
        self.assertEqual(home.user_combo.count(), 2)
        first = home.user_combo.findData(1)
        home.user_combo.choose(first)
        self.assertEqual(win.get_user()["username"], "Ирина")

    def test_all_custom_widgets_paint_without_errors(self):
        win = self.make_window()
        painted_before = fake_qt.QPainter.painted
        for name in win.pages:
            win.show_page(name)

            def walk(w):
                for c in w._children:
                    yield c
                    yield from walk(c)
            for w in [win.screens[name]] + list(walk(win.screens[name])):
                if type(w).paintEvent is not fake_qt.QWidget.paintEvent:
                    w.paintEvent(None)
        win.centralWidget().paintEvent(None)
        win.mascot.appear("Готов начинать?")
        win.mascot.paintEvent(None)
        self.assertGreater(fake_qt.QPainter.painted, painted_before + 10)

    def test_music_plays_by_default_and_closes_cleanly(self):
        win = self.make_window()
        self.assertTrue(win.music.available)
        for _ in range(60):
            self.step(win, 0.05)
            win.music._step()
        self.assertGreater(win.music.out.volume(), 0)
        self.assertEqual(win.music.player.playbackState(), QMediaPlayer.PlaybackState.PlayingState)



# ======================================================================
class Mic:
    """«Голос» в микрофоне: подаёт синусоиду в callback открытого входного потока."""
    def __init__(self):
        self.phase = 0.0

    def feed(self, freq, n=882, amp=0.3):
        streams = [s for s in sd.InputStream.instances if s.active]
        if not streams:
            return
        if freq is None:
            block = np.zeros(n, np.float32)
        else:
            t = np.arange(n)
            block = (amp * np.sin(self.phase + 2 * math.pi * freq * t / 44100)).astype(np.float32)
            self.phase += 2 * math.pi * freq * n / 44100
        streams[-1].callback(block.reshape(-1, 1), n, None, None)


class FlowCase(AppCase):
    def setUp(self):
        super().setUp()
        self.mic = Mic()

    def exercise_id(self, win, title):
        return next(r["exercise_id"] for r in win.db.get_exercises() if r["title"] == title)

    def sing(self, win, seconds, freq):
        tr_page = win.pages[win.current_page]
        for _ in range(int(seconds / 0.02)):
            self.clock.t += 0.02
            self.mic.feed(freq)
            tr_page.tick()
            getattr(tr_page, "tuner", None) and tr_page.tuner.animate()

    def run_exercise(self, win, offset_cents=0.0, silent=False, max_steps=3000):
        """Нажимает «Старт» и поёт заданные ноты до конца упражнения."""
        tr = win.pages["training"]
        tr.btn_start.click()
        QTimer.run_pending()                                       # мишка прощается и уезжает
        for _ in range(max_steps):
            if tr.state == "idle":
                return True
            self.clock.t += 0.02
            idx = tr.find_note(tr.pos_beats) if tr.pos_beats >= 0 else -1
            note = tr.timeline[idx] if idx >= 0 else None
            if silent or note is None or note["midi"] is None:
                self.mic.feed(None)
            else:
                self.mic.feed(midi_to_freq(note["midi"] + offset_cents / 100))
            tr.tick()
            tr.tuner.animate()
        return False


class TestTraining(FlowCase):
    def open_training(self, title="Длинная нота"):
        win = self.make_window()
        win.start_exercise(self.exercise_id(win, title))
        return win, win.pages["training"]

    def test_opening_shows_mascot_and_reserves_space(self):
        win, tr = self.open_training()
        self.assertEqual(win.current_page, "training")
        self.assertTrue(win.mascot.shown)
        self.assertEqual(win.mascot.text, "Готов начинать?")
        self.assertTrue(tr.mascot_space.isVisible())
        self.assertEqual(tr.title.text(), "Тренировка: Длинная нота")
        self.assertEqual(tr.bpm_spin.value(), 60)

    def test_full_exercise_with_perfect_voice_is_saved(self):
        win, tr = self.open_training("Мажорное трезвучие")
        self.assertTrue(self.run_exercise(win))
        sessions = win.db.get_sessions(win.user_id)
        self.assertEqual(len(sessions), 1)
        self.assertGreater(sessions[0]["accuracy_percent"], 85)
        self.assertLess(sessions[0]["avg_cents_deviation"], 15)
        metrics = win.db.conn.execute("SELECT COUNT(*) FROM SessionNoteMetrics").fetchone()[0]
        self.assertGreaterEqual(metrics, 3)
        self.assertEqual(tr.status.text(), "Результат сохранён")
        self.assertEqual(tr.state, "idle")
        self.assertTrue(win.mascot.shown)                        # после упражнения мишка возвращается
        self.assertTrue(tr.mascot_space.isVisible())
        self.assertEqual(self.warnings(), [])

    def test_flat_voice_scores_lower(self):
        win, tr = self.open_training("Мажорное трезвучие")
        self.run_exercise(win, offset_cents=-28)                  # на 28 центов ниже
        acc = win.db.get_sessions(win.user_id)[0]["accuracy_percent"]
        self.assertTrue(30 < acc < 70, acc)

    def test_silence_gives_zero(self):
        win, tr = self.open_training("Мажорное трезвучие")
        self.run_exercise(win, silent=True)
        self.assertEqual(win.db.get_sessions(win.user_id)[0]["accuracy_percent"], 0)

    def test_octave_higher_is_accepted(self):
        win, tr = self.open_training("Мажорное трезвучие")
        tr.tick()
        self.assertTrue(self.run_exercise(win, offset_cents=1200))
        self.assertGreater(win.db.get_sessions(win.user_id)[0]["accuracy_percent"], 80)

    def test_start_silences_music_and_hides_mascot(self):
        win, tr = self.open_training()
        for _ in range(40):                                         # музыка успела заиграть
            self.clock.t += 0.05
            win.music._step()
        self.assertGreater(win.music.current, 0)
        tr.btn_start.click()
        self.assertEqual(tr.state, "running")
        self.assertFalse(win.music.wanted)                          # «Старт» - сразу тишина
        for _ in range(8):
            win.music._step()
        self.assertEqual(win.music.current, 0.0)
        self.assertEqual(win.music.player.playbackState(), QMediaPlayer.PlaybackState.PausedState)
        QTimer.run_pending()
        self.assertFalse(tr.mascot_space.isVisible())               # место под мишку освободилось
        self.assertFalse(win.mascot.shown)
        self.assertFalse(tr.bpm_spin.isEnabled())

    def test_pause_resume_and_stop(self):
        win, tr = self.open_training()
        tr.btn_start.click()
        self.sing(win, 1.0, None)
        tr.btn_start.click()                                        # пауза
        self.assertEqual(tr.state, "paused")
        self.assertEqual(tr.btn_start._text, "Продолжить")
        self.assertFalse(win.music.wanted)                          # на паузе упражнения музыка по-прежнему тихо
        beat = tr.pos_beats
        self.sing(win, 0.5, None)
        self.assertEqual(tr.pos_beats, beat)                        # время стоит
        tr.btn_start.click()                                        # продолжить
        self.assertEqual(tr.state, "running")
        tr.btn_stop.click()
        self.assertEqual(tr.state, "idle")
        self.assertEqual(win.db.get_sessions(win.user_id), [])      # остановленное не сохраняется
        self.assertIn("остановлена", tr.status.text())
        self.assertTrue(win.mascot.shown)
        self.assertTrue(tr.mascot_space.isVisible())
        self.assertTrue(tr.bpm_spin.isEnabled())

    def test_microphone_unplugged_pauses_training(self):
        win, tr = self.open_training()
        tr.btn_start.click()
        self.sing(win, 0.5, None)
        for s in sd.InputStream.instances:
            s.active = False                                        # микрофон «выдернули»
        self.clock.t += 0.02
        tr.tick()
        self.assertEqual(tr.state, "paused")
        self.assertEqual(len(self.warnings()), 1)
        tr.tick()
        tr.tick()
        self.assertEqual(len(self.warnings()), 1)                   # окно не повторяется

    def test_start_with_broken_microphone_shows_warning(self):
        win, tr = self.open_training()
        for s in sd.InputStream.instances:
            s.active = False
        sd._Stream.fail_open = True
        tr.btn_start.click()
        self.assertEqual(tr.state, "idle")
        self.assertEqual(len(self.warnings()), 1)

    def test_transposition_and_fit_to_range(self):
        win, tr = self.open_training("Мажорное трезвучие")
        base = [n["midi"] for n in tr.timeline]
        tr.shift_spin.setValue(3)
        self.assertEqual([n["midi"] for n in tr.timeline], [m + 3 for m in base])
        tr.shift_spin.setValue(0)
        user = win.get_user()
        tr.fit_to_range()
        center = (min(base) + max(base)) / 2 + tr.shift_spin.value()
        self.assertLessEqual(abs(center - (user["min_note_midi"] + user["max_note_midi"]) / 2), 1)

    def test_pause_note_in_exercise_is_not_scored(self):
        win, tr = self.open_training("Три ноты по четыре доли")      # в упражнении есть паузы
        self.assertTrue(any(n["midi"] is None for n in tr.timeline))
        self.assertTrue(self.run_exercise(win))
        self.assertGreater(win.db.get_sessions(win.user_id)[0]["accuracy_percent"], 80)

    def test_canvas_draws_smooth_curve_while_singing(self):
        win, tr = self.open_training("Мажорное трезвучие")
        tr.btn_start.click()
        for _ in range(300):
            self.clock.t += 0.02
            idx = tr.find_note(tr.pos_beats) if tr.pos_beats >= 0 else -1
            note = tr.timeline[idx] if idx >= 0 else None
            self.mic.feed(midi_to_freq(note["midi"]) if note and note["midi"] is not None else None)
            tr.tick()
            tr.tuner.animate()
        self.assertGreater(len(tr.canvas.points), 20)
        self.assertIsNotNone(tr.canvas.dot)
        tr.canvas.paintEvent(None)
        tr.tuner.paintEvent(None)

    def test_leaving_page_during_exercise_pauses_it(self):
        win, tr = self.open_training()
        tr.btn_start.click()
        win.go_home()
        self.assertEqual(tr.state, "paused")
        self.assertFalse(any(s.active for s in sd.InputStream.instances))   # микрофон закрыт


class TestRange(FlowCase):
    def test_range_detection_saves_voice_type(self):
        win = self.make_window()
        win.show_page("range")
        rg = win.pages["range"]
        self.assertTrue(any(s.active for s in sd.InputStream.instances))     # здесь микрофон слушает сразу
        self.assertFalse(win.music.wanted)                                   # и музыка выключена
        rg.btn.click()                                                       # «Начать»
        self.assertEqual(rg.step, 1)
        self.sing(win, 3.5, 130.81)                                          # C3
        self.assertEqual(rg.step, 2)
        self.assertIn("C3", rg.result.text())
        self.sing(win, 0.6, None)
        self.sing(win, 3.5, 440.0)                                           # A4
        self.assertEqual(rg.step, 3)
        user = win.get_user()
        self.assertEqual((user["min_note_midi"], user["max_note_midi"]), (48, 69))
        self.assertEqual(user["voice_type"], "Тенор")
        self.assertIn("Тенор", rg.result.text())
        self.assertIn("C3 / До 3", rg.result.text())

    def test_short_dropout_does_not_reset_hold(self):
        win = self.make_window()
        win.show_page("range")
        rg = win.pages["range"]
        rg.btn.click()
        self.sing(win, 1.0, 196.0)
        self.sing(win, 0.2, None)                                            # вдох
        self.sing(win, 1.0, 196.0)
        self.assertGreater(rg.progress.value(), 400)                         # полоса не обнулилась
        self.sing(win, 1.5, 196.0)
        self.assertEqual(rg.step, 2)

    def test_progress_fills_smoothly(self):
        win = self.make_window()
        win.show_page("range")
        rg = win.pages["range"]
        rg.btn.click()
        values = []
        for _ in range(110):
            self.sing(win, 0.02, 220.0)
            values.append(rg.progress.value())
        steps = [b - a for a, b in zip(values, values[1:]) if b >= a]
        self.assertTrue(max(steps) < 120, max(steps))                        # без резких скачков
        self.assertTrue(values[-1] > values[20])

    def test_high_note_below_low_is_rejected(self):
        win = self.make_window()
        win.show_page("range")
        rg = win.pages["range"]
        rg.btn.click()
        self.sing(win, 3.5, 440.0)
        self.assertEqual(rg.step, 2)
        self.sing(win, 0.6, None)
        self.sing(win, 3.5, 220.0)                                           # ниже, чем «нижняя»
        self.assertEqual(rg.step, 2)
        self.assertTrue(any("выше нижней" in m[2] for m in QMessageBox.log))

    def test_start_without_microphone_warns(self):
        win = self.make_window()
        win.show_page("range")
        for s in sd.InputStream.instances:
            s.active = False
        sd._Stream.fail_open = True
        win.pages["range"].btn.click()
        self.assertEqual(win.pages["range"].step, 0)
        self.assertEqual(len(self.warnings()), 1)

    def test_leaving_range_closes_microphone_and_music_returns(self):
        win = self.make_window()
        win.show_page("range")
        win.go_home()
        self.assertFalse(any(s.active for s in sd.InputStream.instances))
        self.clock.t += 3.0
        win.update_music()
        self.assertTrue(win.music.wanted)


class TestSettings(FlowCase):
    def settings_page(self):
        win = self.make_window()
        win.show_page("settings")
        return win, win.pages["settings"]

    def find_button(self, page, text):
        def walk(w):
            for c in w._children:
                yield c
                yield from walk(c)
        return next(b for b in walk(page) if getattr(b, "_text", None) == text)

    def test_microphone_is_off_until_button_pressed(self):
        win, st = self.settings_page()
        self.assertFalse(st.testing)
        self.assertFalse(win.audio.input_ok())
        self.assertEqual(st.level.value(), 0)
        self.assertIn("Нажмите", st.level_label.text())
        self.assertEqual(st.in_combo.count(), 3)                    # «по умолчанию» + 2 микрофона
        self.assertEqual(st.out_combo.count(), 2)
        self.clock.t += 3
        win.update_music()
        self.assertTrue(win.music.wanted)                           # без проверки музыка на странице играет

    def test_check_button_shows_level_and_mutes_music(self):
        win, st = self.settings_page()
        st.btn_test.click()
        self.assertTrue(st.testing)
        self.assertTrue(win.audio.input_ok())
        self.assertEqual(st.btn_test._text, "■  Остановить проверку")
        self.assertFalse(win.music.wanted)                          # во время проверки музыки нет
        levels = []
        for _ in range(30):
            self.clock.t += 0.05
            self.mic.feed(220.0, amp=0.3)
            st.timer.timeout.emit()
            levels.append(st.level.value())
        self.assertGreater(levels[-1], 40)
        self.assertIn("выше порога", st.level_label.text())
        for _ in range(30):
            self.mic.feed(None)
            st.timer.timeout.emit()
        self.assertLess(st.level.value(), levels[-1])               # индикатор плавно опускается
        st.btn_test.click()                                         # остановить
        self.assertFalse(st.testing)
        self.assertFalse(win.audio.input_ok())
        self.assertEqual(st.level.value(), 0)
        self.assertEqual(st.btn_test._text, "🎙  Проверить микрофон")

    def test_gate_slider_changes_threshold_live(self):
        win, st = self.settings_page()
        st.gate_slider.setValue(-25)
        self.assertEqual(win.audio.noise_gate_db, -25.0)
        self.assertEqual(st.gate_label.text(), "-25 дБ")

    def test_check_with_broken_device_warns(self):
        win, st = self.settings_page()
        sd._Stream.fail_open = True
        st.btn_test.click()
        self.assertFalse(st.testing)
        self.assertEqual(len(self.warnings()), 1)

    def test_apply_saves_profile_and_keeps_mic_closed(self):
        win, st = self.settings_page()
        st.in_combo.setCurrentIndex(st.in_combo.findData("Микрофон B"))
        st.buf_combo.setCurrentIndex(st.buf_combo.findData(256))
        st.gate_slider.setValue(-30)
        self.find_button(st, "Применить и сохранить").click()
        prof = win.db.get_audio_profile(win.user_id)
        self.assertEqual((prof["input_device"], prof["buffer_size"], prof["noise_gate_db"]), ("Микрофон B", 256, -30))
        self.assertFalse(win.audio.input_ok())
        self.assertEqual(win.audio.block_size, 256)
        self.assertEqual(QMessageBox.log[-1][0], "information")
        win.go_home()
        win.show_page("settings")                                   # значения подхватываются из профиля
        self.assertEqual(st.in_combo.currentData(), "Микрофон B")
        self.assertEqual(st.gate_slider.value(), -30)

    def test_apply_while_testing_keeps_testing(self):
        win, st = self.settings_page()
        st.btn_test.click()
        self.find_button(st, "Применить и сохранить").click()
        self.assertTrue(st.testing)
        self.assertTrue(win.audio.input_ok())

    def test_unsaved_choice_is_reverted_on_leave(self):
        win, st = self.settings_page()
        st.in_combo.setCurrentIndex(st.in_combo.findData("Микрофон B"))
        st.btn_test.click()
        self.assertNotEqual(win.audio.input_device, None)
        win.go_home()
        self.assertIsNone(win.audio.input_device)                   # профиль не сохраняли - вернулись к умолчанию
        self.assertFalse(win.audio.input_ok())

    def test_leaving_while_testing_stops_it(self):
        win, st = self.settings_page()
        st.btn_test.click()
        win.go_home()
        self.assertFalse(st.testing)
        self.assertFalse(win.audio.input_ok())

    def test_apply_without_profile_asks_to_create(self):
        win = self.make_window(with_user=False)
        win.show_page("settings")
        QMessageBox.answers.append(_EnumVal("No"))
        QInputDialog.next = ("Нина", True)
        self.find_button(win.pages["settings"], "Применить и сохранить").click()
        self.assertEqual(win.get_user()["username"], "Нина")


class TestProfileCatalogStats(FlowCase):
    def test_profile_shows_data_and_changes_photo_and_name(self):
        win = self.make_window()
        win.db.save_session(win.user_id, 1, 0, 80, 88.0, 9.0, 30, [])
        win.show_page("profile")
        pr = win.pages["profile"]
        self.assertEqual(pr.name_label.text(), "Ирина")
        self.assertIn("C3 / До 3", pr.range_label.text())
        self.assertEqual(pr.st_count.text(), "1")
        self.assertEqual(pr.st_best.text(), "88.0%")
        self.assertEqual(pr.cat_layout.count(), 8)                   # 4 категории: подпись + полоса
        self.assertEqual(pr.top_layout.count(), 2)
        # фото
        photo = os.path.join(self.tmp, "me.png")
        with open(photo, "wb") as f:
            f.write(b"x")
        QFileDialog.open_path = photo
        pr.change_photo()
        self.assertIsNotNone(widgets.avatar_path(win.user_id))
        # имя
        QInputDialog.next = ("Ирина Петрова", True)
        pr.rename()
        self.assertEqual(win.get_user()["username"], "Ирина Петрова")
        self.assertEqual(pr.name_label.text(), "Ирина Петрова")
        QInputDialog.next = ("   ", True)                           # пустое имя не принимается
        pr.rename()
        self.assertEqual(win.get_user()["username"], "Ирина Петрова")

    def test_profile_with_empty_history(self):
        win = self.make_window()
        win.show_page("profile")
        pr = win.pages["profile"]
        self.assertEqual(pr.st_count.text(), "-")
        self.assertEqual(pr.top_layout.count(), 2)

    def test_catalog_filters_and_start(self):
        win = self.make_window()
        win.show_page("catalog")
        cat = win.pages["catalog"].tabs.widget(0)
        self.assertEqual(cat.table.rowCount(), 15)
        cat.cat_combo.setCurrentIndex(cat.cat_combo.findData(2))
        self.assertEqual(cat.table.rowCount(), 4)
        cat.cat_combo.setCurrentIndex(0)
        cat.diff_combo.setCurrentIndex(cat.diff_combo.findData(3))
        self.assertEqual(cat.table.rowCount(), 4)
        cat.diff_combo.setCurrentIndex(0)
        cat.voice_combo.setCurrentIndex(cat.voice_combo.findData("Низкие голоса"))
        self.assertEqual(cat.table.rowCount(), 1)
        cat.voice_combo.setCurrentIndex(0)
        cat.search.setText("ТРЕЗВУЧИЕ")
        self.assertEqual(cat.table.rowCount(), 2)
        self.assertIn("/", cat.table.item(0, 5).text())              # тональность по-русски через «/»
        cat.start_selected()                                         # ничего не выбрано
        self.assertEqual(win.current_page, "catalog")
        cat.table.selectRow(1)
        cat.start_selected()
        self.assertEqual(win.current_page, "training")
        self.assertEqual(win.pages["training"].exercise["title"], "Минорное трезвучие")

    def test_catalog_shows_best_result(self):
        win = self.make_window()
        win.db.save_session(win.user_id, 1, 0, 80, 91.0, 5.0, 20, [])
        win.show_page("catalog")
        cat = win.pages["catalog"].tabs.widget(0)
        self.assertEqual(cat.table.item(0, 6).text(), "91%")

    def test_import_export_json(self):
        win = self.make_window()
        win.show_page("catalog")
        cat = win.pages["catalog"].tabs.widget(0)
        out = os.path.join(self.tmp, "ex.json")
        QFileDialog.save_path = out
        cat.export_json()
        with open(out, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)), 15)
        QFileDialog.open_path = out
        cat.import_json()
        self.assertEqual(cat.table.rowCount(), 30)
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w") as f:
            f.write("{не json")
        QFileDialog.open_path = bad
        cat.import_json()
        self.assertEqual(len(self.warnings()), 1)
        self.assertEqual(cat.table.rowCount(), 30)

    def test_stats_after_training(self):
        win = self.make_window()
        win.start_exercise(self.exercise_id(win, "Мажорное трезвучие"))
        self.run_exercise(win, offset_cents=-20)
        win.show_page("stats")
        st = win.pages["stats"]
        self.assertEqual(st.table.rowCount(), 1)
        self.assertEqual(len(st.chart.values), 1)
        self.assertIn("Занятий: 1", st.summary.text())
        st.chart.paintEvent(None)
        # ещё несколько занятий -> проблемные ноты
        for _ in range(2):
            win.start_exercise(self.exercise_id(win, "Мажорное трезвучие"))
            self.run_exercise(win, offset_cents=-20)
        win.show_page("stats")
        self.assertIn("занижаете", st.problems.text())
        self.assertIn("/", st.problems.text())                       # названия нот по-русски

    def test_home_music_controls(self):
        win = self.make_window()
        home = win.pages["home"]
        home.btn_music.click()
        self.assertFalse(win.music.enabled)
        self.assertEqual(QSettings.store["music_enabled"], False)
        self.assertIn("Выкл", home.btn_music._text)
        for _ in range(20):
            win.music._step()
        self.assertEqual(win.music.current, 0.0)
        home.btn_music.click()
        home.music_slider.setValue(55)
        self.assertAlmostEqual(win.music.volume, 0.55)
        self.assertAlmostEqual(QSettings.store["music_volume"], 0.55)


# ======================================================================
class KaraokeCase(FlowCase):
    def open_karaoke(self):
        win = self.make_window()
        win.show_page("catalog")
        ex = win.pages["catalog"]
        ex.tabs.setCurrentIndex(1)
        return win, ex, ex.karaoke

    def fake_file(self, name, data=b"fake media"):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def add_via_dialog(self, kt, path, title="", lyrics=None, accept=True, clear_title=False):
        def hook(dlg):
            QFileDialog.open_path = path
            if path:
                dlg.pick_audio()
            if clear_title:
                dlg.title_edit.setText("")             # пользователь стёр название - возьмётся из LRC
            if title:
                dlg.title_edit.setText(title)
            if lyrics is not None and dlg.text_check.isVisible():
                dlg.text_check.setChecked(True)
                dlg.lyrics_edit.setPlainText(lyrics)
            if accept:
                dlg.check_and_accept()
        QDialog.hooks["AddSongDialog"] = hook
        kt.add_song()

    @staticmethod
    def sync_hook(dlg):
        dlg.toggle_play()
        for _ in dlg.texts:
            dlg.player.advance(2500)
            dlg.mark()
        dlg.accept()

    def select_song(self, kt, song_id):
        item = next(i for i in kt.song_list.items if i.data(fake_qt.Qt.UserRole) == song_id)
        kt.song_list.setCurrentItem(item)


class TestKaraokeAudio(KaraokeCase):
    def test_tab_shows_demo_songs_and_loads_first(self):
        win, ex, kt = self.open_karaoke()
        self.assertEqual(kt.song_list.count(), 2)
        self.assertEqual(kt.song_id, "demo_twinkle")
        self.assertEqual(len(kt.view.lines), 6)
        self.assertEqual(kt.screen.currentIndex(), 0)
        self.assertTrue(kt.controls_box.isVisible())
        self.assertFalse(kt.btn_sync.isEnabled())                      # встроенные песни не размечаем
        self.assertFalse(kt.btn_delete.isEnabled())
        self.assertEqual(kt.total_label._text, "2:00")

    def test_play_updates_lyrics_slider_and_silences_music(self):
        win, ex, kt = self.open_karaoke()
        self.clock.t += 5
        win.update_music()
        self.assertTrue(win.music.wanted)
        kt.btn_play.click()
        self.assertTrue(kt.is_playing())
        self.assertFalse(win.music.wanted)                             # караоке заиграло - музыка сразу тихо
        self.assertEqual(kt.btn_play._text, "⏸ Пауза")
        kt.player.advance(7000)
        self.clock.t += 0.02
        kt.timer.timeout.emit()
        self.assertEqual(kt.time_label._text, "0:07")
        self.assertEqual(kt.slider.value(), 7000)
        self.assertGreater(kt.view.pos, 6.9)
        first = kt.view.lines[0]
        self.assertTrue(first.start < kt.view.pos)
        kt.btn_play.click()                                            # пауза
        self.assertFalse(kt.is_playing())
        self.assertEqual(kt.btn_play._text, "▶ Играть")
        self.clock.t += 3
        win.update_music()
        self.assertTrue(win.music.wanted)                              # на паузе в окне музыка возвращается

    def test_lyrics_view_paints_everywhere_and_picks_lines(self):
        win, ex, kt = self.open_karaoke()
        view = kt.view
        for pos in (0, 3, 5.4, 6.5, 9, 10.7, 14, 30, 60, 100):
            view.set_position(pos)
            view.paintEvent(None)
        view.set_position(0)
        self.assertEqual(view._top_index(), 0)
        view.set_position(view.lines[2].start + 0.1)
        self.assertEqual(view._top_index(), 2)
        view.set_position(view.lines[2].end + 1.0)
        self.assertEqual(view._top_index(), 3)                         # допетую строку сменяет следующая
        view.set_position(500)
        self.assertEqual(view._top_index(), 5)                         # конец песни - последняя строка
        view.set_song("Без текста", [])
        view.paintEvent(None)

    def test_stop_seek_volume_and_error(self):
        win, ex, kt = self.open_karaoke()
        kt.btn_play.click()
        kt.player.advance(30000)
        kt.btn_play.click()
        kt.slider.sliderMoved.emit(45000)
        self.assertEqual(kt.player.position(), 45000)
        kt.volume.setValue(20)
        self.assertAlmostEqual(kt.audio_out.volume(), 0.2)
        stop = next(b for b in kt.controls_box._children if getattr(b, "_text", "") == "■ Стоп")
        stop.click()
        self.assertEqual(kt.player.position(), 0)
        kt.player.errorOccurred.emit(1, "кодек не найден")
        kt.player.errorOccurred.emit(1, "кодек не найден")
        self.assertEqual(len(self.warnings()), 1)                      # окно ошибки не повторяется

    def test_tuner_checkbox_opens_and_closes_microphone(self):
        win, ex, kt = self.open_karaoke()
        kt.tuner_check.click()
        self.assertTrue(kt.tuner.isVisible())
        self.assertTrue(win.audio.input_ok())
        for _ in range(40):
            self.clock.t += 0.02
            self.mic.feed(196.0)
            kt.timer.timeout.emit()
            kt.tuner.animate()
        self.assertEqual(kt.tuner.note, 55)                            # G3
        kt.tuner_check.click()
        self.assertFalse(win.audio.input_ok())
        self.assertFalse(kt.tuner.isVisible())
        sd._Stream.fail_open = True
        kt.tuner_check.click()
        self.assertFalse(kt.tuner_check.isChecked())                   # не открылся - галочка снимается
        self.assertEqual(len(self.warnings()), 1)

    def test_add_song_with_plain_lyrics_and_manual_sync(self):
        win, ex, kt = self.open_karaoke()
        QDialog.hooks["SyncDialog"] = self.sync_hook
        QMessageBox.answers.append(_EnumVal("Yes"))                    # «разметить сейчас?»
        mp3 = self.fake_file("минусовка.mp3")
        self.add_via_dialog(kt, mp3, lyrics="Первая строка песни\nВторая строка\n\nТретья строка здесь")
        self.assertEqual(kt.song_list.count(), 3)
        data = store.load_song(kt.song_id)
        self.assertEqual(data["title"], "минусовка")                   # название взято из имени файла
        self.assertFalse(data["untimed"])
        times = [l["time"] for l in data["lines"]]
        self.assertEqual(len(times), 3)
        self.assertEqual(times, sorted(times))
        self.assertAlmostEqual(times[0], 2.35, places=2)               # 2.5 с минус поправка на реакцию 0.15
        self.assertEqual(len(kt.view.lines), 3)
        self.assertTrue(kt.btn_sync.isEnabled())
        self.assertTrue(kt.btn_delete.isEnabled())
        self.assertEqual(self.warnings(), [])

    def test_add_song_with_lrc_needs_no_sync_question(self):
        win, ex, kt = self.open_karaoke()
        lrc = "[ti:Моя песня]\n[00:05.00]Раз два три\n[00:10.50]Четыре пять шесть"
        self.add_via_dialog(kt, self.fake_file("a.wav"), lyrics=lrc, clear_title=True)
        self.assertFalse(any(m[0] == "question" for m in QMessageBox.log))
        data = store.load_song(kt.song_id)
        self.assertEqual(data["title"], "Моя песня")
        self.add_via_dialog(kt, self.fake_file("a2.wav"), lyrics=lrc)          # название не стирали
        self.assertEqual(store.load_song(kt.song_id)["title"], "a2")
        self.assertEqual([l["time"] for l in data["lines"]], [5.0, 10.5])
        self.assertEqual(len(kt.view.lines), 2)

    def test_untimed_lyrics_are_spread_over_song(self):
        win, ex, kt = self.open_karaoke()
        QMessageBox.answers.append(_EnumVal("No"))
        self.add_via_dialog(kt, self.fake_file("b.mp3"), title="Без разметки", lyrics="один\nдва\nтри\nчетыре")
        self.assertTrue(store.load_song(kt.song_id)["untimed"])
        self.assertTrue(kt.untimed)
        self.assertEqual(len(kt.view.lines), 4)
        starts = [l.start for l in kt.view.lines]
        self.assertEqual(starts, sorted(starts))
        self.assertGreater(starts[0], 1)
        self.assertLess(starts[-1], 120)

    def test_add_song_without_lyrics_and_without_artist_field(self):
        win, ex, kt = self.open_karaoke()
        dlg_holder = []
        QDialog.hooks["AddSongDialog"] = lambda d: (dlg_holder.append(d), setattr(d, "_result", QDialog.Rejected))
        kt.add_song()
        dlg = dlg_holder[0]
        self.assertFalse(hasattr(dlg, "artist_edit"))                  # поле «Исполнитель» убрано
        self.assertFalse(dlg.text_box.isVisible())                     # текст спрятан, пока не поставят галочку
        self.add_via_dialog(kt, self.fake_file("c.mp3"), title="Только музыка")
        data = store.load_song(kt.song_id)
        self.assertEqual((data["lines"], data["artist"]), ([], ""))
        self.assertEqual(kt.view.lines, [])
        kt.view.paintEvent(None)
        kt.btn_play.click()
        kt.timer.timeout.emit()

    def test_add_without_file_is_refused(self):
        win, ex, kt = self.open_karaoke()
        self.add_via_dialog(kt, "", title="Нет файла")
        self.assertEqual(kt.song_list.count(), 2)
        self.assertTrue(any(m[0] == "information" for m in QMessageBox.log))

    def test_drag_and_drop_files(self):
        win, ex, kt = self.open_karaoke()
        a, b, c = self.fake_file("песня1.mp3"), self.fake_file("клип.mp4"), self.fake_file("заметки.txt")
        enter = Event(urls=[a])
        kt.dragEnterEvent(enter)
        self.assertTrue(enter.accepted)
        no = Event(urls=[c])
        kt.dragEnterEvent(no)
        self.assertFalse(no.accepted)
        drop = Event(urls=[a, b, c])
        kt.dropEvent(drop)
        self.assertEqual(kt.song_list.count(), 4)                      # txt проигнорирован
        self.assertTrue(drop.accepted)
        titles = [i.text() for i in kt.song_list.items]
        self.assertTrue(any("клип" in t and "видео" in t for t in titles))

    def test_resync_and_delete_user_song(self):
        win, ex, kt = self.open_karaoke()
        QMessageBox.answers.append(_EnumVal("No"))
        self.add_via_dialog(kt, self.fake_file("d.mp3"), lyrics="а б в\nг д е")
        sid = kt.song_id
        QDialog.hooks["SyncDialog"] = self.sync_hook
        kt.btn_sync.click()
        data = store.load_song(sid)
        self.assertFalse(data["untimed"])
        self.assertEqual(len(data["lines"]), 2)
        self.assertTrue(all("time" in l for l in data["lines"]))
        kt.btn_delete.click()                                          # ответ по умолчанию - «Да»
        self.assertEqual(kt.song_list.count(), 2)
        self.assertIsNone(kt.song_id)
        self.assertFalse(os.path.exists(os.path.join(store.KARAOKE_DIR, sid)))

    def test_leaving_karaoke_pauses_it(self):
        win, ex, kt = self.open_karaoke()
        kt.btn_play.click()
        ex.tabs.setCurrentIndex(0)
        self.assertFalse(kt.is_playing())
        ex.tabs.setCurrentIndex(1)
        kt.btn_play.click()
        win.go_home()
        self.assertFalse(kt.is_playing())
        self.assertFalse(any(s.active for s in sd.InputStream.instances))


class TestKaraokeVideo(KaraokeCase):
    def open_video(self):
        win, ex, kt = self.open_karaoke()
        self.add_via_dialog(kt, self.fake_file("клип.MP4"), title="Мой клип", lyrics="это не должно сохраниться")
        return win, ex, kt

    def test_video_song_uses_youtube_style_player(self):
        win, ex, kt = self.open_video()
        data = store.load_song(kt.song_id)
        self.assertTrue(data["video"])
        self.assertEqual(data["lines"], [])                            # у видео текст не сохраняется
        self.assertEqual(kt.screen.currentIndex(), 1)
        self.assertFalse(kt.controls_box.isVisible())                  # обычные кнопки скрыты
        self.assertEqual(kt.player.playbackState(), QMediaPlayer.PlaybackState.PausedState)  # первый кадр
        self.assertFalse(kt.btn_sync.isEnabled())
        self.assertTrue(kt.btn_delete.isEnabled())
        self.assertTrue(kt.video_panel.isVisible())
        kt.video_panel.paintEvent(None)

    def test_video_controls_work(self):
        win, ex, kt = self.open_video()
        panel = kt.video_panel
        panel.controls.btn_play.click()
        self.assertTrue(kt.is_playing())
        self.assertFalse(win.music.wanted)                             # видео запустили - музыка тихо
        kt.player.advance(5000)
        panel.sync()
        self.assertEqual(panel.controls.time._text, "0:05 / 2:00")
        panel.controls.seek.mousePressEvent(Event(x=400, y=5))         # клик на середине полосы
        self.assertAlmostEqual(kt.player.position(), 60000, delta=3000)
        panel.controls.seek.mouseMoveEvent(Event(x=0, y=5))
        self.assertEqual(kt.player.position(), 0)
        panel.controls.seek.mouseReleaseEvent(Event())
        panel.controls.volume.setValue(30)
        self.assertAlmostEqual(kt.audio_out.volume(), 0.3)
        panel.controls.btn_volume.click()
        self.assertTrue(kt.audio_out.isMuted())
        self.assertEqual(panel.volume_kind(), "muted")
        panel.controls.btn_volume.click()
        self.assertFalse(kt.audio_out.isMuted())
        panel.controls.btn_play.click()
        self.assertFalse(kt.is_playing())
        for btn in (panel.controls.btn_play, panel.controls.btn_volume, panel.controls.btn_full):
            btn.paintEvent(None)
        panel.controls.paintEvent(None)
        panel.controls.seek.paintEvent(None)

    def test_video_keyboard_and_mouse(self):
        win, ex, kt = self.open_video()
        panel = kt.video_panel
        key = lambda name: Event(key=getattr(fake_qt.Qt, name))
        panel.keyPressEvent(key("Key_Space"))
        self.assertTrue(kt.is_playing())
        kt.player.advance(20000)
        panel.keyPressEvent(key("Key_Right"))
        self.assertEqual(kt.player.position(), 25000)
        panel.keyPressEvent(key("Key_Left"))
        panel.keyPressEvent(key("Key_Left"))
        self.assertEqual(kt.player.position(), 15000)
        kt.audio_out.setVolume(0.5)
        panel.keyPressEvent(key("Key_Up"))
        self.assertAlmostEqual(kt.audio_out.volume(), 0.55)
        panel.keyPressEvent(key("Key_Down"))
        panel.keyPressEvent(key("Key_Down"))
        self.assertAlmostEqual(kt.audio_out.volume(), 0.45)
        panel.keyPressEvent(key("Key_M"))
        self.assertTrue(kt.audio_out.isMuted())
        panel.keyPressEvent(key("Key_K"))
        self.assertFalse(kt.is_playing())
        # одиночный клик по картинке - пауза/пуск, а двойной - полный экран
        panel.mouseReleaseEvent(Event())
        panel.click_timer.timeout.emit()
        self.assertTrue(kt.is_playing())
        panel.mouseReleaseEvent(Event())
        panel.mouseDoubleClickEvent(Event())
        self.assertTrue(kt.fs_video.isVisible())                       # двойной клик открыл полный экран
        self.assertTrue(kt.is_playing())                               # и не переключил паузу
        kt.fs_video.hide()
        # панель прячется и снова показывается
        panel.hide_timer.timeout.emit()
        self.assertFalse(panel.controls.isVisible())
        panel.mouseMoveEvent(Event())
        self.assertTrue(panel.controls.isVisible())
        panel.toggle_play()
        panel.hide_timer.timeout.emit()
        self.assertTrue(panel.controls.isVisible())                    # на паузе панель не прячется

    def test_fullscreen_window_takes_over_and_music_stays_off(self):
        win, ex, kt = self.open_video()
        self.clock.t += 5
        win.update_music()
        self.assertTrue(win.music.wanted)                              # видео на паузе в окне - музыка играет
        panel, fs = kt.video_panel, kt.fs_video
        kt.video_sink.videoFrameChanged.emit(FakeFrame())
        self.assertIsNotNone(panel.image)
        self.assertIsNone(fs.image)                                    # в скрытое окно кадры не рисуются
        panel.fullscreen_requested.emit()                              # кнопка «весь экран»
        self.assertTrue(fs.isVisible())
        self.assertTrue(fs.isFullScreen())
        self.assertFalse(panel.rendering)
        self.assertFalse(kt.is_playing())                              # видео на паузе...
        self.assertFalse(win.music.wanted)                             # ...но в полном экране музыки нет
        panel.image = None
        kt.video_sink.videoFrameChanged.emit(FakeFrame())
        self.assertIsNone(panel.image)
        self.assertIsNotNone(fs.image)
        fs.paintEvent(None)
        fs.keyPressEvent(Event(key=fake_qt.Qt.Key_Escape))             # Esc закрывает полный экран
        self.assertFalse(fs.isVisible())
        self.assertTrue(panel.rendering)
        self.clock.t += 3
        win.update_music()
        self.assertTrue(win.music.wanted)                              # вышли из полного экрана - музыка вернулась
        # закрытие окна приложения при открытом полном экране
        panel.fullscreen_requested.emit()
        self.assertTrue(fs.isVisible())
        win.close()
        self.assertFalse(fs.isVisible())

    def test_switching_between_video_and_audio_songs(self):
        win, ex, kt = self.open_video()
        self.select_song(kt, "demo_twinkle")
        self.assertEqual(kt.screen.currentIndex(), 0)
        self.assertTrue(kt.controls_box.isVisible())
        video_id = next(i.data(fake_qt.Qt.UserRole) for i in kt.song_list.items if i.data(fake_qt.Qt.UserRole + 2))
        self.select_song(kt, video_id)
        self.assertEqual(kt.screen.currentIndex(), 1)
        self.assertFalse(kt.controls_box.isVisible())
        self.assertIsNone(kt.video_panel.image)                        # старый кадр сброшен


class TestMusicIntegration(FlowCase):
    def fade(self, win, steps=40):
        for _ in range(steps):
            self.clock.t += 0.05
            win.music._step()

    def test_minimize_pauses_and_restore_resumes(self):
        win = self.make_window()
        self.fade(win)
        self.assertEqual(win.music.player.playbackState(), QMediaPlayer.PlaybackState.PlayingState)
        win._minimized = True
        win.changeEvent(Event("WindowStateChange"))
        self.assertFalse(win.music.wanted)
        self.fade(win, 10)
        self.assertEqual(win.music.player.playbackState(), QMediaPlayer.PlaybackState.PausedState)
        win._minimized = False
        win.changeEvent(Event("WindowStateChange"))
        self.assertTrue(win.music.wanted)                              # развернули - сразу продолжается
        self.fade(win)
        self.assertEqual(win.music.player.playbackState(), QMediaPlayer.PlaybackState.PlayingState)
        self.assertGreater(win.music.out.volume(), 0.25)

    def test_minimized_with_exercise_running_stays_quiet_after_restore(self):
        win = self.make_window()
        win.start_exercise(self.exercise_id(win, "Длинная нота"))
        win.pages["training"].btn_start.click()
        win._minimized = True
        win.changeEvent(Event("WindowStateChange"))
        win._minimized = False
        win.changeEvent(Event("WindowStateChange"))
        self.assertFalse(win.music.wanted)

    def test_music_comes_back_after_exercise_with_delay(self):
        win = self.make_window()
        win.start_exercise(self.exercise_id(win, "Длинная нота"))
        tr = win.pages["training"]
        tr.btn_start.click()
        tr.btn_stop.click()
        self.assertFalse(win.music.wanted)                             # сразу после стопа ещё тихо
        self.clock.t += 1.0
        win.music_timer.timeout.emit()
        self.assertFalse(win.music.wanted)
        self.clock.t += 2.0
        win.music_timer.timeout.emit()
        self.assertTrue(win.music.wanted)

    def test_navigation_reacts_immediately(self):
        win = self.make_window()
        self.clock.t += 5
        win.update_music()
        self.assertTrue(win.music.wanted)
        win.show_page("range")
        self.assertFalse(win.music.wanted)
        win.go_home()
        self.clock.t += 3
        win.update_music()
        self.assertTrue(win.music.wanted)
        win.show_page("settings")                                      # без проверки микрофона - музыка играет
        self.assertTrue(win.music.wanted)

    def test_fade_out_is_fast_and_fade_in_is_smooth(self):
        win = self.make_window()
        self.fade(win)
        top = win.music.current
        win.music.set_wanted(False)
        steps_down = 0
        while win.music.current > 0 and steps_down < 100:
            win.music._step()
            steps_down += 1
        self.assertLessEqual(steps_down, 7)                            # ~0.3 с
        win.music.set_wanted(True)
        steps_up = 0
        while win.music.current < top and steps_up < 200:
            win.music._step()
            steps_up += 1
        self.assertGreaterEqual(steps_up, 20)                          # ~1 с и больше

    def test_music_disabled_stays_silent(self):
        win = self.make_window()
        win.music.set_enabled(False)
        self.fade(win)
        self.assertEqual(win.music.out.volume(), 0.0)

    def test_missing_music_file_is_harmless(self):
        import background_music
        music = background_music.BackgroundMusic(QSettings(), path="/нет/такого.mp3")
        self.assertFalse(music.available)
        music._step()
        music.stop()


class TestBackgroundNotes(AppCase):
    def test_notes_fly_from_bottom_left_to_top_right(self):
        win = self.make_window()
        bg = win.centralWidget()
        self.assertGreaterEqual(len(bg.sprites), 6)
        self.assertEqual(len(bg.notes), bg.NOTE_COUNT)
        sizes = {round(n["size"]) for n in bg.notes}
        self.assertGreater(len(sizes), 6)                              # размеры разные
        before = [n["t"] for n in bg.notes]
        self.clock.t += 0.5
        bg.advance()
        after = [n["t"] for n in bg.notes]
        self.assertTrue(all(a > b for a, b in zip(after, before)))     # все движутся вперёд
        for _ in range(30):                                            # долетевшие стартуют заново
            self.clock.t += 5
            bg.advance()
            self.clock.t += 0
        self.assertTrue(all(0 <= n["t"] < 1 for n in bg.notes))
        bg.paintEvent(None)

    def test_animation_stops_when_minimized(self):
        win = self.make_window()
        bg = win.centralWidget()
        t0 = [n["t"] for n in bg.notes]
        win._minimized = True
        self.clock.t += 0.1
        bg.advance()
        self.assertEqual([n["t"] for n in bg.notes], t0)


class TestAudioService(AppCase):
    def audio(self):
        from audio_service import AudioService
        return AudioService()

    def test_devices_listed(self):
        ins, outs = self.audio().list_devices()
        self.assertEqual(ins, ["Микрофон A", "Микрофон B"])
        self.assertEqual(outs, ["Динамики"])

    def test_pitch_level_and_gate(self):
        a = self.audio()
        self.assertTrue(a.start_input())
        self.assertTrue(a.input_ok())
        mic = Mic()
        for _ in range(5):
            mic.feed(220.0, amp=0.3)
        self.assertAlmostEqual(a.read_pitch(), 220.0, delta=1.0)
        self.assertGreater(a.get_level_db(), -30)
        a.noise_gate_db = -5.0                                         # порог выше громкости - тишина
        self.assertIsNone(a.read_pitch())
        a.noise_gate_db = -40.0
        for _ in range(5):
            mic.feed(None)
        self.assertIsNone(a.read_pitch())
        a.stop_input()
        self.assertFalse(a.input_ok())

    def test_open_failure_returns_false(self):
        a = self.audio()
        sd._Stream.fail_open = True
        self.assertFalse(a.start_input())
        self.assertFalse(a.start_output())
        self.assertFalse(a.input_ok())

    def test_output_tone_and_click(self):
        a = self.audio()
        self.assertTrue(a.start_output())
        self.assertTrue(a.output_ok())
        stream = sd.OutputStream.instances[-1]
        a.tone_freq = 440.0
        for _ in range(5):
            out = np.zeros((512, 1), np.float32)
            stream.callback(out, 512, None, None)
        self.assertGreater(np.abs(out).max(), 0.1)                     # слышен опорный тон
        a.tone_freq = 0.0
        for _ in range(8):
            out = np.zeros((512, 1), np.float32)
            stream.callback(out, 512, None, None)
        self.assertLess(np.abs(out).max(), 0.01)                       # и плавно затихает
        a.click()
        out = np.zeros((512, 1), np.float32)
        stream.callback(out, 512, None, None)
        self.assertGreater(np.abs(out[:100]).max(), 0.1)               # щелчок метронома
        a.stop_all()
        self.assertFalse(a.output_ok())

    def test_configure_finds_devices_by_name(self):
        a = self.audio()
        a.configure("Микрофон B", "Динамики", 256, -33)
        self.assertEqual((a.input_device, a.output_device, a.block_size, a.noise_gate_db), (2, 1, 256, -33.0))
        a.configure(None, "нет такого", 512, -40)
        self.assertEqual((a.input_device, a.output_device), (None, None))


# ======================================================================
class TestAllExercisesAndSongs(FlowCase):
    def test_every_seed_exercise_runs_to_the_end(self):
        win = self.make_window()
        titles = [r["title"] for r in win.db.get_exercises()]
        self.assertEqual(len(titles), 15)
        for title in titles:
            win.start_exercise(self.exercise_id(win, title))
            tr = win.pages["training"]
            self.assertTrue(self.run_exercise(win), title)
            self.assertEqual(tr.state, "idle", title)
        sessions = win.db.get_sessions(win.user_id, 100)
        self.assertEqual(len(sessions), 15)
        for s in sessions:
            self.assertGreater(s["accuracy_percent"], 75, s["title"])
        self.assertEqual(self.warnings(), [])

    def test_demo_songs_fit_their_backing_tracks(self):
        import wave
        win = self.make_window()
        for song_id in ("demo_twinkle", "demo_morning"):
            data = store.load_song(song_id)
            with wave.open(data["audio_path"]) as w:
                length = w.getnframes() / w.getframerate()
            lines = store.build_lines(data["lines"])
            self.assertGreater(len(lines), 5)
            self.assertGreater(lines[0].start, 4)                        # есть вступление со счётом
            self.assertLess(lines[-1].end, length)                       # текст кончается раньше музыки
            for a, b in zip(lines, lines[1:]):
                self.assertLessEqual(a.end, b.start + 1e-6)              # строки не наезжают друг на друга
            for line in lines:
                self.assertEqual(line.text, "".join(w.text for w in line.words))
                self.assertTrue(all(w.t0 < w.t1 for w in line.words))


class TestEdgeCases(FlowCase):
    def test_every_page_works_without_a_profile(self):
        win = self.make_window(with_user=False)
        for name in win.pages:
            win.show_page(name)
            win.screens[name].paintEvent(None)
        win.show_page("catalog")
        win.pages["catalog"].tabs.setCurrentIndex(1)
        self.assertEqual(self.warnings(), [])
        # кнопки, которым нужен профиль, предлагают его создать
        QMessageBox.answers.extend([_EnumVal("No")] * 5)
        QInputDialog.next = ("", True)                                 # пустое имя - профиль не создаётся
        win.show_page("training")
        win.pages["training"].btn_start.click()                        # нет упражнения
        win.show_page("range")
        win.pages["range"].btn.click()
        self.assertIsNone(win.user_id)

    def test_training_page_without_exercise(self):
        win = self.make_window()
        win.show_page("training")
        tr = win.pages["training"]
        self.assertIsNone(tr.exercise)
        self.assertFalse(win.mascot.shown)
        self.assertFalse(tr.mascot_space.isVisible())
        tr.btn_start.click()
        self.assertEqual(tr.state, "idle")
        self.assertTrue(any("выберите упражнение" in m[2] for m in QMessageBox.log))
        tr.fit_to_range()                                              # не падает без упражнения
        tr.canvas.paintEvent(None)

    def test_restart_remembers_profile_settings_and_music(self):
        win = self.make_window()
        QInputDialog.next = ("Второй", True)
        QMessageBox.answers.append(_EnumVal("No"))
        win.create_user_dialog()
        win.db.save_audio_profile(win.user_id, "Микрофон B", None, 44100, 256, -33)
        win.music.set_volume(0.6)
        win.music.set_enabled(False)
        win.close()
        win2 = main_window.MainWindow()
        win2.show()
        self.assertEqual(win2.get_user()["username"], "Второй")        # открылся последний профиль
        self.assertEqual(win2.audio.input_device, 2)                   # и его настройки звука
        self.assertEqual(win2.audio.noise_gate_db, -33.0)
        self.assertAlmostEqual(win2.music.volume, 0.6)
        self.assertFalse(win2.music.enabled)
        win2.show_page("catalog")
        self.assertEqual(win2.pages["catalog"].tabs.widget(0).table.rowCount(), 15)   # демо-данные не дублируются
        win2.close()

    def test_missing_media_file_gives_message_not_crash(self):
        win = self.make_window()
        win.show_page("catalog")
        kt = win.pages["catalog"].karaoke
        win.pages["catalog"].tabs.setCurrentIndex(1)
        src = os.path.join(self.tmp, "x.mp3")
        with open(src, "wb") as f:
            f.write(b"x")
        sid = store.add_song("Пропадёт", "", src, [], False)
        os.remove(os.path.join(store.KARAOKE_DIR, sid, "track.mp3"))
        kt.refresh_list(sid)
        self.select_song(kt, sid)
        self.assertEqual(len(self.warnings()), 1)
        broken = os.path.join(store.KARAOKE_DIR, "user_битая")
        os.makedirs(broken)
        with open(os.path.join(broken, "song.json"), "w") as f:
            f.write("{не json")
        self.assertNotIn("user_битая", [s["id"] for s in store.list_songs()])   # битая папка просто пропускается

    def select_song(self, kt, song_id):
        item = next(i for i in kt.song_list.items if i.data(fake_qt.Qt.UserRole) == song_id)
        kt.song_list.setCurrentItem(item)

    def test_closing_window_in_every_state_is_clean(self):
        for state in ("exercise", "settings_test", "karaoke_fullscreen", "range"):
            win = self.make_window()
            if state == "exercise":
                win.start_exercise(self.exercise_id(win, "Длинная нота"))
                win.pages["training"].btn_start.click()
            elif state == "settings_test":
                win.show_page("settings")
                win.pages["settings"].btn_test.click()
            elif state == "karaoke_fullscreen":
                win.show_page("catalog")
                kt = win.pages["catalog"].karaoke
                win.pages["catalog"].tabs.setCurrentIndex(1)
                kt.fs_video.showFullScreen()
            else:
                win.show_page("range")
            self.assertTrue(win.close(), state)
            self.assertFalse(any(s.active for s in sd.InputStream.instances), state)
            self.assertFalse(win.music.timer.isActive(), state)


class TestMonkey(KaraokeCase):
    """Случайные действия во всём приложении: ищем сбои в необычных сочетаниях."""
    WALK_TYPES = (fake_qt.QAbstractButton, fake_qt.QComboBox, fake_qt.QSlider, fake_qt.QSpinBox,
                  fake_qt.QLineEdit, fake_qt.QListWidget, fake_qt.QTableWidget, fake_qt.QTabWidget)

    def walk(self, w):
        for c in w._children:
            yield c
            yield from self.walk(c)

    def monkey(self, seed, steps):
        import random
        rnd = random.Random(seed)
        win = self.make_window()
        media = [self.fake_file("m1.mp3"), self.fake_file("m2.mp4"), self.fake_file("m3.wav")]
        QDialog.hooks["SyncDialog"] = self.sync_hook

        def add_hook(dlg):
            QFileDialog.open_path = rnd.choice(media)
            dlg.pick_audio()
            if not dlg.is_video and rnd.random() < 0.6:
                dlg.text_check.setChecked(True)
                dlg.lyrics_edit.setPlainText(rnd.choice(["a b c\nd e f", "[00:01.00]раз\n[00:05.00]два", ""]))
            dlg.check_and_accept()
        QDialog.hooks["AddSongDialog"] = add_hook
        pages = list(win.pages)
        for i in range(steps):
            QMessageBox.answers.append(_EnumVal(rnd.choice(["Yes", "No"])))
            QInputDialog.next = (rnd.choice(["Аня", "Борис", " ", "Вера"]), rnd.random() < 0.8)
            action = rnd.random()
            self.clock.t += rnd.choice([0.02, 0.02, 0.05, 0.5, 3.0])
            if action < 0.10:
                win.show_page(rnd.choice(pages))
            elif action < 0.14:
                win.go_home()
            elif action < 0.55:
                widgets_here = [w for w in self.walk(win.screens[win.current_page]) if isinstance(w, self.WALK_TYPES)]
                if widgets_here:
                    w = rnd.choice(widgets_here)
                    if isinstance(w, fake_qt.QAbstractButton):
                        w.click()
                    elif isinstance(w, fake_qt.QComboBox) and w.count():
                        w.choose(rnd.randrange(w.count()))
                    elif isinstance(w, (fake_qt.QSlider, fake_qt.QSpinBox)):
                        w.setValue(rnd.randint(w._lo, w._hi))
                    elif isinstance(w, fake_qt.QLineEdit):
                        w.setText(rnd.choice(["", "три", "ТРЕЗВУЧИЕ"]))
                    elif isinstance(w, fake_qt.QListWidget) and w.count():
                        w.setCurrentRow(rnd.randrange(w.count()))
                    elif isinstance(w, fake_qt.QTableWidget) and w.rowCount():
                        w.selectRow(rnd.randrange(w.rowCount()))
                    elif isinstance(w, fake_qt.QTabWidget):
                        w.setCurrentIndex(rnd.randrange(w.count()))
            elif action < 0.62:
                win.start_exercise(rnd.choice(win.db.get_exercises())["exercise_id"])
            elif action < 0.66:
                win._minimized = not win._minimized
                win.changeEvent(Event("WindowStateChange"))
            elif action < 0.70:
                for s in sd.InputStream.instances:
                    s.active = rnd.random() < 0.5
            else:
                voice = rnd.choice([None, 130.8, 196.0, 261.6, 440.0])
                self.mic.feed(voice)
            # «время идёт»: все включённые таймеры срабатывают
            for t in list(QTimer.all):
                if t.active:
                    t.timeout.emit()
            win.pages[win.current_page].update()
            QTimer.run_pending()
        win.close()
        return win

    def test_monkey_several_seeds(self):
        for seed in range(6):
            with self.subTest(seed=seed):
                self.monkey(seed, 900)

if __name__ == "__main__":
    unittest.main()
