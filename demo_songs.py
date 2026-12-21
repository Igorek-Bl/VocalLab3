"""
Встроенные демо-песни. Минусовки (аккорды + бас + шейкер) синтезируются numpy при первом запуске,
поэтому в проекте нет чужих записей и текстов. Мелодии народные, слова песни про звёздочку - public domain,
слова "Утренней распевки" написаны специально для приложения.
"""
import json
import os
import wave

import numpy as np

import karaoke_store as store

SR = 22050
CHORDS = {"C": (48, [60, 64, 67]), "F": (41, [57, 60, 65]), "G": (43, [55, 59, 62])}   # (бас, аккорд)


def _hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def _add(out, start_sec, sound):
    i = int(start_sec * SR)
    if i >= len(out):
        return
    j = min(len(out), i + len(sound))
    out[i:j] += sound[:j - i]


def _click(freq):
    t = np.arange(int(0.04 * SR)) / SR
    return 0.5 * np.sin(2 * np.pi * freq * t) * np.exp(-t * 110)


def _pad(chord, dur):
    t = np.arange(int((dur + 0.08) * SR)) / SR
    env = np.minimum(1, t / 0.04) * np.minimum(1, np.maximum(0, (dur + 0.08 - t)) / 0.12)
    wave_sum = sum(np.sin(2 * np.pi * _hz(m) * t) + 0.3 * np.sin(4 * np.pi * _hz(m) * t)
                   for m in CHORDS[chord][1])
    return 0.07 * wave_sum * env


def _bass(chord):
    t = np.arange(int(0.7 * SR)) / SR
    f = _hz(CHORDS[chord][0])
    return 0.35 * np.sin(2 * np.pi * f * t) * np.exp(-t * 5) + 0.1 * np.sin(4 * np.pi * f * t) * np.exp(-t * 9)


def _shaker(rng):
    t = np.arange(int(0.06 * SR)) / SR
    return 0.05 * rng.normal(0, 1, len(t)) * np.exp(-t * 60)


def render_backing(plan, bpm, intro_bars, path):
    """plan - список тактов, такт = [(аккорд, доли), ...]. Перед музыкой идёт вступление со счётом."""
    beat = 60.0 / bpm
    music_beats = sum(b for bar in plan for _, b in bar)
    total = (intro_bars * 4 + music_beats) * beat + 2.5
    out = np.zeros(int(total * SR))
    rng = np.random.default_rng(7)

    for k in range(intro_bars * 4):                              # счёт на вступлении
        _add(out, k * beat, _click(1600 if k % 4 == 0 else 1000))

    t_beat = intro_bars * 4
    for bar in plan:
        for chord, beats in bar:
            start = t_beat * beat
            _add(out, start, _pad(chord, beats * beat))
            for b in range(0, int(beats), 2):                    # бас на сильные доли
                _add(out, start + b * beat, _bass(chord))
            for b in range(int(beats)):                          # шейкер между долями
                _add(out, start + (b + 0.5) * beat, _shaker(rng))
            t_beat += beats

    out = out / np.max(np.abs(out)) * 0.7
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((out * 32767).astype(np.int16).tobytes())


def _lyrics(line_defs, bpm, intro_bars):
    """line_defs: список строк, строка = [(текст, доля_начала, доля_конца), ...], 8 долей на строку."""
    beat = 60.0 / bpm
    lines = []
    for k, words in enumerate(line_defs):
        base = intro_bars * 4 + k * 8
        w = [[round((base + b0) * beat, 3), round((base + b1) * beat, 3), text] for text, b0, b1 in words]
        lines.append({"time": w[0][0], "text": "".join(x[2] for x in w), "words": w})
    return lines


# ---------- Twinkle, Twinkle, Little Star ----------
_T1 = [("Twinkle, ", 0, 2), ("twinkle, ", 2, 4), ("little ", 4, 6), ("star,", 6, 8)]
_T2 = [("How ", 0, 1), ("I ", 1, 2), ("wonder ", 2, 4), ("what ", 4, 5), ("you ", 5, 6), ("are!", 6, 8)]
_T3 = [("Up ", 0, 1), ("above ", 1, 3), ("the ", 3, 4), ("world ", 4, 5), ("so ", 5, 6), ("high,", 6, 8)]
_T4 = [("Like ", 0, 1), ("a ", 1, 2), ("diamond ", 2, 4), ("in ", 4, 5), ("the ", 5, 6), ("sky.", 6, 8)]
_A = [[("C", 4)], [("F", 2), ("C", 2)], [("F", 2), ("C", 2)], [("G", 2), ("C", 2)]]
TWINKLE_PLAN = _A + [[("C", 4)], [("C", 2), ("G", 2)], [("C", 4)], [("C", 2), ("G", 2)]] + _A + [[("C", 4)]]

# ---------- Утренняя распевка (мелодия - народная, слова - свои) ----------
_M1 = [("Утро ", 0, 2), ("пришло, ", 2, 4), ("утро ", 4, 6), ("пришло,", 6, 8)]
_M1B = [("Солнце ", 0, 2), ("встаёт, ", 2, 4), ("солнце ", 4, 6), ("встаёт,", 6, 8)]
_M2 = [("Хорошо, ", 0, 4), ("хорошо.", 4, 8)]
_M3 = [("Мы ", 0, .5), ("голос ", .5, 1.5), ("разбудим, ", 1.5, 4),
       ("мы ", 4, 4.5), ("голос ", 4.5, 5.5), ("разбудим,", 5.5, 8)]
_M4 = [("Ля-ля-ля, ", 0, 4), ("ля-ля-ля.", 4, 8)]
_VERSE = [[("C", 4)], [("C", 4)], [("C", 4)], [("G", 2), ("C", 2)],
          [("C", 4)], [("C", 4)], [("C", 4)], [("C", 4)]]
MORNING_PLAN = _VERSE + _VERSE + [[("C", 4)]]

DEMOS = [
    {"id": "demo_twinkle", "title": "Twinkle, Twinkle, Little Star", "artist": "Народная песня (демо)",
     "bpm": 90, "plan": TWINKLE_PLAN, "lines": [_T1, _T2, _T3, _T4, _T1, _T2]},
    {"id": "demo_morning", "title": "Утренняя распевка", "artist": "VocalLab (демо)",
     "bpm": 84, "plan": MORNING_PLAN, "lines": [_M1, _M2, _M3, _M4, _M1B, _M2, _M3, _M4]},
]
INTRO_BARS = 2


def ensure_demo_songs():
    """Создаёт демо-песни, если их ещё нет."""
    for d in DEMOS:
        folder = os.path.join(store.KARAOKE_DIR, d["id"])
        if os.path.exists(os.path.join(folder, "song.json")):
            continue
        os.makedirs(folder, exist_ok=True)
        render_backing(d["plan"], d["bpm"], INTRO_BARS, os.path.join(folder, "track.wav"))
        data = {"title": d["title"], "artist": d["artist"], "audio": "track.wav", "builtin": True,
                "untimed": False, "lines": _lyrics(d["lines"], d["bpm"], INTRO_BARS)}
        with open(os.path.join(folder, "song.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
