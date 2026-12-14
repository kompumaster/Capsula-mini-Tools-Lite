"""Локальный файл как источник."""

from micro_player.errors import PlayerError
from micro_player.source.base import Source


class FileSource(Source):
    """Читает файл с диска; `file://` в пути допускается."""

    profile = "file"

    def __init__(self, path, content_type=""):
        if not isinstance(path, str) or not path:
            raise PlayerError("пустой путь источника")
        if path.lower().startswith("file://"):
            path = path[7:]
        self.path = path
        self.content_type = content_type
        try:
            self._handle = open(path, "rb")
        except OSError as exc:
            raise PlayerError("не открыть {}: {}".format(path, exc))

    def read(self, size=4096):
        if self._handle is None:
            raise PlayerError("источник закрыт")
        return self._handle.read(size)

    def close(self):
        handle = self._handle
        self._handle = None
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass
