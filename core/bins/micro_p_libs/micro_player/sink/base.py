"""Базовый интерфейс приёмника PCM.

Приёмник открывается под конкретные частоту и каналы. Смена формата
на лету не поддерживается: плеер переоткрывает приёмник.
"""

from micro_player.errors import PlayerError


class Sink:
    """Вывод PCM `s16le`."""

    def open(self, rate, channels):
        """Подготовить вывод; занятый приёмник - `PlayerError`."""
        raise PlayerError("приёмник не реализует open()")

    def write(self, pcm):
        """Записать порцию PCM; вернуть число байт."""
        raise PlayerError("приёмник не реализует write()")

    def close(self):
        """Закрыть вывод, дав доиграть буфер."""
        return None

    def stop(self):
        """Оборвать вывод немедленно.

        Для `pacat` это `kill`: `close()` ждёт слива до 5 секунд и
        не подходит для освобождения динамика перед TTS.
        """
        return self.close()

    def pause(self):
        """Пауза, если поддерживается; `True` при успехе."""
        return False

    def resume(self):
        """Продолжить после паузы; `True` при успехе."""
        return False
