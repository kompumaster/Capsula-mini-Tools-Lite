"""WAV-декодер: RIFF/PCM 16 бит.

Формат простой и используется для проверки конвейера без C-кода.
Потоковый WAV с неизвестной длиной пока не поддерживается: ждём весь
заголовок и считаем, что данные приходят следом.
"""

from micro_player.decode.base import Decoder
from micro_player.errors import PlayerError


class WavDecoder(Decoder):
    """PCM `s16le` из контейнера WAV."""

    format = "wav"

    def __init__(self):
        self._data = bytearray()
        self._ready = False
        self._offset = 0
        self._length = 0
        self._pos = 0
        self._rate = 0
        self._channels = 0
        self._closed = False

    def open(self):
        self._data = bytearray()
        self._ready = False
        self._offset = 0
        self._length = 0
        self._pos = 0
        self._rate = 0
        self._channels = 0
        self._closed = False
        return self

    def feed(self, data):
        if self._closed:
            raise PlayerError("декодер закрыт")
        if not isinstance(data, (bytes, bytearray)):
            raise PlayerError("декодеру нужны bytes")
        self._data.extend(data)
        if not self._ready:
            self._parse()

    def _parse(self):
        data = self._data
        if len(data) < 12:
            return
        if bytes(data[:4]) != b"RIFF" or bytes(data[8:12]) != b"WAVE":
            raise PlayerError("WAV: нет RIFF/WAVE")
        pos = 12
        fmt = None
        offset = None
        length = None
        while pos + 8 <= len(data):
            chunk = bytes(data[pos:pos + 4])
            size = int.from_bytes(data[pos + 4:pos + 8], "little")
            body = pos + 8
            if chunk == b"fmt " and size >= 16 and body + 16 <= len(data):
                audio_format = int.from_bytes(
                    data[body:body + 2], "little")
                channels = int.from_bytes(
                    data[body + 2:body + 4], "little")
                rate = int.from_bytes(data[body + 4:body + 8], "little")
                bits = int.from_bytes(data[body + 14:body + 16], "little")
                fmt = (audio_format, channels, rate, bits)
            elif chunk == b"data":
                offset = body
                length = size
                break
            if body + size > len(data):
                return
            pos = body + size + (size & 1)
        if fmt is None or offset is None:
            return
        audio_format, channels, rate, bits = fmt
        if audio_format != 1:
            raise PlayerError("WAV: только PCM (формат {})".format(
                audio_format))
        if bits != 16:
            raise PlayerError("WAV: только 16 бит ({})".format(bits))
        if rate <= 0 or channels <= 0:
            raise PlayerError("WAV: неверные частота или каналы")
        self._rate = rate
        self._channels = channels
        self._offset = offset
        self._length = length
        self._pos = offset
        self._ready = True

    def read(self, max_bytes=16384):
        if self._closed or not self._ready:
            return b""
        end = self._offset + self._length
        available = min(end, len(self._data))
        if self._pos < self._offset:
            self._pos = self._offset
        if self._pos >= available:
            return b""
        count = min(max_bytes, available - self._pos)
        frame = self._channels * 2
        count -= count % frame
        if count <= 0:
            return b""
        out = bytes(self._data[self._pos:self._pos + count])
        self._pos += count
        return out

    def rate(self):
        return self._rate

    def channels(self):
        return self._channels

    def close(self):
        self._closed = True
        self._data = bytearray()
