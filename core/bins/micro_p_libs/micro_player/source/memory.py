"""Источник из памяти: для тестов и коротких буферов."""

from micro_player.errors import PlayerError
from micro_player.source.base import Source


class MemorySource(Source):
    """Отдаёт заранее известные байты порциями."""

    profile = "file"

    def __init__(self, data, chunk=None, content_type="", metadata=None):
        if not isinstance(data, (bytes, bytearray)):
            raise PlayerError("данные источника должны быть bytes")
        self.data = bytes(data)
        self.pos = 0
        self.chunk = chunk
        self.content_type = content_type
        self._metadata = dict(metadata or {})
        self.closed = False

    def metadata(self):
        return dict(self._metadata)

    def read(self, size=4096):
        if self.closed:
            raise PlayerError("источник закрыт")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise PlayerError("размер чтения должен быть положительным")
        if self.pos >= len(self.data):
            return b""
        count = size if self.chunk is None else min(size, self.chunk)
        out = self.data[self.pos:self.pos + count]
        self.pos += len(out)
        return out

    def close(self):
        self.closed = True
        self.pos = len(self.data)
