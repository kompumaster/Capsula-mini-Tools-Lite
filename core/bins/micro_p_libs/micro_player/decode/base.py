"""Базовый интерфейс декодера.

Декодер получает байты контейнера или потока и отдаёт PCM `s16le`.
Он же сообщает частоту и число каналов: до первого кадра они могут
быть неизвестны.
"""

from micro_player.errors import PlayerError


class Decoder:
    """Потоковый декодер в PCM."""

    format = None

    def open(self):
        """Подготовить состояние; вызывается перед первым `feed()`."""
        return self

    def feed(self, data):
        """Добавить байты потока."""
        raise PlayerError("декодер не реализует feed()")

    def read(self, max_bytes=16384):
        """Забрать готовый PCM; пустые байты - данных пока нет."""
        raise PlayerError("декодер не реализует read()")

    def flush(self):
        """Завершить поток: отдать остаток, если он есть."""
        return None

    def rate(self):
        return 0

    def channels(self):
        return 0

    def close(self):
        return None
