"""
Модуль определения высоты тона (алгоритм YIN) и вспомогательные формулы.
Соответствует разделу 1.1 курсовой работы (формулы YIN, MIDI и центы).
"""
import math
import numpy as np

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


# ---------- Перевод частоты / нот ----------

def freq_to_midi(freq):
    """m = 69 + 12 * log2(f / 440)  (дробное значение MIDI)"""
    return 69 + 12 * math.log2(freq / 440.0)


def midi_to_freq(midi):
    """f = 440 * 2 ^ ((m - 69) / 12)"""
    return 440.0 * 2 ** ((midi - 69) / 12)


def midi_to_name(midi):
    """60 -> 'C4'"""
    midi = int(round(midi))
    return NOTE_NAMES[midi % 12] + str(midi // 12 - 1)


NOTE_NAMES_RU = ["До", "До-диез", "Ре", "Ре-диез", "Ми", "Фа", "Фа-диез",
                 "Соль", "Соль-диез", "Ля", "Ля-диез", "Си"]


def note_label(midi):
    """Название ноты для экрана: латиницей и по-русски через «/».  63 -> 'D#4 / Ре-диез 4'."""
    midi = int(round(midi))
    return "%s / %s %d" % (midi_to_name(midi), NOTE_NAMES_RU[midi % 12], midi // 12 - 1)


def name_to_midi(name):
    """'C4' -> 60, 'F#3' -> 54. Бросает ValueError, если запись неверная."""
    name = name.strip().upper()
    if len(name) < 2:
        raise ValueError("Неверное название ноты: " + name)
    if len(name) >= 3 and name[1] == "#":
        letter, octave = name[:2], name[2:]
    else:
        letter, octave = name[0], name[1:]
    if letter not in NOTE_NAMES:
        raise ValueError("Неверное название ноты: " + name)
    return NOTE_NAMES.index(letter) + (int(octave) + 1) * 12


def cents_from_midi(midi, target_midi):
    """Отклонение в центах между дробной нотой и эталоном: dc = (m - m_target) * 100.
    Берём ближайшую октаву, чтобы мужчина и женщина могли петь одно и то же
    упражнение каждый в своей октаве (упрощение для учебного проекта)."""
    diff = midi - target_midi                        # в полутонах
    diff = (diff + 6) % 12 - 6                       # свернули в диапазон [-6; +6)
    return diff * 100


def cents_from_target(freq, target_midi):
    """То же самое, но по частоте в Гц."""
    return cents_from_midi(freq_to_midi(freq), target_midi)


# ---------- Алгоритм YIN ----------

def _difference_function(x, w, tau_max):
    """d_t(tau) = sum_{j=1..W} (x_j - x_{j+tau})^2.
    Раскрываем квадрат: энергия окна + энергия сдвинутого окна - 2 * корреляция.
    Корреляцию считаем через быстрое преобразование Фурье (FFT), так быстрее цикла."""
    x = x.astype(np.float64)
    size = 1
    while size < len(x) + w:
        size *= 2
    fa = np.fft.rfft(x[:w], size)
    fx = np.fft.rfft(x, size)
    corr = np.fft.irfft(np.conj(fa) * fx)[:tau_max]

    energy = np.concatenate(([0.0], np.cumsum(x ** 2)))
    e0 = energy[w]                                   # энергия x[0:W]
    shifted = energy[w:w + tau_max] - energy[0:tau_max]   # энергия x[tau : tau+W]
    return e0 + shifted - 2 * corr


def detect_pitch(frame, sample_rate, fmin=65.0, fmax=1100.0, threshold=0.15):
    """Возвращает частоту основного тона (Гц) или None, если тон не найден.
    frame - массив отсчётов длиной N (у нас 2048), окно анализа W = N // 2."""
    n = len(frame)
    w = n // 2
    tau_min = max(2, int(sample_rate / fmax))
    tau_max = min(int(sample_rate / fmin) + 1, w)

    d = _difference_function(frame, w, tau_max)

    # Кумулятивно нормированная разностная функция d'(tau)
    cmnd = np.ones(tau_max)
    running = np.cumsum(d[1:])
    cmnd[1:] = d[1:] * np.arange(1, tau_max) / np.maximum(running, 1e-12)

    # Первый минимум ниже порога
    tau = None
    t = tau_min
    while t < tau_max - 1:
        if cmnd[t] < threshold:
            while t + 1 < tau_max - 1 and cmnd[t + 1] < cmnd[t]:
                t += 1
            tau = t
            break
        t += 1

    if tau is None:
        # Порог не пройден: берём глобальный минимум, но только если он достаточно глубокий
        t = int(np.argmin(cmnd[tau_min:tau_max - 1])) + tau_min
        if cmnd[t] > 0.35:
            return None
        tau = t

    # Параболическая интерполяция вокруг минимума
    a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]
    denom = a - 2 * b + c
    shift = 0.0 if denom == 0 else 0.5 * (a - c) / denom
    return sample_rate / (tau + shift)


def voice_type_by_range(low_midi, high_midi):
    """Примерное определение типа голоса по середине диапазона."""
    mid = (low_midi + high_midi) / 2
    if mid < 54.5:
        return "Бас"
    if mid < 58.5:
        return "Баритон"
    if mid < 62.5:
        return "Тенор"
    if mid < 67:
        return "Альт"
    if mid < 70.5:
        return "Меццо-сопрано"
    return "Сопрано"
