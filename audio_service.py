"""
Работа со звуком (раздел 2.4.1 курсовой работы).
  - захват звука с микрофона (sounddevice.InputStream) в буфер на 2048 отсчётов;
  - расчёт высоты тона по YIN с учётом порога Noise Gate;
  - вывод опорной ноты (синус) и щелчков метронома (sounddevice.OutputStream).
Анализ вызывается из таймера интерфейса, поэтому в аудио-потоке только копирование данных.
"""
import math
import threading

import numpy as np
import sounddevice as sd

from yin import detect_pitch

FRAME_SIZE = 2048     # N - размер окна анализа


class AudioService:
    def __init__(self):
        self.sample_rate = 44100
        self.block_size = 512
        self.input_device = None      # None = устройство по умолчанию
        self.output_device = None
        self.noise_gate_db = -40.0

        self._buffer = np.zeros(FRAME_SIZE, dtype=np.float32)
        self._lock = threading.Lock()
        self._level_db = -100.0
        self._in_stream = None
        self._out_stream = None

        # состояние синтезатора
        self.tone_freq = 0.0          # 0 = звук выключен
        self._amp = 0.0
        self._phase = 0.0
        self._click_pos = 10 ** 9     # позиция в щелчке (большое число = щелчка нет)

    # ---------- Список устройств ----------

    @staticmethod
    def list_devices():
        """Возвращает (входы, выходы) - списки названий устройств основного звукового API."""
        inputs, outputs = [], []
        try:
            api = sd.query_hostapis(sd.default.hostapi)
            for idx in api["devices"]:
                dev = sd.query_devices(idx)
                if dev["max_input_channels"] > 0:
                    inputs.append(dev["name"])
                if dev["max_output_channels"] > 0:
                    outputs.append(dev["name"])
        except Exception:
            pass
        return inputs, outputs

    @staticmethod
    def _find_device(name):
        """Название устройства -> номер для sounddevice (или None, если не нашли)."""
        if not name:
            return None
        for idx, dev in enumerate(sd.query_devices()):
            if dev["name"] == name:
                return idx
        return None

    def configure(self, input_name, output_name, block_size, noise_gate_db):
        self.input_device = self._find_device(input_name)
        self.output_device = self._find_device(output_name)
        self.block_size = int(block_size)
        self.noise_gate_db = float(noise_gate_db)

    # ---------- Вход (микрофон) ----------

    def start_input(self):
        """True, если микрофон открылся."""
        self.stop_input()
        for rate in (self.sample_rate, None):
            try:
                if rate is None:    # запасной вариант - частота устройства по умолчанию
                    info = sd.query_devices(self.input_device, "input")
                    rate = int(info["default_samplerate"])
                self._in_stream = sd.InputStream(
                    device=self.input_device, channels=1, samplerate=rate,
                    blocksize=self.block_size, dtype="float32", latency="low",
                    callback=self._input_callback)
                self._in_stream.start()
                self.sample_rate = rate
                return True
            except Exception:
                self._in_stream = None
        return False

    def stop_input(self):
        if self._in_stream is not None:
            try:
                self._in_stream.stop()
                self._in_stream.close()
            except Exception:
                pass
            self._in_stream = None
        self._level_db = -100.0

    def input_ok(self):
        """False, если микрофон не открыт или был отключён во время работы."""
        try:
            return self._in_stream is not None and self._in_stream.active
        except Exception:
            return False

    def _input_callback(self, indata, frames, time_info, status):
        mono = indata[:, 0]
        n = len(mono)
        with self._lock:
            self._buffer = np.concatenate((self._buffer[n:], mono))
        rms = float(np.sqrt(np.mean(mono ** 2)))
        self._level_db = 20 * math.log10(rms + 1e-10)

    def get_level_db(self):
        return self._level_db

    def read_pitch(self):
        """Текущая частота голоса в Гц или None (тишина / шум / тон не найден)."""
        with self._lock:
            frame = self._buffer.copy()
        rms = float(np.sqrt(np.mean(frame ** 2)))
        db = 20 * math.log10(rms + 1e-10)
        if db < self.noise_gate_db:           # Noise Gate
            return None
        return detect_pitch(frame, self.sample_rate)

    # ---------- Выход (опорные ноты и метроном) ----------

    def start_output(self):
        self.stop_output()
        try:
            self._out_stream = sd.OutputStream(
                device=self.output_device, channels=1, samplerate=self.sample_rate,
                blocksize=self.block_size, dtype="float32", latency="low",
                callback=self._output_callback)
            self._out_stream.start()
            return True
        except Exception:
            self._out_stream = None
            return False

    def output_ok(self):
        try:
            return self._out_stream is not None and self._out_stream.active
        except Exception:
            return False

    def stop_output(self):
        self.tone_freq = 0.0
        if self._out_stream is not None:
            try:
                self._out_stream.stop()
                self._out_stream.close()
            except Exception:
                pass
            self._out_stream = None

    def click(self):
        """Запустить щелчок метронома."""
        self._click_pos = 0

    def _output_callback(self, outdata, frames, time_info, status):
        sr = self.sample_rate
        # опорная нота: синус с плавным изменением громкости, чтобы не было щелчков
        target_amp = 0.2 if self.tone_freq > 0 else 0.0
        amp = np.linspace(self._amp, target_amp, frames)
        self._amp = target_amp
        step = 2 * math.pi * max(self.tone_freq, 1.0) / sr
        phases = self._phase + step * np.arange(1, frames + 1)
        self._phase = float(phases[-1] % (2 * math.pi))
        out = amp * np.sin(phases)

        # щелчок метронома: короткий затухающий звук 1000 Гц (30 мс)
        click_len = int(0.03 * sr)
        if self._click_pos < click_len:
            end = min(frames, click_len - self._click_pos)
            t = np.arange(self._click_pos, self._click_pos + end)
            out[:end] += 0.35 * np.sin(2 * math.pi * 1000 * t / sr) * (1 - t / click_len)
            self._click_pos += end
        outdata[:, 0] = out

    def stop_all(self):
        self.stop_input()
        self.stop_output()
