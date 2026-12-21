"""
Хранилище караоке-песен и разбор текстов (без интерфейса, чтобы можно было тестировать).

Каждая песня - отдельная папка в karaoke/:
    karaoke/<id>/song.json    название, исполнитель, строки текста с временем
    karaoke/<id>/track.mp3    минусовка (копия выбранного файла)

Формат строки в song.json:
    {"time": 12.5, "text": "Строка", "words": [[12.5, 13.1, "Стро"], [13.1, 14.0, "ка"]]}
"words" необязательны: если их нет, время слов считается автоматически по длине.
"""
import json
import os
import re
import shutil
import uuid

KARAOKE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "karaoke")

AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v")


def is_video(path):
    return os.path.splitext(path)[1].lower() in VIDEO_EXTS


LINE_TAG = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")        # [мм:сс.хх] - время строки
WORD_TAG = re.compile(r"<(\d+):(\d+(?:\.\d+)?)>")          # <мм:сс.хх> - время слова (расширенный LRC)
META_TAG = re.compile(r"^\[([a-zA-Z]+):(.*)\]\s*$")        # [ti:Название], [ar:Исполнитель]


def _seconds(minutes, seconds):
    return int(minutes) * 60 + float(seconds)


# ---------------------------------------------------------------------
#  Разбор текста песни
# ---------------------------------------------------------------------
def read_text_file(path):
    """Читает текстовый файл в UTF-8 или Windows-1251."""
    with open(path, "rb") as f:
        data = f.read()
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _parse_enhanced(body, line_start):
    """'<00:12.00>Ку <00:12.50>кла <00:13.00>' -> [[12.0, 12.5, 'Ку '], [12.5, 13.0, 'кла']]"""
    parts = WORD_TAG.split(body)            # [текст до метки, мин, сек, текст, мин, сек, текст, ...]
    stamps = []
    if parts[0].strip():
        stamps.append((line_start, parts[0]))
    for i in range(1, len(parts), 3):
        stamps.append((_seconds(parts[i], parts[i + 1]), parts[i + 2]))
    words = []
    for i, (t, text) in enumerate(stamps):
        if not text.strip():
            continue
        if i + 1 < len(stamps):
            t_end = stamps[i + 1][0]
        else:
            t_end = t + max(0.3, 0.2 * len(text.strip()))
        words.append([t, max(t_end, t + 0.05), text])
    if words:
        words[-1][2] = words[-1][2].rstrip()
    return words


def parse_lyrics(text):
    """Понимает LRC (с метками времени) и обычный текст (одна строка = одна строка песни).
    Возвращает {"title", "artist", "lines": [...], "timed": True/False}."""
    meta = {}
    lines = []
    timed = False
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        m = META_TAG.match(raw)
        if m:
            meta[m.group(1).lower()] = m.group(2).strip()
            continue

        times, pos = [], 0
        while True:                              # метки времени в начале строки
            t = LINE_TAG.match(raw, pos)
            if not t:
                break
            times.append(_seconds(t.group(1), t.group(2)))
            pos = t.end()
        body = raw[pos:].strip()

        if times:
            timed = True
            words = None
            if WORD_TAG.search(body):
                words = _parse_enhanced(body, times[0])
                body = "".join(w[2] for w in words).strip()
            for t_start in times:
                item = {"time": t_start, "text": body}
                if words and len(times) == 1:
                    item["words"] = words
                lines.append(item)
        else:
            lines.append({"text": body})

    if timed:                                     # в размеченном тексте строки без времени не нужны
        lines = [l for l in lines if "time" in l and l["text"]]
    return {"title": meta.get("ti", ""), "artist": meta.get("ar", ""), "lines": lines, "timed": timed}


# ---------------------------------------------------------------------
#  Тайминг слов
# ---------------------------------------------------------------------
class Word:
    def __init__(self, t0, t1, text):
        self.t0, self.t1, self.text = t0, t1, text


class Line:
    def __init__(self, start, words):
        self.start = start
        self.words = words
        self.end = words[-1].t1
        self.text = "".join(w.text for w in words)


