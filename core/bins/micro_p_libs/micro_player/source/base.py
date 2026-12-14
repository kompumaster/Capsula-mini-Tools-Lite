"""Базовый интерфейс источника аудиоданных.

Источник отдаёт байты потока или файла. Сеть, плейлисты и HLS
скрываются за этим интерфейсом: плееру не важно, откуда пришли байты.
"""

from micro_player.errors import PlayerError


class Source:
    """Поток байтов: HTTP, Icecast, файл или сегмент HLS."""

    content_type = ""
    profile = None

    def read(self, size=4096):
        """Прочитать до `size` байт; пустые байты - конец потока."""
        raise PlayerError("источник не реализует read()")

    def metadata(self):
        """Название станции и трека, если источник их знает."""
        return {}

    def close(self):
        """Освободить ресурсы."""
        return None
