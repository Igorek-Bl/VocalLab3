"""
Видеоплеер в стиле YouTube для караоке-видео.

Почему не QVideoWidget: на Windows у него «полный экран» разворачивает только окно, а картинка остаётся
маленькой в углу. Поэтому кадры берём через QVideoSink и рисуем сами - так видео одинаково работает и
во вкладке, и на весь экран.

Управление (как на YouTube):
  - клик по видео - пауза/пуск, двойной клик - полный экран;
  - снизу панель: красная полоса перемотки, пуск/пауза, громкость, время, полный экран;
  - панель сама прячется через 2,5 секунды, пока видео играет и мышь не двигается;
  - клавиши: Пробел/K - пауза, F - полный экран, Esc - выйти, M - без звука,
    стрелки влево/вправо - перемотка на 5 секунд, вверх/вниз - громкость.
"""
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QPainterPath, QLinearGradient
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QAbstractButton)

PLAYING = QMediaPlayer.PlaybackState.PlayingState
RED = QColor("#ff2d2d")
WHITE = QColor("#ffffff")


def fmt(ms):
    s = max(0, int(ms // 1000))
    return "%d:%02d" % (s // 60, s % 60)


# ---------------------------------------------------------------------
#  Кнопка с нарисованной иконкой
# ---------------------------------------------------------------------
class IconButton(QAbstractButton):
    def __init__(self, kind_fn):
        super().__init__()
        self.kind_fn = kind_fn          # функция возвращает название иконки
        self.setFixedSize(44, 40)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 40))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 8, 8)
        cx, cy = self.width() / 2, self.height() / 2
        kind = self.kind_fn()

        p.setPen(Qt.NoPen)
        p.setBrush(WHITE)
        if kind == "play":
            tri = QPainterPath()
            tri.moveTo(cx - 6, cy - 10)
            tri.lineTo(cx - 6, cy + 10)
            tri.lineTo(cx + 11, cy)
            tri.closeSubpath()
            p.drawPath(tri)
        elif kind == "pause":
            p.drawRoundedRect(QRectF(cx - 8, cy - 10, 5, 20), 1.5, 1.5)
            p.drawRoundedRect(QRectF(cx + 3, cy - 10, 5, 20), 1.5, 1.5)
        elif kind in ("volume1", "volume2", "muted"):
            speaker = QPainterPath()
            speaker.moveTo(cx - 12, cy - 4)
            speaker.lineTo(cx - 7, cy - 4)
            speaker.lineTo(cx - 1, cy - 10)
            speaker.lineTo(cx - 1, cy + 10)
            speaker.lineTo(cx - 7, cy + 4)
            speaker.lineTo(cx - 12, cy + 4)
            speaker.closeSubpath()
            p.drawPath(speaker)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(WHITE, 2, Qt.SolidLine, Qt.RoundCap))
            if kind == "muted":
                p.drawLine(QPointF(cx + 4, cy - 5), QPointF(cx + 12, cy + 5))
                p.drawLine(QPointF(cx + 4, cy + 5), QPointF(cx + 12, cy - 5))
            else:
                p.drawArc(QRectF(cx - 6, cy - 5, 10, 10), -45 * 16, 90 * 16)
                if kind == "volume2":
                    p.drawArc(QRectF(cx - 8, cy - 10, 20, 20), -45 * 16, 90 * 16)
        else:                                            # full / exitfull: уголки
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(WHITE, 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            a, b = 10, 4
            for sx in (-1, 1):
                for sy in (-1, 1):
                    if kind == "full":      # уголки наружу
                        p.drawPolyline([QPointF(cx + sx * a, cy + sy * b), QPointF(cx + sx * a, cy + sy * a),
                                        QPointF(cx + sx * b, cy + sy * a)])
                    else:                   # уголки внутрь
                        p.drawPolyline([QPointF(cx + sx * b, cy + sy * a), QPointF(cx + sx * b, cy + sy * b),
                                        QPointF(cx + sx * a, cy + sy * b)])


# ---------------------------------------------------------------------
#  Полоса перемотки (красная, как на YouTube)
# ---------------------------------------------------------------------
class SeekBar(QWidget):
    seek_requested = Signal(int)          # миллисекунды

    MARGIN = 8

    def __init__(self):
        super().__init__()
        self.setFixedHeight(20)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.position = 0
        self.duration = 0
        self.hover = False
        self.dragging = False

    def set_state(self, position, duration):
        if not self.dragging:
            self.position = position
        self.duration = duration
        self.update()

    def _ms_at(self, x):
        width = max(1, self.width() - 2 * self.MARGIN)
        ratio = min(1.0, max(0.0, (x - self.MARGIN) / width))
        return int(ratio * self.duration)

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.duration > 0:
            self.dragging = True
            self.position = self._ms_at(event.position().x())
            self.seek_requested.emit(self.position)
            self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.dragging:
            self.position = self._ms_at(event.position().x())
            self.seek_requested.emit(self.position)
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event):
        self.dragging = False
        self.update()
        event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        thick = 6 if (self.hover or self.dragging) else 3
        y = self.height() / 2
        left, right = self.MARGIN, self.width() - self.MARGIN
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 80))
        p.drawRoundedRect(QRectF(left, y - thick / 2, right - left, thick), thick / 2, thick / 2)
        ratio = self.position / self.duration if self.duration else 0
        x = left + (right - left) * min(1.0, ratio)
        p.setBrush(RED)
        p.drawRoundedRect(QRectF(left, y - thick / 2, x - left, thick), thick / 2, thick / 2)
        if self.hover or self.dragging:
            p.drawEllipse(QPointF(x, y), 7, 7)