def build_lines(raw_lines):
    """Список словарей из song.json -> список Line с временем каждого слова."""
    items = sorted((r for r in raw_lines if r.get("time") is not None), key=lambda r: r["time"])
    lines = []
    for i, r in enumerate(items):
        start = r["time"]
        next_start = items[i + 1]["time"] if i + 1 < len(items) else None

        if r.get("words"):
            words = [Word(w[0], w[1], w[2]) for w in r["words"] if w[2].strip()]
        else:
            tokens = [t.strip() + " " for t in re.findall(r"\S+\s*", r["text"])]
            if not tokens:
                continue
            tokens[-1] = tokens[-1].rstrip()
            # время на строку: ~0.2 с на букву, но не дольше, чем до следующей строки
            duration = 0.2 * sum(len(t.strip()) for t in tokens) + 0.5
            if next_start is not None:
                duration = min(duration, max(0.4, next_start - start - 0.05))
            weights = [len(t.strip()) + 1 for t in tokens]
            total = float(sum(weights))
            words, t = [], start
            for token, wt in zip(tokens, weights):
                t_end = t + duration * wt / total
                words.append(Word(t, t_end, token))
                t = t_end
        if words:
            lines.append(Line(start, words))
    return lines


def spread_evenly(raw_lines, duration_sec):
    """Для текста без разметки: равномерно раскладываем строки по длине песни."""
    n = len(raw_lines)
    if n == 0 or duration_sec <= 0:
        return raw_lines
    margin = min(8.0, duration_sec * 0.06)
    step = (duration_sec - 2 * margin) / n
    return [dict(l, time=round(margin + i * step, 3)) for i, l in enumerate(raw_lines)]


# ---------------------------------------------------------------------
#  Файлы песен
# ---------------------------------------------------------------------
def _song_dir(song_id):
    return os.path.join(KARAOKE_DIR, os.path.basename(song_id))


def _read_json(song_id):
    with open(os.path.join(_song_dir(song_id), "song.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(song_id, data):
    with open(os.path.join(_song_dir(song_id), "song.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def list_songs():
    """Список песен: сначала встроенные, потом пользовательские."""
    songs = []
    if not os.path.isdir(KARAOKE_DIR):
        return songs
    for name in sorted(os.listdir(KARAOKE_DIR)):
        if not os.path.exists(os.path.join(KARAOKE_DIR, name, "song.json")):
            continue
        try:
            data = _read_json(name)
        except (OSError, ValueError):
            continue
        songs.append({"id": name, "title": data.get("title", name), "artist": data.get("artist", ""),
                      "builtin": bool(data.get("builtin")), "video": is_video(data.get("audio", ""))})
    songs.sort(key=lambda s: (not s["builtin"], s["title"].lower()))
    return songs


def load_song(song_id):
    data = _read_json(song_id)
    data["id"] = song_id
    data["audio_path"] = os.path.join(_song_dir(song_id), data["audio"])
    data["video"] = is_video(data["audio"])
    data.setdefault("lines", [])
    return data


def add_song(title, artist, audio_src, raw_lines, timed):
    """Копирует минусовку или видео в папку караоке и записывает song.json. Возвращает id песни."""
    song_id = "user_" + uuid.uuid4().hex[:12]          # уникально, даже если файлы добавлены одновременно
    os.makedirs(_song_dir(song_id))
    audio_name = "track" + os.path.splitext(audio_src)[1].lower()
    shutil.copyfile(audio_src, os.path.join(_song_dir(song_id), audio_name))
    _write_json(song_id, {"title": title, "artist": artist, "audio": audio_name,
                          "builtin": False, "untimed": not timed and bool(raw_lines),
                          "lines": raw_lines})
    return song_id


def set_timing(song_id, times):
    """Записывает время начала для каждой строки (после ручной разметки)."""
    data = _read_json(song_id)
    for line, t in zip(data["lines"], times):
        line["time"] = round(t, 3)
        line.pop("words", None)
    data["untimed"] = False
    _write_json(song_id, data)


def delete_song(song_id):
    """Удаляет только пользовательские песни. True, если удалено."""
    data = _read_json(song_id)
    if data.get("builtin"):
        return False
    shutil.rmtree(_song_dir(song_id))
    return True
