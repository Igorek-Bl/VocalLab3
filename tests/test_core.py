"""Модульные тесты (запуск из папки проекта:  python -m unittest discover -v tests)."""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import DatabaseRepository
from evaluation import SessionEvaluator, weight_by_cents
import karaoke_store as store
import demo_songs
from smoothing import PitchSmoother
from music_rules import music_blocked
from evaluation import smooth_color_by_cents
from yin import detect_pitch, midi_to_freq, name_to_midi, midi_to_name, cents_from_target, note_label

SR = 44100


def make_voice(freq, noise=0.01):
    """Тестовый сигнал: основной тон + гармоники + шум."""
    t = np.arange(2048) / SR
    x = sum(a * np.sin(2 * np.pi * freq * k * t) for k, a in [(1, 1), (2, .5), (3, .3), (4, .15)])
    x = x / np.max(np.abs(x)) * 0.3
    return x + np.random.default_rng(0).normal(0, noise, len(t))


class TestYin(unittest.TestCase):
    def test_accuracy_c2_to_c6(self):
        """Допуск из ТЗ: не хуже ±3 цента."""
        for name in ["C2", "A2", "C3", "A3", "C4", "A4", "E5", "C6"]:
            f = midi_to_freq(name_to_midi(name))
            measured = detect_pitch(make_voice(f), SR)
            self.assertIsNotNone(measured, name)
            cents = 1200 * np.log2(measured / f)
            self.assertLess(abs(cents), 3, "%s: %.2f цента" % (name, cents))

    def test_noise_gives_none(self):
        noise = np.random.default_rng(1).normal(0, 0.05, 2048)
        self.assertIsNone(detect_pitch(noise, SR))

    def test_note_names(self):
        self.assertEqual(name_to_midi("C4"), 60)
        self.assertEqual(name_to_midi("A4"), 69)
        self.assertEqual(midi_to_name(54), "F#3")
        with self.assertRaises(ValueError):
            name_to_midi("H4")

    def test_russian_note_names(self):
        self.assertEqual(note_label(60), "C4 / До 4")
        self.assertEqual(note_label(63), "D#4 / Ре-диез 4")
        self.assertEqual(note_label(76), "E5 / Ми 5")
        self.assertEqual(note_label(69), "A4 / Ля 4")
        self.assertEqual(note_label(71), "B4 / Си 4")

    def test_cents_octave_folding(self):
        self.assertAlmostEqual(cents_from_target(440, 69), 0, places=3)
        self.assertAlmostEqual(cents_from_target(880, 69), 0, places=3)   # октавой выше - тоже верно
        self.assertAlmostEqual(cents_from_target(midi_to_freq(69.2), 69), 20, places=3)


class TestMusicRules(unittest.TestCase):
    def blocked(self, page, training="idle", playing=False, fullscreen=False, mic=False, minimized=False):
        return music_blocked(page, training, playing, fullscreen, mic, minimized)

    def test_plays_on_ordinary_screens(self):
        for page in ("home", "profile", "stats", "catalog"):
            self.assertFalse(self.blocked(page), page)
        self.assertFalse(self.blocked("training", "idle"))           # до нажатия «Старт» музыка играет

    def test_silent_during_exercise(self):
        self.assertTrue(self.blocked("training", "running"))        # «Старт» нажат
        self.assertTrue(self.blocked("training", "paused"))         # упражнение на паузе - всё равно тихо

    def test_silent_while_karaoke_plays(self):
        self.assertTrue(self.blocked("catalog", playing=True))      # видео запущено или снято с паузы

    def test_silent_in_fullscreen_even_if_video_paused(self):
        self.assertTrue(self.blocked("catalog", playing=False, fullscreen=True))

    def test_music_returns_when_video_paused_in_window(self):
        self.assertFalse(self.blocked("catalog", playing=False, fullscreen=False))

    def test_silent_while_microphone_is_listening(self):
        self.assertTrue(self.blocked("range"))                      # настройка диапазона
        self.assertFalse(self.blocked("settings"))                  # настройки открыты, проверки нет
        self.assertTrue(self.blocked("settings", mic=True))         # кнопка «Проверить микрофон» нажата

    def test_silent_when_window_minimized(self):
        for page in ("home", "profile", "stats", "catalog", "training"):
            self.assertTrue(self.blocked(page, minimized=True), page)


