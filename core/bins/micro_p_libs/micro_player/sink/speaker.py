"""Приёмник через `micro_hal.lib_speaker`.

`lib_speaker.Stream` пишет PCM в `pacat` через FIFO. Один `pacat` на
систему, поэтому перед TTS и сигналом `ack` плеер вызывает `stop()`,
а не `pause()`.

`pause()` здесь не поддерживается: `lib_speaker.pause()` - это
глобальный `pactl suspend-sink`, после которого TTS и `ack` не
зазвучат. Для диалога используется `Player.suspend()`.
"""

from micro_player.errors import PlayerError
from micro_player.sink.base import Sink

DEFAULT_LATENCY_MS = 300


class SpeakerSink(Sink):
    """Вывод PCM `s16le` в `pacat`."""

    def __init__(self, sink="master", latency_msec=DEFAULT_LATENCY_MS,
                 lib=None, stream=None):
        if not isinstance(sink, str) or not sink:
            raise PlayerError("пустое имя sink")
        if (isinstance(latency_msec, bool)
                or not isinstance(latency_msec, int)
                or latency_msec < 0):
            raise PlayerError("latency_msec должен быть целым неотрицательным")
        self.sink = sink
        self.latency_msec = latency_msec
        self._lib = lib
        self._stream = stream
        self.opened = False

    def _speaker(self):
        if self._lib is not None:
            return self._lib
        try:
            from micro_hal import lib_speaker
        except Exception as exc:
            raise PlayerError("нет micro_hal.lib_speaker: {}".format(exc))
        self._lib = lib_speaker
        return lib_speaker

    def open(self, rate, channels):
        if self.opened:
            raise PlayerError("приёмник уже открыт")
        if (isinstance(rate, bool) or not isinstance(rate, int)
                or rate <= 0):
            raise PlayerError("частота должна быть положительным целым")
        if (isinstance(channels, bool) or not isinstance(channels, int)
                or channels <= 0):
            raise PlayerError("каналы должны быть положительным целым")
        stream = self._stream
        try:
            if stream is None:
                stream = self._speaker().stream(
                    sink=self.sink, rate=rate, channels=channels,
                    latency_msec=self.latency_msec)
            stream.open()
        except PlayerError:
            raise
        except Exception as exc:
            raise PlayerError("динамик: {}".format(exc))
        self._stream = stream
        self.opened = True
        return self

    def write(self, pcm):
        if not self.opened or self._stream is None:
            raise PlayerError("приёмник не открыт")
        if not isinstance(pcm, (bytes, bytearray)):
            raise PlayerError("PCM должен быть bytes")
        data = bytes(pcm)
        if len(data) % 2:
            raise PlayerError("PCM должен быть кратен 2 байтам")
        total = 0
        while total < len(data):
            try:
                count = self._stream.write(data[total:])
            except PlayerError:
                raise
            except Exception as exc:
                raise PlayerError("динамик: {}".format(exc))
            if not count or count <= 0:
                raise PlayerError("динамик: запись не продвинулась")
            total += count
        return total

    def close(self):
        """Закрыть с доигрыванием; на естественном конце."""
        stream = self._stream
        self._stream = None
        self.opened = False
        if stream is None:
            return False
        try:
            return bool(stream.close())
        except Exception as exc:
            raise PlayerError("динамик: {}".format(exc))

    def stop(self):
        """Оборвать поток сразу; для `Player.suspend()`."""
        stream = self._stream
        self._stream = None
        self.opened = False
        if stream is None:
            return False
        try:
            return bool(stream.stop())
        except Exception as exc:
            raise PlayerError("динамик: {}".format(exc))

    def pause(self):
        return False

    def resume(self):
        return False

    def playing(self):
        if self._stream is None:
            return False
        try:
            return bool(self._stream.running())
        except Exception:
            return False