# ---------------------------------------------------------------------
#  Нижняя панель управления
# ---------------------------------------------------------------------
class VideoControls(QWidget):
    HEIGHT = 82

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setFixedHeight(self.HEIGHT)
        self.setMouseTracking(True)
        self.setStyleSheet("""
            QLabel { color: #ffffff; font-size: 14px; background: transparent; }
            QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,90); border-radius: 2px; }
            QSlider::sub-page:horizontal { background: #ffffff; border-radius: 2px; }
            QSlider::handle:horizontal { background: #ffffff; width: 12px; height: 12px;
                                         margin: -4px 0; border-radius: 6px; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 4)
        layout.setSpacing(0)
        self.seek = SeekBar()
        self.seek.seek_requested.connect(owner.seek)
        layout.addWidget(self.seek)

        row = QHBoxLayout()
        row.setSpacing(2)
        self.btn_play = IconButton(lambda: "pause" if owner.is_playing() else "play")
        self.btn_play.clicked.connect(owner.toggle_play)
        self.btn_volume = IconButton(owner.volume_kind)
        self.btn_volume.clicked.connect(owner.toggle_mute)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(90)
        self.volume.valueChanged.connect(lambda v: owner.set_volume(v / 100))
        self.time = QLabel("0:00 / 0:00")
        self.btn_full = IconButton(lambda: "exitfull" if owner.is_fullscreen else "full")
        self.btn_full.clicked.connect(owner.fullscreen_requested)
        row.addWidget(self.btn_play)
        row.addWidget(self.btn_volume)
        row.addWidget(self.volume)
        row.addSpacing(10)
        row.addWidget(self.time)
        row.addStretch(1)
        row.addWidget(self.btn_full)
        layout.addLayout(row)

    def paintEvent(self, event):                # затемнение к низу, чтобы значки были видны на любом кадре
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, QColor(0, 0, 0, 0))
        g.setColorAt(1, QColor(0, 0, 0, 215))
        p.fillRect(self.rect(), QBrush(g))

    # клики по панели не должны доходить до видео (иначе они ставят паузу)
    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def mouseMoveEvent(self, event):
        self.owner.poke()
        event.accept()


# ---------------------------------------------------------------------
#  Сам плеер
# ---------------------------------------------------------------------
class VideoPlayerWidget(QWidget):
    fullscreen_requested = Signal()
    closed = Signal()                     # окно полного экрана скрыли

    def __init__(self, player, audio_out, sink, is_fullscreen=False):
        super().__init__()
        self.player = player
        self.audio_out = audio_out
        self.is_fullscreen = is_fullscreen
        self.image = None
        self.rendering = True             # False, пока кадры рисует другое окно (полный экран)

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        if not is_fullscreen:
            self.setMinimumHeight(340)
        self.controls = VideoControls(self)

        sink.videoFrameChanged.connect(self.on_frame)
        player.playbackStateChanged.connect(self.on_state)

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.setInterval(2500)
        self.hide_timer.timeout.connect(self.hide_controls)
        self.click_timer = QTimer(self)             # одиночный клик ждёт: вдруг это двойной
        self.click_timer.setSingleShot(True)
        self.click_timer.setInterval(230)
        self.click_timer.timeout.connect(self.toggle_play)
        self.sync_timer = QTimer(self)
        self.sync_timer.setInterval(100)
        self.sync_timer.timeout.connect(self.sync)

    # ----- состояние плеера -----
    def is_playing(self):
        return self.player.playbackState() == PLAYING

    def volume_kind(self):
        if self.audio_out.isMuted() or self.audio_out.volume() <= 0.001:
            return "muted"
        return "volume1" if self.audio_out.volume() < 0.5 else "volume2"

    def toggle_play(self):
        if self.is_playing():
            self.player.pause()
        else:
            self.player.play()

    def toggle_mute(self):
        self.audio_out.setMuted(not self.audio_out.isMuted())
        self.controls.update()

    def set_volume(self, value):
        self.audio_out.setVolume(value)
        if value > 0 and self.audio_out.isMuted():
            self.audio_out.setMuted(False)

    def seek(self, ms):
        self.player.setPosition(ms)

    def seek_by(self, delta_ms):
        self.player.setPosition(max(0, min(self.player.duration(), self.player.position() + delta_ms)))

    def clear(self):
        self.image = None
        self.update()

    def sync(self):
        """Обновляем полосу, время и громкость на панели."""
        pos, dur = self.player.position(), self.player.duration()
        self.controls.seek.set_state(pos, dur)
        self.controls.time.setText("%s / %s" % (fmt(pos), fmt(dur)))
        if not self.controls.volume.isSliderDown():
            self.controls.volume.blockSignals(True)
            self.controls.volume.setValue(int(round(self.audio_out.volume() * 100)))
            self.controls.volume.blockSignals(False)
        self.controls.update()

    def on_state(self, state):
        self.poke()
        self.update()

    # ----- показ / скрытие панели -----
    def poke(self):
        self.controls.show()
        self.unsetCursor()
        self.hide_timer.start()

    def hide_controls(self):
        if not self.is_playing() or self.controls.underMouse():
            return
        self.controls.hide()
        if self.is_fullscreen:
            self.setCursor(Qt.BlankCursor)

    def showEvent(self, event):
        self.sync_timer.start()
        self.poke()

    def hideEvent(self, event):
        self.sync_timer.stop()
        self.click_timer.stop()
        if self.is_fullscreen:
            self.closed.emit()

    def resizeEvent(self, event):
        h = VideoControls.HEIGHT
        self.controls.setGeometry(0, self.height() - h, self.width(), h)

    # ----- кадры -----
    def on_frame(self, frame):
        if not self.rendering or not self.isVisible():
            return
        image = frame.toImage()
        if image.isNull():
            return
        self.image = image
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000000"))
        if self.image is not None:
            iw, ih = self.image.width(), self.image.height()
            scale = min(self.width() / iw, self.height() / ih)          # вписываем кадр целиком
            tw, th = iw * scale, ih * scale
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF((self.width() - tw) / 2, (self.height() - th) / 2, tw, th), self.image)

        if not self.is_playing():                                       # большая кнопка «пуск»
            p.setRenderHint(QPainter.Antialiasing)
            cx, cy = self.width() / 2, (self.height() - VideoControls.HEIGHT) / 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawEllipse(QPointF(cx, cy), 38, 38)
            tri = QPainterPath()
            tri.moveTo(cx - 10, cy - 16)
            tri.lineTo(cx - 10, cy + 16)
            tri.lineTo(cx + 18, cy)
            tri.closeSubpath()
            p.setBrush(WHITE)
            p.drawPath(tri)

    # ----- мышь и клавиатура -----
    def mouseMoveEvent(self, event):
        self.poke()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setFocus()
            self.click_timer.start()

    def mouseDoubleClickEvent(self, event):
        self.click_timer.stop()
        self.fullscreen_requested.emit()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Space, Qt.Key_K):
            self.toggle_play()
        elif key == Qt.Key_F:
            self.fullscreen_requested.emit()
        elif key == Qt.Key_Escape and self.is_fullscreen:
            self.fullscreen_requested.emit()
        elif key == Qt.Key_M:
            self.toggle_mute()
        elif key == Qt.Key_Left:
            self.seek_by(-5000)
        elif key == Qt.Key_Right:
            self.seek_by(5000)
        elif key == Qt.Key_Up:
            self.set_volume(min(1.0, self.audio_out.volume() + 0.05))
        elif key == Qt.Key_Down:
            self.set_volume(max(0.0, self.audio_out.volume() - 0.05))
        else:
            super().keyPressEvent(event)
            return
        self.poke()
