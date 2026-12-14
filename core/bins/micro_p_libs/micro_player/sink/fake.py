"""Приёмник для тестов: копит PCM в памяти."""

from micro_player.errors import PlayerError
from micro_player.sink.base import Sink


class FakeSink(Sink):
    """Запоминает всё, что было выведено."""

    def __init__(self):
        self.data = bytearray()
        self.rate = 0
        self.channels = 0
        self.opened = False
        self.writes = 0
        self.pauses = 0
        self.resumes = 0
        self.closes = 0
        self.stops = 0

    def open(self, rate, channels):
        if self.opened:
            raise PlayerError("приёмник уже открыт")
        if rate <= 0 or channels <= 0:
            raise PlayerError("неверные частота или каналы")
        self.rate = int(rate)
        self.channels = int(channels)
        self.opened = True
        self.data = bytearray()
        self.writes = 0
        return self

    def write(self, pcm):
        if not self.opened:
            raise PlayerError("приёмник не открыт")
        if not isinstance(pcm, (bytes, bytearray)):
            raise PlayerError("PCM должен быть bytes")
        self.data.extend(pcm)
        self.writes += 1
        return len(pcm)

    def close(self):
        self.opened = False
        self.closes += 1

    def stop(self):
        self.opened = False
        self.stops += 1
        return True

    def pause(self):
        self.pauses += 1
        return True

    def resume(self):
        self.resumes += 1
        return True
