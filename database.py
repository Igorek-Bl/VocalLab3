"""
Работа с базой данных SQLite (раздел 2.2 и 2.4.4 курсовой работы).
6 таблиц: Users, AudioProfiles, Categories, Exercises, TrainingSessions, SessionNoteMetrics.
"""
import json
import os
import sqlite3

from yin import name_to_midi

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vocallab.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS Users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL,
    voice_type    TEXT NOT NULL DEFAULT 'Не определен',
    min_note_midi INTEGER NOT NULL DEFAULT 48,
    max_note_midi INTEGER NOT NULL DEFAULT 72,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS AudioProfiles (
    audio_profile_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL UNIQUE,
    input_device  TEXT,
    output_device TEXT,
    sample_rate   INTEGER NOT NULL DEFAULT 44100,
    buffer_size   INTEGER NOT NULL DEFAULT 512,
    noise_gate_db REAL NOT NULL DEFAULT -40,
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS Categories (
    category_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS Exercises (
    exercise_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id       INTEGER NOT NULL,
    title             TEXT NOT NULL,
    difficulty_level  INTEGER NOT NULL CHECK (difficulty_level IN (1,2,3)),
    target_voice_type TEXT NOT NULL DEFAULT 'Универсальное',
    default_bpm       INTEGER NOT NULL DEFAULT 90,
    base_key          TEXT NOT NULL DEFAULT 'C4',
    notes_sequence_json TEXT NOT NULL,
    FOREIGN KEY (category_id) REFERENCES Categories(category_id)
);

CREATE TABLE IF NOT EXISTS TrainingSessions (
    session_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             INTEGER NOT NULL,
    exercise_id         INTEGER NOT NULL,
    transposition_shift INTEGER NOT NULL DEFAULT 0,
    actual_bpm          INTEGER NOT NULL,
    accuracy_percent    REAL NOT NULL,
    avg_cents_deviation REAL NOT NULL,
    duration_sec        INTEGER NOT NULL,
    completed_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (exercise_id) REFERENCES Exercises(exercise_id)
);

CREATE TABLE IF NOT EXISTS SessionNoteMetrics (
    metric_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id          INTEGER NOT NULL,
    note_index          INTEGER NOT NULL,
    target_midi         INTEGER NOT NULL,
    avg_cents_deviation REAL NOT NULL,
    accuracy_percent    REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES TrainingSessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_date ON TrainingSessions (user_id, completed_at DESC);
CREATE INDEX IF NOT EXISTS idx_metrics_session ON SessionNoteMetrics (session_id);
"""

# Упражнение: (категория, название, сложность, тип голоса, BPM, базовая нота, ноты)
# Ноты: [смещение в полутонах от базовой ноты, длительность в долях]; None вместо смещения = пауза
SEED_EXERCISES = [
    ("Гаммы", "Пятиступенка вверх-вниз", 1, "Универсальное", 80, "C4",
     [[0, 1], [2, 1], [4, 1], [5, 1], [7, 1], [5, 1], [4, 1], [2, 1], [0, 2]]),
    ("Гаммы", "Мажорная гамма", 2, "Универсальное", 90, "C4",
     [[0, 1], [2, 1], [4, 1], [5, 1], [7, 1], [9, 1], [11, 1], [12, 2]]),
    ("Гаммы", "Натуральный минор", 2, "Универсальное", 90, "A3",
     [[0, 1], [2, 1], [3, 1], [5, 1], [7, 1], [8, 1], [10, 1], [12, 2]]),
    ("Гаммы", "Хроматическая гамма", 3, "Универсальное", 100, "C4",
     [[i, 1] for i in range(0, 8)] + [[7, 1]]),
    ("Арпеджио", "Мажорное трезвучие", 1, "Универсальное", 80, "C4",
     [[0, 1], [4, 1], [7, 1], [4, 1], [0, 2]]),
    ("Арпеджио", "Минорное трезвучие", 2, "Универсальное", 80, "C4",
     [[0, 1], [3, 1], [7, 1], [3, 1], [0, 2]]),
    ("Арпеджио", "Арпеджио с октавой", 2, "Высокие голоса", 90, "C4",
     [[0, 1], [4, 1], [7, 1], [12, 2], [7, 1], [4, 1], [0, 2]]),
    ("Арпеджио", "Доминантсептаккорд", 3, "Универсальное", 90, "C4",
     [[0, 1], [4, 1], [7, 1], [10, 1], [7, 1], [4, 1], [0, 2]]),
    ("Интервалы", "Секунда", 1, "Универсальное", 70, "C4",
     [[0, 2], [2, 2], [0, 2], [2, 2]]),
    ("Интервалы", "Малая терция", 1, "Универсальное", 70, "C4",
     [[0, 2], [3, 2], [0, 2], [3, 2]]),
    ("Интервалы", "Чистая квинта", 2, "Универсальное", 80, "C4",
     [[0, 2], [7, 2], [0, 2], [7, 2]]),
    ("Интервалы", "Октавные скачки", 3, "Низкие голоса", 80, "C3",
     [[0, 2], [12, 2], [0, 2], [12, 2]]),
    ("Удержание ноты", "Длинная нота", 1, "Универсальное", 60, "C4",
     [[0, 8]]),
    ("Удержание ноты", "Три ноты по четыре доли", 2, "Универсальное", 70, "C4",
     [[0, 4], [None, 1], [4, 4], [None, 1], [7, 4]]),
    ("Удержание ноты", "Ровный звук на смене ноты", 3, "Универсальное", 70, "C4",
     [[0, 3], [1, 3], [0, 3], [-1, 3], [0, 3]]),
]


class DatabaseRepository:
    def __init__(self, path=DB_FILE):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._seed()

    def close(self):
        self.conn.close()

    # ---------- Стартовые данные ----------

    def _seed(self):
        count = self.conn.execute("SELECT COUNT(*) FROM Exercises").fetchone()[0]
        if count > 0:
            return
        with self.conn:   # одна транзакция
            for cat, title, level, voice, bpm, key, notes in SEED_EXERCISES:
                cat_id = self._get_or_create_category(cat)
                self.conn.execute(
                    "INSERT INTO Exercises (category_id, title, difficulty_level, target_voice_type,"
                    " default_bpm, base_key, notes_sequence_json) VALUES (?,?,?,?,?,?,?)",
                    (cat_id, title, level, voice, bpm, key, json.dumps(notes)))

    def _get_or_create_category(self, name):
        row = self.conn.execute("SELECT category_id FROM Categories WHERE name = ?", (name,)).fetchone()
        if row:
            return row[0]
        cur = self.conn.execute("INSERT INTO Categories (name) VALUES (?)", (name,))
        return cur.lastrowid

    # ---------- Пользователи ----------

    def get_users(self):
        return self.conn.execute("SELECT * FROM Users ORDER BY username").fetchall()

    def get_user(self, user_id):
        return self.conn.execute("SELECT * FROM Users WHERE user_id = ?", (user_id,)).fetchone()

    def add_user(self, username):
        with self.conn:
            cur = self.conn.execute("INSERT INTO Users (username) VALUES (?)", (username,))
        return cur.lastrowid

    def rename_user(self, user_id, username):
        with self.conn:
            self.conn.execute("UPDATE Users SET username = ? WHERE user_id = ?", (username, user_id))

    def update_user_range(self, user_id, min_midi, max_midi, voice_type):
        with self.conn:
            self.conn.execute(
                "UPDATE Users SET min_note_midi=?, max_note_midi=?, voice_type=? WHERE user_id=?",
                (min_midi, max_midi, voice_type, user_id))

    # ---------- Настройки аудио ----------

    def get_audio_profile(self, user_id):
        return self.conn.execute(
            "SELECT * FROM AudioProfiles WHERE user_id = ?", (user_id,)).fetchone()

    def save_audio_profile(self, user_id, input_dev, output_dev, sample_rate, buffer_size, gate_db):
        with self.conn:
            self.conn.execute(
                "INSERT INTO AudioProfiles (user_id, input_device, output_device, sample_rate,"
                " buffer_size, noise_gate_db) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(user_id) DO UPDATE SET input_device=excluded.input_device,"
                " output_device=excluded.output_device, sample_rate=excluded.sample_rate,"
                " buffer_size=excluded.buffer_size, noise_gate_db=excluded.noise_gate_db",
                (user_id, input_dev, output_dev, sample_rate, buffer_size, gate_db))

    # ---------- Упражнения ----------

    def get_categories(self):
        return self.conn.execute("SELECT * FROM Categories ORDER BY category_id").fetchall()

    def get_exercises(self, category_id=None, difficulty=None, voice_type=None, search=""):
        sql = ("SELECT e.*, c.name AS category_name FROM Exercises e"
               " JOIN Categories c ON c.category_id = e.category_id WHERE 1=1")
        params = []
        if category_id:
            sql += " AND e.category_id = ?"
            params.append(category_id)
        if difficulty:
            sql += " AND e.difficulty_level = ?"
            params.append(difficulty)
        if voice_type:
            sql += " AND e.target_voice_type = ?"
            params.append(voice_type)
        # LOWER() в SQLite не умеет кириллицу, поэтому поиск по названию делаем в Python
        sql += " ORDER BY e.category_id, e.difficulty_level, e.title"
        rows = self.conn.execute(sql, params).fetchall()
        if search:
            s = search.strip().lower()
            rows = [r for r in rows if s in r["title"].lower()]
        return rows

    def get_exercise(self, exercise_id):
        return self.conn.execute(
            "SELECT e.*, c.name AS category_name FROM Exercises e"
            " JOIN Categories c ON c.category_id = e.category_id WHERE e.exercise_id = ?",
            (exercise_id,)).fetchone()

    def get_voice_types(self):
        rows = self.conn.execute("SELECT DISTINCT target_voice_type FROM Exercises").fetchall()
        return [r[0] for r in rows]

    def get_best_results(self, user_id):
        """{exercise_id: лучшая точность} для пользователя."""
        rows = self.conn.execute(
            "SELECT exercise_id, MAX(accuracy_percent) AS best FROM TrainingSessions"
            " WHERE user_id = ? GROUP BY exercise_id", (user_id,)).fetchall()
        return {r["exercise_id"]: r["best"] for r in rows}

    # ---------- Импорт / экспорт упражнений (JSON) ----------

    def export_exercises(self, path):
        data = []
        for r in self.get_exercises():
            data.append({
                "category": r["category_name"], "title": r["title"],
                "difficulty": r["difficulty_level"], "voice_type": r["target_voice_type"],
                "bpm": r["default_bpm"], "base_key": r["base_key"],
                "notes": json.loads(r["notes_sequence_json"]),
            })
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return len(data)

    def import_exercises(self, path):
        """Читает JSON, проверяет каждую запись и добавляет корректные.
        Возвращает (сколько добавлено, список ошибок)."""
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError("В файле должен быть список упражнений")

        added, errors = 0, []
        with self.conn:
            for i, item in enumerate(data, start=1):
                err = self._check_exercise(item)
                if err:
                    errors.append("Запись %d: %s" % (i, err))
                    continue
                cat_id = self._get_or_create_category(item["category"].strip())
                self.conn.execute(
                    "INSERT INTO Exercises (category_id, title, difficulty_level, target_voice_type,"
                    " default_bpm, base_key, notes_sequence_json) VALUES (?,?,?,?,?,?,?)",
                    (cat_id, item["title"].strip(), item["difficulty"],
                     item.get("voice_type", "Универсальное"), item["bpm"],
                     item["base_key"], json.dumps(item["notes"])))
                added += 1
        return added, errors

    @staticmethod
    def _check_exercise(item):
        if not isinstance(item, dict):
            return "это не объект"
        for key in ("category", "title", "difficulty", "bpm", "base_key", "notes"):
            if key not in item:
                return "нет поля " + key
        if not isinstance(item["title"], str) or not item["title"].strip():
            return "пустое название"
        if not isinstance(item["category"], str) or not item["category"].strip():
            return "пустая категория"
        if item["difficulty"] not in (1, 2, 3):
            return "сложность должна быть 1, 2 или 3"
        if not isinstance(item["bpm"], int) or not 40 <= item["bpm"] <= 180:
            return "темп должен быть от 40 до 180"
        try:
            name_to_midi(item["base_key"])
        except (ValueError, AttributeError):
            return "неверная базовая нота"
        notes = item["notes"]
        if not isinstance(notes, list) or not notes:
            return "список нот пуст"
        for n in notes:
            if not (isinstance(n, list) and len(n) == 2):
                return "нота должна быть вида [смещение, доли]"
            offset, beats = n
            if offset is not None and not isinstance(offset, int):
                return "смещение ноты должно быть целым числом или null"
            if not isinstance(beats, (int, float)) or not 0 < beats <= 16:
                return "длительность ноты должна быть от 0 до 16 долей"
        return None

    # ---------- Сессии ----------

    def save_session(self, user_id, exercise_id, shift, bpm, accuracy, avg_cents, duration, per_note):
        """Сохраняет сессию и понотные метрики одной транзакцией."""
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO TrainingSessions (user_id, exercise_id, transposition_shift, actual_bpm,"
                " accuracy_percent, avg_cents_deviation, duration_sec) VALUES (?,?,?,?,?,?,?)",
                (user_id, exercise_id, shift, bpm, accuracy, avg_cents, int(duration)))
            session_id = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO SessionNoteMetrics (session_id, note_index, target_midi,"
                " avg_cents_deviation, accuracy_percent) VALUES (?,?,?,?,?)",
                [(session_id, n["note_index"], n["target_midi"], n["avg_cents"], n["accuracy"])
                 for n in per_note])
        return session_id

    def get_sessions(self, user_id, limit=100):
        return self.conn.execute(
            "SELECT s.*, e.title, datetime(s.completed_at, 'localtime') AS local_time FROM TrainingSessions s"
            " JOIN Exercises e ON e.exercise_id = s.exercise_id"
            " WHERE s.user_id = ? ORDER BY s.completed_at DESC, s.session_id DESC LIMIT ?",
            (user_id, limit)).fetchall()

    def get_problem_notes(self, user_id, limit=5):
        """Ноты с самым большим средним отклонением (со знаком) по всей истории."""
        return self.conn.execute(
            "SELECT m.target_midi AS midi, AVG(m.avg_cents_deviation) AS avg_cents, COUNT(*) AS cnt"
            " FROM SessionNoteMetrics m JOIN TrainingSessions s ON s.session_id = m.session_id"
            " WHERE s.user_id = ? GROUP BY m.target_midi HAVING cnt >= 2"
            " ORDER BY ABS(AVG(m.avg_cents_deviation)) DESC LIMIT ?",
            (user_id, limit)).fetchall()

    # ---------- Данные для страницы профиля ----------

    def get_category_stats(self, user_id):
        """Средняя точность ученика по каждой категории (0, если занятий не было)."""
        return self.conn.execute(
            "SELECT c.name AS name, COALESCE(AVG(s.accuracy_percent), 0) AS avg_acc,"
            " COUNT(s.session_id) AS cnt FROM Categories c"
            " LEFT JOIN Exercises e ON e.category_id = c.category_id"
            " LEFT JOIN TrainingSessions s ON s.exercise_id = e.exercise_id AND s.user_id = ?"
            " GROUP BY c.category_id ORDER BY c.category_id", (user_id,)).fetchall()

    def get_top_exercises(self, user_id, limit=5):
        """Упражнения с лучшим результатом ученика."""
        return self.conn.execute(
            "SELECT e.title AS title, MAX(s.accuracy_percent) AS best FROM TrainingSessions s"
            " JOIN Exercises e ON e.exercise_id = s.exercise_id WHERE s.user_id = ?"
            " GROUP BY e.exercise_id ORDER BY best DESC LIMIT ?", (user_id, limit)).fetchall()
