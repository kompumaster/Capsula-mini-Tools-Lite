"""Декодер для тестов: входные байты считаются готовым PCM."""

from micro_player.decode.base import Decoder
from micro_player.errors import PlayerError


class FakeDecoder(Decoder):
    """Складывает вход в очередь и отдаёт его как PCM."""

    format = "fake"

    def __init__(self, rate=8000, channels=1):
        if isinstance(rate, bool) or not isinstance(rate, int) or rate <= 0:
            raise PlayerError("частота должна быть положительным целым")
        if (isinstance(channels, bool) or not isinstance(channels, int)
                or channels <= 0):
            raise PlayerError("каналы должны быть положительным целым")
        self._rate = rate
        self._channels = channels
        self._pending = bytearray()
        self._closed = False

    def open(self):
        self._pending = bytearray()
        self._closed = False
        return self

    def feed(self, data):
        if self._closed:
            raise PlayerError("декодер закрыт")
        if not isinstance(data, (bytes, bytearray)):
            raise PlayerError("декодеру нужны bytes")
        self._pending.extend(data)

    def read(self, max_bytes=16384):
        if self._closed:
            return b""
        if max_bytes <= 0:
            return b""
        count = min(max_bytes, len(self._pending))
        frame = self._channels * 2
        count -= count % frame
        if count <= 0:
            return b""
        out = bytes(self._pending[:count])
        del self._pending[:count]
        return out

    def rate(self):
        return self._rate

    def channels(self):
        return self._channels

    def close(self):
        self._closed = True
        self._pending = bytearray()
