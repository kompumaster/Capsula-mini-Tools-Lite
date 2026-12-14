"""Ошибки micro_asr."""


class AsrError(Exception):
    """Ошибка библиотеки: настройки, аудио, движок, сеть."""


class AsrCancelled(AsrError):
    """Захват звука отменён вызывающим кодом."""
