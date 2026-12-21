"""
Собственные виджеты, нарисованные через QPainter:
  GradientBackground - переливающийся фон "закат" (красный -> синий);
  MascotOverlay - белый мишка в красном шарфе;
  circular_avatar / save_avatar - аватарка профиля;
  PitchCanvas - полотно с движущимися нотами и кривой голоса (раздел 2.3);
  TunerWidget - крупный тюнер: нота, частота, шкала в центах;
  LineChart   - простой график точности по сессиям.
"""
import math
import os
import random
import time

from PySide6.QtCore import (Qt, QRectF, QPointF, QPoint, QTimer, QPropertyAnimation, QEasingCurve,
                            Signal)
from PySide6.QtGui import (QPainter, QColor, QPen, QFont, QFontMetricsF, QBrush, QPixmap, QPainterPath,
                           QLinearGradient)
from PySide6.QtWidgets import QWidget

from evaluation import smooth_color_by_cents
from smoothing import PitchSmoother
from yin import note_label

BG = QColor(16, 18, 26, 205)          # полупрозрачный, чтобы был виден закат
GRID = QColor(255, 255, 255, 30)
TEXT = QColor("#c9ccd3")


class PitchCanvas(QWidget):
    VISIBLE_BEATS = 10          # сколько долей помещается на экран
    LEFT_MARGIN = 118           # место под названия нот (латиницей и по-русски)
    PLAYHEAD_PART = 0.25        # где стоит линия "сейчас" (доля ширины)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(260)
        self.notes = []         # [{"start":, "beats":, "midi": или None}]
        self.now_beat = 0.0
        self.points = []        # [(доля, нота_на_экране, (r, g, b), сила)]
        self.dot = None         # (нота_на_экране, (r, g, b), сила) - кружок на линии "сейчас"
        self.lo, self.hi = 55, 76
        self.active_index = -1

    def set_exercise(self, notes):
        """notes - список {"start", "beats", "midi"} (midi = None для паузы)."""
        self.notes = notes
        self.points = []
        self.dot = None
        self.now_beat = -4.0
        self.active_index = -1
        sung = [n["midi"] for n in notes if n["midi"] is not None]
        if sung:
            self.lo, self.hi = min(sung) - 3, max(sung) + 3
        self.update()

    def set_state(self, now_beat, active_index):
        self.now_beat = now_beat
        self.active_index = active_index
        # старые точки голоса удаляем, чтобы список не рос
        self.points = [p for p in self.points if p[0] > now_beat - self.VISIBLE_BEATS]
        self.update()

    def add_point(self, beat, midi_value, rgb, strength=1.0):
        self.points.append((beat, midi_value, rgb, strength))

    # ----- рисование -----
    def _y(self, midi, top, row_h):
        return top + (self.hi - midi) * row_h + row_h / 2

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), BG)

        w, h = self.width(), self.height()
        top, bottom = 8, h - 8
        rows = self.hi - self.lo + 1
        row_h = (bottom - top) / rows
        left = self.LEFT_MARGIN
        play_x = left + (w - left) * self.PLAYHEAD_PART
        ppb = (w - left) / self.VISIBLE_BEATS            # пикселей на долю

        # сетка и названия нот
        p.setFont(QFont("Segoe UI", 8))
        for m in range(self.lo, self.hi + 1):
            y = self._y(m, top, row_h)
            p.setPen(QPen(GRID, 1))
            p.drawLine(left, int(y), w, int(y))
            p.setPen(TEXT)
            p.drawText(QRectF(0, y - 8, left - 6, 16), Qt.AlignRight | Qt.AlignVCenter, note_label(m))

        # ноты упражнения
        for i, n in enumerate(self.notes):
            if n["midi"] is None:
                continue
            x = play_x + (n["start"] - self.now_beat) * ppb
            width = n["beats"] * ppb - 3
            if x + width < left or x > w:
                continue
            y = self._y(n["midi"], top, row_h)
            rect = QRectF(max(x, left), y - row_h * 0.38, width - max(0, left - x), row_h * 0.76)
            color = QColor("#4f8cff") if i == self.active_index else QColor("#34508a")
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(color))
            p.drawRoundedRect(rect, 5, 5)

        # кривая голоса: ползёт за кружком, цвет плавно меняется от зелёного к красному
        prev = None
        for beat, midi_value, rgb, strength in self.points:
            pt = QPointF(play_x + (beat - self.now_beat) * ppb, self._y(midi_value, top, row_h))
            if pt.x() < left:
                prev = None
                continue
            if prev is not None and (beat - prev[0]) < 0.3:
                p.setPen(QPen(QColor(rgb[0], rgb[1], rgb[2], int(255 * strength)), 6,
                              Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawLine(prev[1], pt)
            prev = (beat, pt)

        # линия "сейчас"
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawLine(int(play_x), top, int(play_x), bottom)

        # кружок - текущий голос (со свечением)
        if self.dot is not None:
            midi_value, rgb, strength = self.dot
            centre = QPointF(play_x, self._y(midi_value, top, row_h))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(rgb[0], rgb[1], rgb[2], int(80 * strength)))
            p.drawEllipse(centre, 17, 17)
            p.setBrush(QColor(rgb[0], rgb[1], rgb[2], int(255 * strength)))
            p.setPen(QPen(QColor(255, 255, 255, int(235 * strength)), 2))
            p.drawEllipse(centre, 9, 9)

        if self.now_beat < 0 and self.notes:       # вступительный отсчёт
            p.setFont(QFont("Segoe UI", 36, QFont.Bold))
            p.setPen(QColor("#ffffff"))
            p.drawText(self.rect(), Qt.AlignCenter, str(int(-self.now_beat) + 1))


class TunerWidget(QWidget):
    """Тюнер: название ноты, частота и шкала в центах.
    Кружок плавно ползёт по шкале, а за ним тянется цветная линия от центра.
    Все значения сглажены (см. smoothing.py), поэтому ничего не мигает и не дёргается."""
    NOTE_SWITCH = 0.62          # во сколько полутонов надо уйти, чтобы название ноты сменилось (гистерезис)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(136)
        self.smoother = PitchSmoother()
        self.note = None            # целая нота, которую показываем
        self.cents = 0.0            # отклонение от неё (может быть чуть больше +-50)
        self.dot = 0.0              # положение кружка в центах (плавно догоняет cents)
        self.strength = 0.0         # прозрачность всей картинки
        self.freq_text = "-- Гц"
        self._text_time = 0.0
        self._last_time = time.perf_counter()
        self._was_strong = False

        self.timer = QTimer(self)   # своя анимация, ~60 кадров в секунду
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.animate)

    # ----- данные -----
    def set_freq(self, freq):
        """Сюда экран присылает сырую частоту (или None, если звука нет)."""
        self.smoother.feed(freq, time.perf_counter())

    def current_midi(self):
        """Сглаженная нота (дробный MIDI) или None, если сейчас никто не поёт."""
        if self.smoother.value is not None and self.smoother.strength > 0.5:
            return self.smoother.value
        return None

    def showEvent(self, event):
        self._last_time = time.perf_counter()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()

    # ----- анимация -----
    def animate(self):
        now = time.perf_counter()
        dt = min(0.1, now - self._last_time)
        self._last_time = now
        value, strength = self.smoother.step(now)

        if value is None:
            self.note = None
            self.strength = strength
            if self._was_strong or strength > 0:
                self.update()
            self._was_strong = strength > 0
            return

        appeared = self.strength <= 0.01
        if self.note is None or abs(value - self.note) > self.NOTE_SWITCH:
            self.note = int(round(value))
        self.cents = (value - self.note) * 100
        target = max(-50.0, min(50.0, self.cents))
        if appeared:
            self.dot = target                                    # новая нота: появляется на месте
        else:
            self.dot += (target - self.dot) * (1 - math.exp(-dt / 0.06))   # плавно догоняет
        self.strength = strength
        self._was_strong = True

        if now - self._text_time > 0.12:                         # цифры обновляем реже, чтобы не мельтешили
            self._text_time = now
            hz = 440.0 * 2 ** ((value - 69) / 12)
            self.freq_text = "%.1f Гц   %+d центов" % (hz, round(self.cents))
        self.update()

    # ----- рисование -----
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), BG)
        w, h = self.width(), self.height()
        a = self.strength
        active = self.note is not None and a > 0.01
        rgb = smooth_color_by_cents(self.cents) if active else (102, 107, 119)

        # название ноты ("D#5 / Ре-диез 5"): подбираем размер шрифта, чтобы поместилось
        note_w = w * 0.58
        text = note_label(self.note) if active else "--"
        font = QFont("Segoe UI", 32, QFont.Bold)
        while font.pointSize() > 12 and QFontMetricsF(font).horizontalAdvance(text) > note_w - 10:
            font.setPointSize(font.pointSize() - 2)
        p.setFont(font)
        p.setPen(QColor(rgb[0], rgb[1], rgb[2], int(120 + 135 * a)) if active else QColor(*rgb))
        p.drawText(QRectF(10, 2, note_w, h * 0.5), Qt.AlignLeft | Qt.AlignVCenter, text)

        p.setFont(QFont("Segoe UI", 13))
        p.setPen(QColor(201, 204, 211, int(80 + 175 * a)))
        p.drawText(QRectF(note_w, 2, w - note_w - 12, h * 0.5), Qt.AlignRight | Qt.AlignVCenter,
                   self.freq_text if active else "-- Гц")

        # шкала -50 ... +50 центов
        x0, x1 = 30, w - 30
        xc, half, y = (x0 + x1) / 2, (x1 - x0) / 2, h * 0.70
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 40))
        p.drawRoundedRect(QRectF(x0, y - 3, x1 - x0, 6), 3, 3)
        zone = half * 15 / 50                                    # зелёная зона +-15 центов
        p.setBrush(QColor(61, 220, 132, 60))
        p.drawRoundedRect(QRectF(xc - zone, y - 3, zone * 2, 6), 3, 3)

        p.setFont(QFont("Segoe UI", 8))
        for c in (-50, -25, 0, 25, 50):
            x = xc + c / 50 * half
            p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            p.drawLine(QPointF(x, y + 8), QPointF(x, y + 12))
            p.setPen(QColor(201, 204, 211, 150))
            p.drawText(QRectF(x - 20, y + 13, 40, 14), Qt.AlignCenter, "0" if c == 0 else "%+d" % c)
        p.setPen(QPen(QColor(255, 255, 255, 210), 2))
        p.drawLine(QPointF(xc, y - 11), QPointF(xc, y + 11))

        if active:
            xd = xc + self.dot / 50 * half
            # линия от центра до кружка: у центра зелёная, у кружка цвета точности
            if abs(xd - xc) > 1:
                g = QLinearGradient(xc, 0, xd, 0)
                g.setColorAt(0, QColor(61, 220, 132, int(210 * a)))
                g.setColorAt(1, QColor(rgb[0], rgb[1], rgb[2], int(255 * a)))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(g))
                p.drawRoundedRect(QRectF(min(xc, xd), y - 3.5, abs(xd - xc), 7), 3.5, 3.5)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(rgb[0], rgb[1], rgb[2], int(75 * a)))        # свечение
            p.drawEllipse(QPointF(xd, y), 17, 17)
            p.setBrush(QColor(rgb[0], rgb[1], rgb[2], int(255 * a)))       # кружок
            p.setPen(QPen(QColor(255, 255, 255, int(235 * a)), 2))
            p.drawEllipse(QPointF(xd, y), 9, 9)


