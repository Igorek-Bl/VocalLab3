"""
Фоновая музыка приложения.
Играет по кругу, пока открыты обычные экраны. Главное окно сообщает, когда музыку надо убрать
(караоке, упражнение, микрофон слушает голос): громкость плавно затухает и музыка встаёт на паузу,
а потом так же плавно возвращается.
"""
import os

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput

MUSIC_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "music", "drifting-dreams.mp3")
PLAYING = QMediaPlayer.PlaybackState.PlayingState


class BackgroundMusic(QObject):
    def __init__(self, settings, path=MUSIC_FILE, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.available = os.path.exists(path)
        self.enabled = settings.value("music_enabled", True, type=bool)
        self.volume = settings.value("music_volume", 0.30, type=float)
        self.wanted = True              # нужна ли музыка прямо сейчас (решает главное окно)
        self.current = 0.0              # фактическая громкость (меняется плавно)

        self.player = QMediaPlayer(self)
        self.out = QAudioOutput(self)
        self.out.setVolume(0.0)
        self.player.setAudioOutput(self.out)
        self.player.setLoops(QMediaPlayer.Loops.Infinite)
        if self.available:
            self.player.setSource(QUrl.fromLocalFile(path))

        self.timer = QTimer(self)       # шаг плавного изменения громкости
        self.timer.setInterval(50)
        self.timer.timeout.connect(self._step)
        self.timer.start()

    # ----- управление -----
    def set_wanted(self, flag):
        self.wanted = flag

    def set_enabled(self, flag):
        self.enabled = flag
        self.settings.setValue("music_enabled", flag)

    def set_volume(self, value):
        self.volume = max(0.0, min(1.0, value))
        self.settings.setValue("music_volume", self.volume)

    def stop(self):
        self.timer.stop()
        self.player.stop()

    # ----- плавное изменение громкости -----
    def _step(self):
        if not self.available:
            return
        target = self.volume if (self.enabled and self.wanted) else 0.0
        base = max(self.volume, 0.1)
        if self.current < target:
            self.current = min(target, self.current + base / 24)    # возвращается плавно, ~1,2 секунды
        elif self.current > target:
            self.current = max(target, self.current - base / 5)     # глохнет быстро, ~0,25 секунды
        self.out.setVolume(self.current)

        playing = self.player.playbackState() == PLAYING
        if target > 0 and not playing:
            self.player.play()
        elif target == 0 and self.current == 0 and playing:
            self.player.pause()
