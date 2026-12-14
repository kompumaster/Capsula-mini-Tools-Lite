"""Ошибки медиаплеера и их категории для протокола сервиса."""


class PlayerError(Exception):
    """Ошибка открытия, декодирования, сети или вывода звука."""

    kind = "player"

    def __init__(self, message="", kind=None):
        super().__init__(message)
        self.kind = kind or self.__class__.kind


class NetworkError(PlayerError):
    """Сетевая ошибка: DNS, connect, TLS, сброс, таймаут чтения."""

    kind = "network"


class OpenTimeoutError(NetworkError):
    """Истекло время открытия потока."""

    kind = "timeout"


class HttpError(PlayerError):
    """HTTP-ответ с неожиданным кодом."""

    kind = "http"

    def __init__(self, message="", status=None):
        PlayerError.__init__(self, message)
        self.status = status


class FormatError(PlayerError):
    """Формат или плейлист не поддерживается."""

    kind = "format"


class DecoderError(PlayerError):
    """Ошибка декодера."""

    kind = "decoder"


class StreamClosedError(PlayerError):
    """Поток завершился до готовности."""

    kind = "closed"