class LineChart(QWidget):
    """График точности (0-100 %) по последним сессиям."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(200)
        self.values = []

    def set_values(self, values):
        self.values = values
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), BG)
        w, h = self.width(), self.height()
        left, right, top, bottom = 44, 16, 16, 24
        pw, ph = w - left - right, h - top - bottom

        p.setFont(QFont("Segoe UI", 8))
        for v in (0, 25, 50, 75, 100):
            y = top + ph - ph * v / 100
            p.setPen(QPen(GRID, 1))
            p.drawLine(left, int(y), w - right, int(y))
            p.setPen(TEXT)
            p.drawText(QRectF(0, y - 8, left - 6, 16), Qt.AlignRight | Qt.AlignVCenter, "%d%%" % v)

        if not self.values:
            p.setPen(TEXT)
            p.drawText(self.rect(), Qt.AlignCenter, "Пока нет данных - пройдите хотя бы одно упражнение")
            return

        n = len(self.values)
        pts = []
        for i, v in enumerate(self.values):
            x = left + (pw * i / (n - 1) if n > 1 else pw / 2)
            pts.append(QPointF(x, top + ph - ph * v / 100))
        p.setPen(QPen(QColor("#4f8cff"), 3))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a, b)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3ddc84"))
        for pt in pts:
            p.drawEllipse(pt, 5, 5)
        p.setPen(TEXT)
        p.drawText(QRectF(left, h - bottom + 4, pw, 16), Qt.AlignCenter, "Сессии (от старых к новым)")


# =====================================================================
#  Переливающийся фон "закат"
# =====================================================================
SUNSET = [(200, 40, 55), (232, 96, 60), (176, 50, 122), (80, 58, 176), (34, 100, 205)]


def sunset_color(pos, dim=0.78):
    """Цвет заката в точке pos (0..1): красный -> оранжевый -> фиолетовый -> синий и обратно.
    dim слегка затемняет цвет, чтобы белый текст хорошо читался."""
    pos %= 1.0
    x = pos * 2 if pos < 0.5 else (1 - pos) * 2         # "туда-обратно"
    f = x * (len(SUNSET) - 1)
    i = min(int(f), len(SUNSET) - 2)
    t = f - i
    t = t * t * (3 - 2 * t)                               # сглаживание
    a, b = SUNSET[i], SUNSET[i + 1]
    return QColor(*[int((a[k] + (b[k] - a[k]) * t) * dim) for k in range(3)])


NOTES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "notes")


def load_note_sprites():
    """Картинки нот из assets/notes (белые силуэты с прозрачностью)."""
    sprites = []
    if os.path.isdir(NOTES_DIR):
        for name in sorted(os.listdir(NOTES_DIR)):
            if name.lower().endswith(".png"):
                pix = QPixmap(os.path.join(NOTES_DIR, name))
                if not pix.isNull():
                    sprites.append(pix)
    return sprites


class GradientBackground(QWidget):
    """Центральный виджет окна: переливающийся градиент "закат" и летящие ноты разного размера.
    Ноты стартуют у левого нижнего угла и летят к правому верхнему, плавно появляясь и исчезая."""
    NOTE_COUNT = 16

    def __init__(self):
        super().__init__()
        self.phase = 0.0
        self.sprites = load_note_sprites()
        # t - где нота на пути (0 - левый нижний угол, 1 - правый верхний); сначала раскидываем по всему пути
        self.notes = [self._new_note(random.random()) for _ in range(self.NOTE_COUNT)] if self.sprites else []
        self.clock = 0.0
        self.last_time = time.perf_counter()
        self.timer = QTimer(self)
        self.timer.setInterval(33)                        # ~30 кадров в секунду
        self.timer.timeout.connect(self.advance)
        self.timer.start()

    def _new_note(self, t=0.0):
        size = random.uniform(28, 100)                    # высота ноты в пикселях
        return {
            "sprite": random.choice(self.sprites),
            "size": size,
            "t": t,
            "speed": random.uniform(0.024, 0.05) * (1.3 - size / 110),    # крупные летят медленнее
            "offset": random.uniform(-0.55, 0.55),        # смещение в сторону от диагонали - чтобы заняли весь экран
            "opacity": random.uniform(0.12, 0.32),
            "phase": random.uniform(0, 6.28),
            "tilt": random.uniform(-25, 25),
        }

    def advance(self):
        window = self.window()
        now = time.perf_counter()
        dt = min(0.1, now - self.last_time)
        self.last_time = now
        if not window.isVisible() or window.isMinimized():      # в свёрнутом окне не тратим процессор
            return
        self.phase = (self.phase + 0.018 * dt) % 1.0              # полный цикл заката примерно за 55 секунд
        self.clock += dt
        for i, note in enumerate(self.notes):
            note["t"] += note["speed"] * dt
            if note["t"] >= 1.0:
                self.notes[i] = self._new_note(0.0)               # долетела - стартует заново
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        w, h = self.width(), self.height()
        g = QLinearGradient(0, 0, w, h)
        for k, stop in enumerate((0.0, 0.35, 0.7, 1.0)):
            g.setColorAt(stop, sunset_color(self.phase + k * 0.14))
        p.fillRect(self.rect(), QBrush(g))
        if not self.notes:
            return

        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        # путь: из левого нижнего угла в правый верхний (чуть за границами экрана)
        sx, sy, ex, ey = -0.06 * w, 1.06 * h, 1.06 * w, -0.06 * h
        dx, dy = ex - sx, ey - sy
        length = math.hypot(dx, dy)
        nx, ny = -dy / length, dx / length                          # перпендикуляр к пути
        spread = 0.55 * min(w, h)
        for note in self.notes:
            t = note["t"]
            sway = math.sin(self.clock * 0.9 + note["phase"])        # лёгкое покачивание
            x = sx + dx * t + nx * (note["offset"] * spread + sway * 16)
            y = sy + dy * t + ny * (note["offset"] * spread + sway * 16)
            fade = min(1.0, t / 0.06, (1.0 - t) / 0.06)             # плавно появляется и исчезает
            pix = note["sprite"]
            nh = note["size"]
            nw = nh * pix.width() / pix.height()
            p.save()
            p.translate(x, y)
            p.rotate(note["tilt"] + 10 * sway)
            p.setOpacity(note["opacity"] * fade)
            p.drawPixmap(QRectF(-nw / 2, -nh / 2, nw, nh), pix, QRectF(pix.rect()))
            p.restore()


# =====================================================================
#  Аватарка профиля
# =====================================================================
AVATAR_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "avatars")


def avatar_path(user_id):
    """Путь к файлу аватарки пользователя, если он есть (иначе None)."""
    path = os.path.join(AVATAR_DIR, "user_%d.png" % user_id)
    return path if os.path.exists(path) else None


def save_avatar(src_path, user_id, size=256):
    """Берёт выбранное фото, обрезает до квадрата по центру и сохраняет в папку avatars."""
    src = QPixmap(src_path)
    if src.isNull():
        return False
    scaled = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    square = scaled.copy((scaled.width() - size) // 2, (scaled.height() - size) // 2, size, size)
    os.makedirs(AVATAR_DIR, exist_ok=True)
    return square.save(os.path.join(AVATAR_DIR, "user_%d.png" % user_id), "PNG")


def circular_avatar(path, size, name):
    """Круглая картинка. Если фото нет - цветной круг с первой буквой имени."""
    result = QPixmap(size, size)
    result.fill(Qt.transparent)
    p = QPainter(result)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)

    clip = QPainterPath()
    clip.addEllipse(QRectF(0, 0, size, size))
    p.setClipPath(clip)

    src = QPixmap(path) if path else QPixmap()
    if not src.isNull():
        scaled = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawPixmap((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    else:
        g = QLinearGradient(0, 0, size, size)
        g.setColorAt(0, QColor("#ff6b4a"))
        g.setColorAt(1, QColor("#4f8cff"))
        p.fillRect(QRectF(0, 0, size, size), QBrush(g))
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("Segoe UI", int(size * 0.32), QFont.Bold))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (name or "?")[:1].upper())

    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 220), 3))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(1.5, 1.5, size - 3, size - 3))
    p.end()
    return result


# =====================================================================
#  Маскот: белый мишка в красном шарфе
# =====================================================================
class MascotOverlay(QWidget):
    """Плавающий виджет в левом нижнем углу окна. Выезжает снизу и говорит фразу."""
    W, H = 210, 280

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(self.W, self.H)
        self.text = "Готов начинать?"
        self.shown = False
        self.bob_phase = 0.0
        self.hide()

        self.bob_timer = QTimer(self)                     # лёгкое покачивание
        self.bob_timer.setInterval(40)
        self.bob_timer.timeout.connect(self._bob)

        self.anim = QPropertyAnimation(self, b"pos", self)
        self.anim.setDuration(500)
        self.anim.finished.connect(self._after_anim)

    # ----- показ / скрытие -----
    def _target(self):
        return QPoint(6, self.parentWidget().height() - self.H - 8)

    def _hidden_pos(self):
        return QPoint(6, self.parentWidget().height())

    def appear(self, text="Готов начинать?"):
        self.text = text
        self.update()
        if self.shown:
            return
        self.shown = True
        if not self.isVisible():
            self.move(self._hidden_pos())
            self.show()
        self.raise_()
        self.anim.stop()
        self.anim.setEasingCurve(QEasingCurve.OutBack)
        self.anim.setStartValue(self.pos())
        self.anim.setEndValue(self._target())
        self.anim.start()
        self.bob_timer.start()

    def disappear(self):
        if not self.shown:
            return
        self.shown = False
        self.anim.stop()
        self.anim.setEasingCurve(QEasingCurve.InCubic)
        self.anim.setStartValue(self.pos())
        self.anim.setEndValue(self._hidden_pos())
        self.anim.start()

    def say_and_leave(self, text, delay=800):
        """Сказать фразу и уехать вниз."""
        self.text = text
        self.update()
        QTimer.singleShot(delay, self.disappear)

    def reposition(self):
        """Вызывается при изменении размера окна."""
        if self.shown and self.anim.state() != QPropertyAnimation.Running:
            self.move(self._target())

    def _after_anim(self):
        if not self.shown:
            self.hide()
            self.bob_timer.stop()

    def _bob(self):
        self.bob_phase += 0.15
        self.update()

    def mousePressEvent(self, event):
        self.disappear()

    # ----- рисование -----
    @staticmethod
    def _oval(p, cx, cy, rx, ry, fill, outline="#c5cfdc"):
        p.setBrush(QColor(fill))
        p.setPen(QPen(QColor(outline), 2) if outline else Qt.NoPen)
        p.drawEllipse(QRectF(cx - rx, cy - ry, rx * 2, ry * 2))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        # --- облачко с текстом ---
        bubble = QPainterPath()
        bubble.addRoundedRect(QRectF(8, 6, 194, 58), 18, 18)
        tail = QPainterPath()
        tail.moveTo(88, 62)
        tail.lineTo(112, 62)
        tail.lineTo(100, 82)
        tail.closeSubpath()
        bubble = bubble.united(tail)
        p.setPen(QPen(QColor("#d0d7e2"), 2))
        p.setBrush(QColor("#ffffff"))
        p.drawPath(bubble)
        p.setPen(QColor("#3a3f5c"))
        p.setFont(QFont("Segoe UI", 14, QFont.Bold))
        p.drawText(QRectF(8, 6, 194, 58), Qt.AlignCenter, self.text)

        # --- медведь (слегка покачивается) ---
        p.translate(0, 3 * math.sin(self.bob_phase))
        oval = self._oval

        oval(p, 78, 268, 21, 9, "#ffffff")                 # лапы-ступни
        oval(p, 132, 268, 21, 9, "#ffffff")
        oval(p, 68, 104, 15, 15, "#ffffff")                # уши
        oval(p, 142, 104, 15, 15, "#ffffff")
        oval(p, 68, 106, 8, 8, "#ffc9d6", None)
        oval(p, 142, 106, 8, 8, "#ffc9d6", None)
        oval(p, 105, 226, 50, 40, "#ffffff")               # тело
        oval(p, 58, 216, 14, 22, "#ffffff")                # лапки
        oval(p, 152, 216, 14, 22, "#ffffff")
        oval(p, 105, 140, 48, 42, "#ffffff")               # голова
        oval(p, 105, 155, 22, 17, "#eef2f8", None)         # мордочка
        oval(p, 88, 131, 5, 6.5, "#2b2d42", None)          # глаза
        oval(p, 122, 131, 5, 6.5, "#2b2d42", None)
        oval(p, 89.7, 128.5, 2, 2, "#ffffff", None)        # блики в глазах
        oval(p, 123.7, 128.5, 2, 2, "#ffffff", None)
        p.setBrush(QColor(255, 140, 165, 130))             # щёчки
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(66, 143, 20, 11))
        p.drawEllipse(QRectF(124, 143, 20, 11))
        oval(p, 105, 148, 7, 5, "#2b2d42", None)           # носик
        p.setPen(QPen(QColor("#2b2d42"), 2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawLine(105, 153, 105, 158)                     # улыбка
        p.drawArc(QRectF(96, 154, 9, 8), 180 * 16, 180 * 16)
        p.drawArc(QRectF(105, 154, 9, 8), 180 * 16, 180 * 16)

        # --- красный шарф ---
        p.save()                                           # хвост шарфа
        p.translate(134, 190)
        p.rotate(12)
        p.setBrush(QColor("#e53935"))
        p.setPen(QPen(QColor("#a31515"), 2))
        p.drawRoundedRect(QRectF(-12, 0, 24, 52), 6, 6)
        p.setPen(QPen(QColor("#ff8a80"), 3))
        p.drawLine(-10, 20, 10, 20)
        p.drawLine(-10, 34, 10, 34)
        p.restore()
        oval(p, 105, 187, 46, 11, "#e53935", "#a31515")    # виток вокруг шеи
        oval(p, 126, 189, 9, 8, "#c62828", "#a31515")      # узелок
        p.end()


# =====================================================================
#  Плитка главного меню
# =====================================================================
class MenuTile(QWidget):
    """Большая кнопка-плитка главного экрана: значок, название и пояснение."""
    clicked = Signal()

    def __init__(self, icon, title, subtitle):
        super().__init__()
        self.icon, self.title, self.subtitle = icon, title, subtitle
        self.hover = False
        self.pressed = False
        self.setMinimumSize(230, 150)
        self.setCursor(Qt.PointingHandCursor)

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.pressed = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed = True
            self.update()

    def mouseReleaseEvent(self, event):
        was_pressed = self.pressed
        self.pressed = False
        self.update()
        if was_pressed and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        lift = -3 if self.hover and not self.pressed else 0          # плитка чуть «приподнимается»
        rect = QRectF(5, 5 + lift, w - 10, h - 10)

        p.setPen(QPen(QColor("#ff6b4a") if self.hover else QColor(255, 255, 255, 40), 2 if self.hover else 1))
        p.setBrush(QColor(22, 24, 36, 215) if self.hover else QColor(16, 18, 26, 175))
        p.drawRoundedRect(rect, 20, 20)

        p.setPen(QColor("#ffffff"))
        icon_font = QFont("Segoe UI Emoji")
        icon_font.setPixelSize(max(28, int(h * 0.30)))
        p.setFont(icon_font)
        p.drawText(QRectF(rect.left(), rect.top() + h * 0.07, rect.width(), h * 0.42), Qt.AlignCenter, self.icon)

        title_font = QFont("Segoe UI", 12, QFont.Bold)
        title_font.setPixelSize(max(16, int(h * 0.115)))
        p.setFont(title_font)
        p.drawText(QRectF(rect.left(), rect.top() + h * 0.50, rect.width(), h * 0.17), Qt.AlignCenter, self.title)

        sub_font = QFont("Segoe UI")
        sub_font.setPixelSize(max(11, int(h * 0.075)))
        p.setFont(sub_font)
        p.setPen(QColor("#c3c7d4"))
        p.drawText(QRectF(rect.left() + 8, rect.top() + h * 0.68, rect.width() - 16, h * 0.15),
                   Qt.AlignCenter, self.subtitle)
