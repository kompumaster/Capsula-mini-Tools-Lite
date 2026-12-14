"""HTTP-источник аудиопотока.

Один GET с потоковым чтением. ICY-метаданные вырезаются до декодера:
`read()` отдаёт только аудио, а `metadata()` - название трека и
станции для статуса.

Обрыв живого потока не завершает сеанс: источник закрывает соединение,
ждёт backoff и подключается заново. При этом `read()` не блокирует
вызывающий цикл: он возвращает `b""`, а `reconnecting=True` говорит
плееру, что это не конец потока.
"""

import time

from micro_player.config import PlayerConfig
from micro_player.errors import HttpError, NetworkError, PlayerError
from micro_player.net.http import HttpConnect, IcyReader, start
from micro_player.source.base import Source

MAX_BACKOFF_MS = 10000


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    monotonic = getattr(time, "monotonic", None)
    if monotonic is not None:
        return int(monotonic() * 1000)
    return 0


class HttpSource(Source):
    """Поток байтов по http/https с реконнектом."""

    def __init__(self, url, config=None, headers=None, clock=None,
                 response=None):
        self.url = str(url)
        self.config = config if config is not None else PlayerConfig()
        self.headers = dict(headers or {})
        self._clock = clock if clock is not None else _now_ms
        self._response = None
        self._reader = None
        self._metaint = 0
        self._finite = False
        self._closed = False
        self.profile = "stream"
        self._last_metadata = {}
        self.reconnecting = False
        self.waiting = False
        self.attempts = 0
        self.last_error = None
        self._next_try_ms = 0
        self._last_data_ms = self._clock()
        self._connect_attempt = None
        self.content_type = ""
        if response is not None:
            try:
                self._install(response)
            except Exception:
                try:
                    response.close()
                except Exception:
                    pass
                raise
        else:
            self.open()

    def open(self):
        return self._connect()

    def _connect(self):
        response = start(
            self.url,
            headers=self._headers(),
            timeout=self.config.open_timeout_ms / 1000.0)
        try:
            self._install(response)
        except Exception:
            try:
                response.close()
            except Exception:
                pass
            raise
        return self

    def _install(self, response):
        if response.status not in (200, 206):
            raise HttpError("HTTP: код {}".format(response.status), status=response.status)
        response.set_timeout(self.config.read_timeout_ms / 1000.0)
        response.set_nonblocking(True)
        self._response = response
        self._closed = False
        self._finite = response.finite()
        self.profile = "file" if self._finite else "stream"
        self.content_type = response.content_type()
        self._metaint = 0
        self._reader = None
        metaint = response.header("icy-metaint")
        if metaint:
            try:
                value = int(metaint)
            except ValueError:
                value = 0
            if value > 0:
                self._metaint = value
                self._reader = IcyReader(response, value)
        if self._reader is None:
            self._reader = response
        self.reconnecting = False
        self.waiting = False
        self._next_try_ms = 0
        self._last_data_ms = self._clock()

    def _headers(self):
        result = dict(self.headers)
        names = {name.lower() for name in result}
        if "user-agent" not in names:
            result["User-Agent"] = self.config.user_agent
        return result

    def read(self, size=4096):
        if self._closed:
            raise PlayerError("HTTP-источник закрыт")
        self.waiting = False
        if self.reconnecting and not self._retry():
            return b""
        try:
            data = self._reader.read(size)
        except PlayerError as exc:
            self._begin_reconnect(exc)
            return b""
        if data:
            self.attempts = 0
            self.waiting = False
            self._last_data_ms = self._clock()
            return data
        if getattr(self._reader, "waiting", False):
            self.waiting = True
            self._check_read_timeout()
            return b""
        if self._finite:
            self.waiting = False
            return b""
        self._begin_reconnect("поток закрыт")
        return b""

    def _check_read_timeout(self):
        limit = self.config.read_timeout_ms
        if limit <= 0:
            return
        if self._clock() - self._last_data_ms >= limit:
            self._begin_reconnect("таймаут чтения")

    def _retry(self):
        if self._connect_attempt is None:
            if self._clock() < self._next_try_ms:
                return False
            self._connect_attempt = HttpConnect(
                self.url, headers=self._headers(),
                timeout=self.config.open_timeout_ms / 1000.0)
        attempt = self._connect_attempt
        try:
            response = attempt.step()
        except Exception as exc:
            self._connect_attempt = None
            attempt.close()
            self._begin_reconnect(exc)
            return False
        if response is None:
            return False
        self._connect_attempt = None
        attempt.close()
        try:
            self._install(response)
        except Exception as exc:
            try:
                response.close()
            except Exception:
                pass
            self._begin_reconnect(exc)
            return False
        return True

    def _begin_reconnect(self, reason):
        self._close_connection()
        self.waiting = False
        self.reconnecting = True
        self.last_error = str(reason) or "обрыв потока"
        self.attempts += 1
        limit = self.config.reconnect_max
        if limit and self.attempts > limit:
            self.reconnecting = False
            raise PlayerError(
                "поток не восстановился: {}".format(self.last_error))
        delay = self.config.reconnect_ms
        if delay > 0:
            shift = self.attempts - 1
            while shift > 0 and delay < MAX_BACKOFF_MS:
                delay *= 2
                shift -= 1
            if delay > MAX_BACKOFF_MS:
                delay = MAX_BACKOFF_MS
        self._next_try_ms = self._clock() + delay

    def metadata(self):
        data = dict(self._last_metadata)
        response = self._response
        if response is not None:
            name = response.header("icy-name")
            if name:
                data["station"] = name
            bitrate = response.header("icy-br")
            if bitrate and bitrate.isdigit():
                data["bitrate"] = int(bitrate)
            for header, key in (
                    ("icy-description", "description"),
                    ("icy-genre", "genre"),
                    ("icy-url", "station_url")):
                value = response.header(header)
                if value:
                    data[key] = value
        if isinstance(self._reader, IcyReader):
            data.update(self._reader.metadata)
        self._last_metadata = dict(data)
        return data

    def close(self):
        self._closed = True
        self.reconnecting = False
        self._close_connection()

    def _close_connection(self):
        attempt = self._connect_attempt
        self._connect_attempt = None
        if attempt is not None:
            try:
                attempt.close()
            except Exception:
                pass
        response = self._response
        self._response = None
        self._reader = None
        self._metaint = 0
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