class TestSmoothing(unittest.TestCase):
    def run_sim(self, silence=None):
        import random
        random.seed(3)
        sm, values = PitchSmoother(), []
        for i in range(240):                              # 4 секунды при 60 кадрах/с
            t = i / 60
            if silence and silence[0] <= i < silence[1]:
                sm.feed(None, t)
            else:
                m = 69 + random.gauss(0, 0.25)             # шум +-25 центов
                if i % 11 == 0:
                    m += 12                                # одиночные «прыжки на октаву», как у YIN
                elif i % 17 == 0:
                    m -= 12
                sm.feed(midi_to_freq(m), t)
            values.append(sm.step(t))
        return values

    def test_outliers_and_noise_are_smoothed(self):
        core = [v for v, s in self.run_sim()[30:] if v is not None]
        self.assertLess(max(core) - min(core), 0.8)       # сырые значения гуляют на 12+ полутонов

    def test_short_dropout_does_not_break_line(self):
        values = self.run_sim(silence=(100, 115))         # провал 0.25 с (меньше удержания 0.3 с)
        self.assertTrue(all(v is not None and s > 0.99 for v, s in values[100:118]))

    def test_fades_out_after_long_silence(self):
        sm = PitchSmoother()
        for i in range(60):
            sm.feed(midi_to_freq(69), i / 60)
            sm.step(i / 60)
        for i in range(60, 200):
            value, strength = sm.step(i / 60)
        self.assertIsNone(value)
        self.assertEqual(strength, 0.0)

    def test_smooth_colors(self):
        self.assertEqual(smooth_color_by_cents(5), smooth_color_by_cents(-10))   # зелёная зона
        self.assertEqual(smooth_color_by_cents(60), (255, 82, 82))
        mid = smooth_color_by_cents(22)
        self.assertTrue(mid[0] > 61 and mid[0] < 255)                            # плавный переход


class TestEvaluation(unittest.TestCase):
    def test_weights(self):
        self.assertEqual(weight_by_cents(10), 1.0)
        self.assertEqual(weight_by_cents(-30), 0.5)
        self.assertEqual(weight_by_cents(50), 0.0)

    def test_perfect_and_silent(self):
        ev = SessionEvaluator()
        for i in range(20):
            ev.add_measure(0, 69, 0.5, 440.0)       # точное попадание
            ev.add_measure(1, 71, 0.5, None)        # тишина
        res = ev.results()
        self.assertAlmostEqual(res["accuracy"], 50.0)
        self.assertEqual(len(res["per_note"]), 2)

    def test_first_120ms_ignored(self):
        ev = SessionEvaluator()
        ev.add_measure(0, 69, 0.05, 300.0)
        self.assertEqual(ev.results()["per_note"], [])

    def test_flat_singer_hint(self):
        ev = SessionEvaluator()
        for _ in range(10):
            ev.add_measure(0, 69, 0.5, midi_to_freq(68.75))   # на 25 центов ниже
        n = ev.results()["per_note"][0]
        self.assertAlmostEqual(n["avg_cents"], -25, places=2)
        self.assertAlmostEqual(n["accuracy"], 50.0)


