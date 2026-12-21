"""
Сглаживание высоты тона ТОЛЬКО для отображения (тюнер и линия голоса).
Оценка точности по-прежнему считается по «сырым» значениям YIN, поэтому баллы не меняются.

Что делает PitchSmoother:
  1. медиана последних 5 замеров - убирает одиночные выбросы и «прыжки на октаву»;
  2. экспоненциальное сглаживание - значение плавно ползёт к цели, а не скачет;
  3. «удержание» 0,3 с - короткие пропадания звука (дыхание, согласные) не обрывают линию;
  4. плавное появление и затухание (strength от 0 до 1).
"""
import math
from collections import deque

from yin import freq_to_midi


class PitchSmoother:
    def __init__(self, tau=0.09, hold=0.30, fade=0.35, median_len=5):
        self.tau = tau            # «инертность»: чем больше, тем плавнее и медленнее
        self.hold = hold          # сколько секунд держим значение после пропадания звука
        self.fade = fade          # за сколько секунд значение затухает
        self.history = deque(maxlen=median_len)
        self.target = None        # медиана последних замеров (MIDI)
        self.value = None         # сглаженное значение (дробный MIDI) - его и рисуем
        self.strength = 0.0       # 0 - ничего не показываем, 1 - полностью видно
        self.last_voiced = -1e9
        self.last_time = None

    def feed(self, freq, now):
        """Новый замер от микрофона (freq в Гц или None, если звука нет)."""
        if freq is None:
            return
        self.history.append(freq_to_midi(freq))
        ordered = sorted(self.history)
        self.target = ordered[len(ordered) // 2]
        self.last_voiced = now

    def step(self, now):
        """Один шаг анимации (вызывать часто, ~60 раз в секунду). Возвращает (значение, сила)."""
        dt = 0.0 if self.last_time is None else min(0.1, max(0.0, now - self.last_time))
        self.last_time = now

        if self.target is not None and now - self.last_voiced <= self.hold:
            if self.value is None or self.strength <= 0.01:
                self.value = self.target            # новая нота после тишины появляется сразу на месте
            else:
                self.value += (self.target - self.value) * (1 - math.exp(-dt / self.tau))
            self.strength = min(1.0, self.strength + dt / 0.08)
        else:
            self.strength = max(0.0, self.strength - dt / self.fade)
            if self.strength == 0.0:
                self.value = None
                self.target = None
                self.history.clear()
        return self.value, self.strength

    def reset(self):
        self.history.clear()
        self.target = self.value = None
        self.strength = 0.0
