"""
Оценка точности интонирования (раздел 2.4.2 курсовой работы).
  отклонение до ±15 центов  -> вес 1.0
  от 16 до 35 центов        -> вес 0.5
  больше 35 центов          -> вес 0.0
Первые 120 мс после смены ноты и паузы в расчёт не входят.
"""
from yin import cents_from_target, note_label

SKIP_AFTER_NOTE_CHANGE = 0.12   # секунд


def weight_by_cents(cents):
    c = abs(cents)
    if c <= 15:
        return 1.0
    if c <= 35:
        return 0.5
    return 0.0


def color_by_cents(cents):
    """Цвет подсказки: зелёный / жёлтый / красный."""
    c = abs(cents)
    if c <= 15:
        return "#3ddc84"
    if c <= 35:
        return "#ffd24a"
    return "#ff5252"


def smooth_color_by_cents(cents):
    """Цвет подсказки с плавным переходом (зелёный -> жёлтый -> красный). Возвращает (r, g, b)."""
    stops = [(0, (61, 220, 132)), (15, (61, 220, 132)), (30, (255, 210, 74)), (45, (255, 82, 82))]
    c = min(abs(cents), 45)
    for (c0, col0), (c1, col1) in zip(stops, stops[1:]):
        if c <= c1:
            t = (c - c0) / (c1 - c0)
            return tuple(int(a + (b - a) * t) for a, b in zip(col0, col1))
    return stops[-1][1]


class SessionEvaluator:
    def __init__(self):
        # note_index -> {"midi": ..., "weights": [...], "cents": [...]}
        self.notes = {}
        self.last_cents = None      # отклонение последнего замера (None - звука нет)
        self.last_index = None      # номер ноты последнего учтённого замера

    def add_measure(self, note_index, target_midi, time_in_note, freq):
        """Один замер. freq = None, если звука нет (тишина или шум)."""
        if time_in_note < SKIP_AFTER_NOTE_CHANGE:
            return None
        rec = self.notes.setdefault(
            note_index, {"midi": target_midi, "weights": [], "cents": []})
        self.last_index = note_index
        if freq is None:
            rec["weights"].append(0.0)      # ученик молчит - ноту не взял
            self.last_cents = None
            return None
        cents = cents_from_target(freq, target_midi)
        rec["weights"].append(weight_by_cents(cents))
        rec["cents"].append(cents)
        self.last_cents = cents
        return cents

    # ----- «живая» оценка прямо во время пения -----
    def live_accuracy(self):
        """Общий процент попадания на данный момент (None, пока не было ни одного замера)."""
        total = count = 0
        for rec in self.notes.values():
            total += sum(rec["weights"])
            count += len(rec["weights"])
        return total / count * 100 if count else None

    def note_accuracy(self, note_index):
        """Процент попадания в одну ноту на данный момент (None, если замеров ещё нет)."""
        rec = self.notes.get(note_index)
        if not rec or not rec["weights"]:
            return None
        return sum(rec["weights"]) / len(rec["weights"]) * 100

    def live_status(self, note_index):
        """Текст и цвет для подсказки: попал / занижаешь / завышаешь / молчишь."""
        if self.last_index != note_index:
            return "Ловите ноту…", "#ffffff"
        c = self.last_cents
        if c is None:
            return "Нет звука - пойте!", "#ff5252"
        color = color_by_cents(c)
        if abs(c) <= 15:
            return "Попали в ноту!", color
        if abs(c) <= 35:
            return ("Чуть ниже" if c < 0 else "Чуть выше"), color
        return ("Ниже ноты" if c < 0 else "Выше ноты"), color

    def results(self):
        """Итоги: общий процент, среднее отклонение и данные по каждой ноте."""
        all_w, all_c, per_note = [], [], []
        for idx in sorted(self.notes):
            rec = self.notes[idx]
            if not rec["weights"]:
                continue
            all_w += rec["weights"]
            all_c += rec["cents"]
            per_note.append({
                "note_index": idx,
                "target_midi": rec["midi"],
                "note_name": note_label(rec["midi"]),
                "accuracy": sum(rec["weights"]) / len(rec["weights"]) * 100,
                # со знаком: минус - занижает, плюс - завышает
                "avg_cents": sum(rec["cents"]) / len(rec["cents"]) if rec["cents"] else 0.0,
            })
        accuracy = sum(all_w) / len(all_w) * 100 if all_w else 0.0
        avg_abs = sum(abs(c) for c in all_c) / len(all_c) if all_c else 0.0
        return {"accuracy": accuracy, "avg_cents": avg_abs, "per_note": per_note}