class TestLiveEvaluation(unittest.TestCase):
    """«Живая» оценка во время пения: процент и подсказка о попадании."""

    def test_no_measures_yet(self):
        ev = SessionEvaluator()
        self.assertIsNone(ev.live_accuracy())
        self.assertIsNone(ev.note_accuracy(0))
        self.assertEqual(ev.live_status(0)[0], "Ловите ноту…")

    def test_hit_and_miss(self):
        ev = SessionEvaluator()
        a4 = midi_to_freq(69)
        ev.add_measure(0, 69, 0.5, a4)                      # в ноту
        self.assertEqual(ev.live_status(0)[0], "Попали в ноту!")
        self.assertAlmostEqual(ev.live_accuracy(), 100.0)
        ev.add_measure(0, 69, 0.6, midi_to_freq(70))        # на полутон выше
        self.assertEqual(ev.live_status(0)[0], "Выше ноты")
        self.assertAlmostEqual(ev.live_accuracy(), 50.0)
        self.assertAlmostEqual(ev.note_accuracy(0), 50.0)

    def test_flat_slightly_and_silence(self):
        ev = SessionEvaluator()
        ev.add_measure(0, 69, 0.5, 440 * 2 ** (-25 / 1200))
        self.assertEqual(ev.live_status(0)[0], "Чуть ниже")
        ev.add_measure(0, 69, 0.6, None)
        self.assertEqual(ev.live_status(0)[0], "Нет звука - пойте!")

    def test_skip_window_keeps_old_note_status(self):
        ev = SessionEvaluator()
        ev.add_measure(0, 69, 0.5, 440.0)
        ev.add_measure(1, 71, 0.05, 440.0)                  # первые 120 мс новой ноты не считаются
        self.assertEqual(ev.live_status(1)[0], "Ловите ноту…")

    def test_live_matches_final_result(self):
        ev = SessionEvaluator()
        for t, f in [(0.2, 440.0), (0.3, 450.0), (0.4, None), (0.5, 440.0)]:
            ev.add_measure(0, 69, t, f)
        self.assertAlmostEqual(ev.live_accuracy(), ev.results()["accuracy"])


class TestDatabase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.db = DatabaseRepository(os.path.join(folder, "test.db"))
        self.addCleanup(self.db.close)

    def test_seed(self):
        self.assertEqual(len(self.db.get_exercises()), 15)
        self.assertEqual(len(self.db.get_categories()), 4)

    def test_filters_and_search(self):
        cat = self.db.get_categories()[1]["category_id"]
        rows = self.db.get_exercises(category_id=cat, difficulty=2)
        self.assertTrue(all(r["difficulty_level"] == 2 for r in rows))
        self.assertEqual(len(self.db.get_exercises(search="ТРЕЗВУЧИЕ")), 2)   # регистр не важен

    def test_session_saved_with_metrics(self):
        uid = self.db.add_user("Тест")
        self.db.save_session(uid, 1, 3, 110, 88.0, 9.5, 30,
                             [{"note_index": 0, "target_midi": 60, "avg_cents": -5, "accuracy": 90}])
        s = self.db.get_sessions(uid)
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0]["transposition_shift"], 3)
        count = self.db.conn.execute("SELECT COUNT(*) FROM SessionNoteMetrics").fetchone()[0]
        self.assertEqual(count, 1)

    def test_cascade_delete(self):
        uid = self.db.add_user("Тест")
        self.db.save_session(uid, 1, 0, 90, 80, 10, 20, [])
        with self.db.conn:
            self.db.conn.execute("DELETE FROM Users WHERE user_id = ?", (uid,))
        self.assertEqual(len(self.db.get_sessions(uid)), 0)

    def test_profile_queries(self):
        uid = self.db.add_user("Ира")
        self.db.save_session(uid, 1, 0, 80, 90.0, 8, 20, [])
        self.db.save_session(uid, 6, 0, 80, 60.0, 20, 20, [])
        cats = {r["name"]: r["avg_acc"] for r in self.db.get_category_stats(uid)}
        self.assertEqual(cats["Гаммы"], 90.0)
        self.assertEqual(cats["Интервалы"], 0)
        self.assertEqual(self.db.get_top_exercises(uid)[0]["best"], 90.0)
        self.db.rename_user(uid, "Ирина")
        self.assertEqual(self.db.get_user(uid)["username"], "Ирина")

    def test_import_validation(self):
        import json
        path = os.path.join(tempfile.mkdtemp(), "ex.json")
        data = [
            {"category": "Новая", "title": "Ок", "difficulty": 1, "bpm": 80, "base_key": "C4", "notes": [[0, 1]]},
            {"category": "Новая", "title": "Плохое", "difficulty": 9, "bpm": 80, "base_key": "C4", "notes": [[0, 1]]},
            {"category": "Новая", "title": "Без нот", "difficulty": 1, "bpm": 80, "base_key": "C4"},
        ]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        added, errors = self.db.import_exercises(path)
        self.assertEqual(added, 1)
        self.assertEqual(len(errors), 2)
        self.assertEqual(len(self.db.get_exercises()), 16)


