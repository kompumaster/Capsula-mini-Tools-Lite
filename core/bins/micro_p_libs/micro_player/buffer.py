"""Кольцевой буфер PCM `s16le`.

Буфер сглаживает сеть и декодер: пока в нём есть данные, `pacat` не
голодает. При переполнении по умолчанию выбрасываются самые старые
байты: для прямого эфира важнее не отставать от потока.
"""

from micro_player.errors import PlayerError

DROP_OLD = "drop_old"
DROP_NEW = "drop_new"


class PcmBuffer:
    """Кольцевой буфер фиксированного размера."""

    def __init__(self, limit_bytes, overflow=DROP_OLD, width=2):
        if isinstance(limit_bytes, bool) or not isinstance(limit_bytes, int):
            raise PlayerError("размер буфера должен быть целым")
        if limit_bytes <= 0:
            raise PlayerError("размер буфера должен быть больше нуля")
        if overflow not in (DROP_OLD, DROP_NEW):
            raise PlayerError("неизвестная политика переполнения")
        if isinstance(width, bool) or not isinstance(width, int) or width <= 0:
            raise PlayerError("ширина сэмпла должна быть больше нуля")
        self.width = int(width)
        self.limit_bytes = int(limit_bytes)
        self.overflow = overflow
        self._data = bytearray(self.limit_bytes)
        self._head = 0
        self._size = 0
        self.dropped = 0

    # --- свойства ---------------------------------------------------

    @property
    def level_bytes(self):
        return self._size

    def empty(self):
        return self._size == 0

    def full(self):
        return self._size >= self.limit_bytes

    def level_ms(self, rate, channels):
        if isinstance(rate, bool) or not isinstance(rate, int) or rate <= 0:
            return 0
        if (isinstance(channels, bool) or not isinstance(channels, int)
                or channels <= 0):
            return 0
        frame = rate * channels * self.width
        return self._size * 1000 // frame

    # --- запись и чтение -------------------------------------------

    def write(self, pcm):
        if not isinstance(pcm, (bytes, bytearray)):
            raise PlayerError("PCM должен быть bytes или bytearray")
        data = bytes(pcm)
        if not data:
            return 0
        if len(data) > self.limit_bytes:
            # Кусок больше буфера: для прямого эфира оставляем хвост,
            # для файла - начало.
            self.dropped += len(data) - self.limit_bytes
            if self.overflow == DROP_OLD:
                data = data[-self.limit_bytes:]
            else:
                data = data[:self.limit_bytes]
        extra = self._size + len(data) - self.limit_bytes
        if extra > 0:
            if self.overflow == DROP_NEW:
                data = data[:len(data) - extra]
                self.dropped += extra
            else:
                self.read(extra)
                self.dropped += extra
        if not data:
            return 0
        end = (self._head + self._size) % self.limit_bytes
        first = min(len(data), self.limit_bytes - end)
        self._data[end:end + first] = data[:first]
        rest = len(data) - first
        if rest:
            self._data[:rest] = data[first:]
        self._size += len(data)
        return len(data)

    def read(self, size=None):
        if size is None or size > self._size:
            size = self._size
        if size is None or size <= 0:
            return b""
        first = min(size, self.limit_bytes - self._head)
        if first == size:
            out = bytes(self._data[self._head:self._head + first])
        else:
            out = (bytes(self._data[self._head:self._head + first])
                   + bytes(self._data[:size - first]))
        self._head = (self._head + size) % self.limit_bytes
        self._size -= size
        return out

    def clear(self):
        self._head = 0
        self._size = 0

    def __len__(self):
        return self._size

    def __repr__(self):
        return "PcmBuffer(level={}, limit={})".format(
            self._size, self.limit_bytes)