class TestKaraoke(unittest.TestCase):
    def setUp(self):
        self._old = store.KARAOKE_DIR
        store.KARAOKE_DIR = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, store.KARAOKE_DIR, ignore_errors=True)

    def tearDown(self):
        store.KARAOKE_DIR = self._old

    def test_demo_songs_created(self):
        demo_songs.ensure_demo_songs()
        songs = store.list_songs()
        self.assertEqual(len(songs), 2)
        self.assertTrue(all(s["builtin"] for s in songs))
        data = store.load_song("demo_twinkle")
        self.assertTrue(os.path.getsize(data["audio_path"]) > 100000)
        lines = store.build_lines(data["lines"])
        self.assertEqual(len(lines), 6)
        self.assertTrue(all(l.words[0].t0 < l.end for l in lines))

    def test_parse_plain_text(self):
        p = store.parse_lyrics("Первая строка\n\nВторая строка")
        self.assertFalse(p["timed"])
        self.assertEqual([l["text"] for l in p["lines"]], ["Первая строка", "Вторая строка"])

    def test_parse_lrc(self):
        p = store.parse_lyrics("[ti:Песня]\n[ar:Автор]\n[00:12.50]Первая\n[01:05.00]Вторая")
        self.assertTrue(p["timed"])
        self.assertEqual((p["title"], p["artist"]), ("Песня", "Автор"))
        self.assertEqual([l["time"] for l in p["lines"]], [12.5, 65.0])

    def test_parse_enhanced_lrc(self):
        p = store.parse_lyrics("[00:10.00]<00:10.00>Ку <00:10.50>кла <00:11.00>")
        words = p["lines"][0]["words"]
        self.assertEqual([(w[0], w[1]) for w in words], [(10.0, 10.5), (10.5, 11.0)])
        self.assertEqual(p["lines"][0]["text"], "Ку кла")

    def test_word_timing_fills_gap(self):
        raw = [{"time": 0.0, "text": "раз два три"}, {"time": 2.0, "text": "четыре"}]
        lines = store.build_lines(raw)
        self.assertLessEqual(lines[0].end, 2.0)
        self.assertEqual(len(lines[0].words), 3)
        self.assertEqual(lines[0].text, "раз два три")

    def test_spread_evenly(self):
        raw = store.spread_evenly([{"text": "a"}, {"text": "b"}, {"text": "c"}], 100)
        times = [l["time"] for l in raw]
        self.assertEqual(times, sorted(times))
        self.assertTrue(times[0] > 0 and times[-1] < 100)

    def test_add_and_delete_user_song(self):
        src = os.path.join(tempfile.mkdtemp(), "my_track.mp3")
        open(src, "wb").write(b"fake audio")
        song_id = store.add_song("Моя", "Я", src, [{"text": "строка"}], timed=False)
        songs = store.list_songs()
        self.assertEqual(songs[0]["id"], song_id)
        self.assertTrue(store.load_song(song_id)["untimed"])
        store.set_timing(song_id, [3.5])
        data = store.load_song(song_id)
        self.assertFalse(data["untimed"])
        self.assertEqual(data["lines"][0]["time"], 3.5)
        self.assertTrue(store.delete_song(song_id))
        self.assertEqual(store.list_songs(), [])

    def test_video_song(self):
        src = os.path.join(tempfile.mkdtemp(), "clip.MP4")
        open(src, "wb").write(b"fake video")
        self.assertTrue(store.is_video(src))
        self.assertFalse(store.is_video("track.mp3"))
        song_id = store.add_song("Видео", "", src, [], False)       # без текста и без исполнителя
        song = store.list_songs()[0]
        self.assertTrue(song["video"])
        self.assertTrue(store.load_song(song_id)["video"])
        self.assertFalse(store.load_song(song_id)["untimed"])

    def test_builtin_cannot_be_deleted(self):
        demo_songs.ensure_demo_songs()
        self.assertFalse(store.delete_song("demo_twinkle"))


if __name__ == "__main__":
    unittest.main()
