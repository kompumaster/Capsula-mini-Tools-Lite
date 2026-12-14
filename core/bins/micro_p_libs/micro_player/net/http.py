"""HTTP/1.1 GET с потоковым чтением.

Плееру нужен GET, а не POST: тело читается кусками, без буферизации
всего ответа. Поддерживаются `Content-Length`, `Transfer-Encoding:
chunked`, чтение до закрытия, редиректы и строка статуса `ICY`.

`Response` умеет работать в двух режимах:

- блокирующем (по умолчанию) - для загрузки плейлистов и разовых
  запросов, где ожидание короткое и не влияет на звук;
- неблокирующем (`set_nonblocking(True)`) - для живых аудиопотоков:
  `read()` возвращает только уже пришедшие байты, а при их отсутствии
  возвращает `b""` и выставляет `waiting=True`.
"""

import errno
import socket
import ssl
import time

try:
    import uselect as _select
except ImportError:
    import select as _select

from micro_player.errors import (FormatError, HttpError, NetworkError,
                                OpenTimeoutError, PlayerError)
from micro_player.url import DEFAULT_PORTS, join, parse

DEFAULT_TIMEOUT = 10.0
READ_CHUNK = 4096
MAX_HEAD = 65536
USER_AGENT = "micro_player/0.15"

_EAGAIN = getattr(errno, "EAGAIN", 11)
_EWOULDBLOCK = getattr(errno, "EWOULDBLOCK", _EAGAIN)
_EINPROGRESS = getattr(errno, "EINPROGRESS", 115)
_EALREADY = getattr(errno, "EALREADY", 114)
_EISCONN = getattr(errno, "EISCONN", 106)
_POLLIN = getattr(_select, "POLLIN", 1)
_POLLOUT = getattr(_select, "POLLOUT", 4)
_POLLERR = getattr(_select, "POLLERR", 8)
_POLLHUP = getattr(_select, "POLLHUP", 16)


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise PlayerError("{} должен быть непустой строкой".format(name))
    return value


def _errno(exc):
    value = getattr(exc, "errno", None)
    if value is None:
        args = getattr(exc, "args", ())
        if args and isinstance(args[0], int):
            value = args[0]
    return value


def _would_block(exc):
    name = type(exc).__name__
    if name in ("SSLWantReadError", "SSLWantWriteError"):
        return True
    code = _errno(exc)
    return code in (_EAGAIN, _EWOULDBLOCK)


def _net_error(exc, prefix="сеть"):
    timeout = getattr(socket, "timeout", None)
    code = _errno(exc)
    is_timeout = bool(timeout is not None and isinstance(exc, timeout))
    if code == getattr(errno, "ETIMEDOUT", 110):
        is_timeout = True
    if is_timeout:
        return OpenTimeoutError("{}: таймаут".format(prefix))
    return NetworkError("{}: {}".format(prefix, exc))


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    monotonic = getattr(time, "monotonic", None)
    if monotonic is not None:
        return int(monotonic() * 1000)
    return 0


def _poll_ready(sock, mask):
    try:
        poller = _select.poll()
        poller.register(sock, mask)
        return bool(poller.poll(0))
    except Exception:
        return False


def _socket_error(sock):
    option = getattr(socket, "SO_ERROR", None)
    getter = getattr(sock, "getsockopt", None)
    if option is None or not callable(getter):
        return 0
    try:
        value = getter(socket.SOL_SOCKET, option)
    except Exception:
        return 0
    if isinstance(value, (bytes, bytearray)):
        if not value:
            return 0
        value = value[0]
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _resolve(host, port):
    try:
        infos = socket.getaddrinfo(host, port)
    except OSError as exc:
        raise _net_error(exc)
    if not infos:
        raise NetworkError("сеть: адрес {} не найден".format(host))
    chosen = infos[0]
    for info in infos:
        if info[0] == socket.AF_INET:
            chosen = info
            break
    return chosen


def _check_header(name, value):
    if not isinstance(name, str) or not name.strip():
        raise PlayerError("неверное имя заголовка")
    text = str(value)
    if "\r" in text or "\n" in text or "\r" in name or "\n" in name:
        raise PlayerError("неверный заголовок {}".format(name))
    return name, text


def _host_header(url):
    host = url.host
    if ":" in host and not host.startswith("["):
        host = "[{}]".format(host)
    if url.explicit_port or url.port != DEFAULT_PORTS.get(url.scheme):
        host += ":{:d}".format(url.port)
    return host


def build_request(url, headers=None, method="GET"):
    """Собрать GET-запрос; `url` - строка или `Url`."""
    url = parse(url)
    path = url.path + ("?" + url.query if url.query else "")
    names = {name.lower() for name in (headers or {})}
    lines = [
        "{} {} HTTP/1.1".format(method, path),
        "Host: {}".format(_host_header(url)),
        "Connection: close",
    ]
    if "accept" not in names:
        lines.append("Accept: */*")
    if "icy-metadata" not in names:
        lines.append("Icy-MetaData: 1")
    if "user-agent" not in names:
        lines.append("User-Agent: {}".format(USER_AGENT))
    for name, value in (headers or {}).items():
        name, text = _check_header(name, value)
        lines.append("{}: {}".format(name, text))
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def _parse_head(head):
    lines = head.split(b"\r\n")
    if not lines or not lines[0]:
        raise PlayerError("HTTP: пустой ответ")
    parts = lines[0].split(b" ", 2)
    if len(parts) < 2:
        raise PlayerError("HTTP: неверная строка статуса")
    if parts[0] == b"ICY" or parts[0].startswith(b"HTTP/"):
        try:
            status = int(parts[1].decode())
        except (ValueError, AttributeError):
            raise PlayerError("HTTP: неверный код статуса")
    else:
        raise PlayerError("HTTP: неверная строка статуса")
    headers = {}
    for line in lines[1:]:
        if not line:
            continue
        if b":" not in line:
            raise PlayerError("HTTP: неверный заголовок")
        name, value = line.split(b":", 1)
        headers[name.strip().lower().decode(
            "utf-8", "replace")] = value.strip().decode("utf-8", "replace")
    return status, headers


def _connect(host, port, timeout):
    chosen = _resolve(host, port)
    try:
        sock = socket.socket(chosen[0], chosen[1], chosen[2])
    except OSError as exc:
        raise _net_error(exc)
    try:
        sock.settimeout(timeout)
        sock.connect(chosen[4])
    except OSError as exc:
        try:
            sock.close()
        except Exception:
            pass
        raise _net_error(exc)
    return sock


def _secure(sock, host):
    try:
        context = ssl.create_default_context()
        return context.wrap_socket(sock, server_hostname=host)
    except AttributeError:
        return ssl.wrap_socket(sock, server_hostname=host)


def _send_all(sock, data):
    sent = 0
    while sent < len(data):
        try:
            count = sock.send(data[sent:])
        except OSError as exc:
            raise _net_error(exc)
        if not count:
            raise NetworkError("соединение закрыто при отправке")
        sent += count


def _recv(sock):
    try:
        return sock.recv(READ_CHUNK)
    except OSError as exc:
        if _would_block(exc):
            return None
        raise _net_error(exc)


def _read_head(sock):
    data = bytearray()
    while True:
        marker = data.find(b"\r\n\r\n")
        if marker >= 0:
            return bytes(data[:marker]), bytes(data[marker + 4:])
        if len(data) > MAX_HEAD:
            raise PlayerError("HTTP: заголовки слишком большие")
        chunk = _recv(sock)
        if chunk is None:
            continue
        if not chunk:
            raise NetworkError("HTTP: соединение закрыто без ответа")
        data.extend(chunk)


class Response:
    """Тело ответа по частям: `read()` до `b""`."""

    def __init__(self, sock, status, headers, rest=b"", url=None,
                 nonblocking=False):
        self._sock = sock
        self.status = status
        self.headers = headers
        self.url = url
        self._buffer = bytearray(rest)
        self._pos = 0
        self._eof = False
        self._done = False
        self._waiting = False
        self.nonblocking = False
        self._timeout = None
        self._chunked = (
            headers.get("transfer-encoding", "").lower() == "chunked")
        self._chunk_left = None
        self._chunk_padding = False
        self._left = None
        if not self._chunked and "content-length" in headers:
            try:
                self._left = int(headers["content-length"])
            except ValueError:
                raise PlayerError("HTTP: неверный Content-Length")
        if nonblocking:
            self.set_nonblocking(True)

    @property
    def waiting(self):
        return self._waiting

    def header(self, name, default=None):
        return self.headers.get(str(name).lower(), default)

    def content_type(self):
        value = self.header("content-type", "")
        return value.split(";", 1)[0].strip().lower()

    def finite(self):
        """Ответ с известным концом: Content-Length или chunked."""
        return self._left is not None or self._chunked

    def set_timeout(self, seconds):
        if seconds is None or seconds <= 0:
            return
        self._timeout = float(seconds)
        if self.nonblocking:
            return
        try:
            self._sock.settimeout(self._timeout)
        except AttributeError:
            # MicroPython `SSLSocket` не всегда умеет settimeout.
            return
        except OSError as exc:
            raise _net_error(exc)

    def set_nonblocking(self, flag=True):
        """Переключить режим чтения тела; сокет уже открыт."""
        self.nonblocking = bool(flag)
        sock = self._sock
        if sock is None:
            return
        try:
            sock.setblocking(not self.nonblocking)
        except AttributeError:
            try:
                sock.settimeout(None if self.nonblocking else self._timeout)
            except Exception:
                pass
        except OSError:
            pass

    def _available(self):
        return len(self._buffer) - self._pos

    def _consume(self, count):
        self._pos += count
        if self._pos >= len(self._buffer):
            self._buffer = bytearray()
            self._pos = 0
        elif self._pos > READ_CHUNK and self._pos * 2 >= len(self._buffer):
            self._buffer = self._buffer[self._pos:]
            self._pos = 0

    def _fill(self):
        chunk = _recv(self._sock)
        if chunk is None:
            self._waiting = True
            return False
        self._waiting = False
        if not chunk:
            self._eof = True
            return False
        self._buffer.extend(chunk)
        return True

    def _line(self):
        while True:
            index = self._buffer.find(b"\r\n", self._pos)
            if index >= 0:
                line = bytes(self._buffer[self._pos:index])
                self._pos = index + 2
                if self._pos >= len(self._buffer):
                    self._buffer = bytearray()
                    self._pos = 0
                self._waiting = False
                return line
            if not self._fill():
                if self._waiting:
                    return None
                raise NetworkError("HTTP: обрыв chunked-ответа")

    def _take(self, count, limit):
        take = min(count, limit, self._available())
        data = bytes(self._buffer[self._pos:self._pos + take])
        self._consume(take)
        return data

    def _finish_padding(self):
        """Пропустить CRLF после данных chunked-чанка."""
        while self._available() < 2:
            if not self._fill():
                if self._waiting:
                    return False
                raise NetworkError("HTTP: обрыв чанка")
        self._consume(2)
        self._chunk_padding = False
        return True

    def _read_chunked(self, count):
        if self._chunk_padding:
            if not self._finish_padding():
                return b""
        if self._chunk_left is None:
            line = self._line()
            if line is None:
                return b""
            try:
                size = int(line.split(b";")[0].strip().decode(), 16)
            except ValueError:
                raise FormatError("HTTP: неверный размер чанка")
            if size == 0:
                self._done = True
                self._waiting = False
                return b""
            self._chunk_left = size
        if self._available() == 0:
            if not self._fill():
                if self._waiting:
                    return b""
                raise NetworkError("HTTP: обрыв чанка")
        if self._available() == 0:
            return b""
        data = self._take(count, self._chunk_left)
        self._chunk_left -= len(data)
        if self._chunk_left == 0:
            self._chunk_left = None
            self._chunk_padding = True
        self._waiting = False
        return data

    def _read_fixed(self, count):
        if self._left <= 0:
            self._done = True
            self._waiting = False
            return b""
        while self._available() == 0:
            if not self._fill():
                if self._waiting:
                    return b""
                raise NetworkError("HTTP: короткий ответ")
        data = self._take(count, self._left)
        self._left -= len(data)
        self._waiting = False
        return data

    def _read_until_eof(self, count):
        if self._available() == 0:
            if not self._fill():
                if self._waiting:
                    return b""
                self._done = True
                self._waiting = False
                return b""
        if self._available() == 0:
            self._done = True
            self._waiting = False
            return b""
        data = self._take(count, self._available())
        self._waiting = False
        return data

    def read(self, count=READ_CHUNK):
        """Следующий кусок тела; пустые bytes - конец или ожидание."""
        if self._done:
            self._waiting = False
            return b""
        if self._chunked:
            return self._read_chunked(count)
        if self._left is not None:
            return self._read_fixed(count)
        return self._read_until_eof(count)

    def read_all(self, limit=8 * 1024 * 1024):
        data = bytearray()
        while True:
            chunk = self.read()
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) > limit:
                raise PlayerError("HTTP: ответ слишком большой")

    def close(self):
        sock = self._sock
        self._sock = None
        self._done = True
        self._waiting = False
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def start(url, headers=None, timeout=DEFAULT_TIMEOUT,
          max_redirects=5, nonblocking=False):
    """Отправить GET и вернуть `Response` после заголовков."""
    current = parse(url)
    redirects = 0
    while True:
        sock = _connect(current.host, current.port, timeout)
        try:
            if current.secure:
                try:
                    sock = _secure(sock, current.host)
                except PlayerError:
                    raise
                except Exception as exc:
                    raise NetworkError("TLS: {}".format(exc))
            _send_all(sock, build_request(current, headers))
            head, rest = _read_head(sock)
            status, reply = _parse_head(head)
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise
        if status in (301, 302, 303, 307, 308):
            location = reply.get("location")
            if not location:
                sock.close()
                raise PlayerError("HTTP: редирект без Location")
            try:
                sock.close()
            except Exception:
                pass
            redirects += 1
            if redirects > max_redirects:
                raise PlayerError("HTTP: слишком много редиректов")
            current = parse(join(current, location))
            continue
        return Response(sock, status, reply, rest, current,
                        nonblocking=nonblocking)


class HttpConnect:
    """Пошаговое неблокирующее подключение и чтение заголовков.

    `step()` либо возвращает `Response`, либо `None` - значит, ждём
    готовности сокета и нужно вызвать `step()` ещё раз на следующем
    шаге цикла. Исключения - это ошибки соединения или протокола.
    """

    def __init__(self, url, headers=None, timeout=DEFAULT_TIMEOUT,
                 max_redirects=5):
        self.current = parse(url)
        self.headers = headers
        self.timeout_ms = max(1, int(float(timeout) * 1000))
        self.max_redirects = max_redirects
        self.redirects = 0
        self._sock = None
        self._state = "new"
        self._deadline = 0
        self._data = b""
        self._sent = 0
        self._head = bytearray()

    def close(self):
        sock = self._sock
        self._sock = None
        self._state = "done"
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def _reset_connection(self):
        self.close()
        self._state = "new"
        self._deadline = 0
        self._data = b""
        self._sent = 0
        self._head = bytearray()

    def _timeout(self, now):
        if now >= self._deadline:
            raise OpenTimeoutError("сеть: таймаут")

    def _start(self, now):
        chosen = _resolve(self.current.host, self.current.port)
        try:
            sock = socket.socket(chosen[0], chosen[1], chosen[2])
        except OSError as exc:
            raise _net_error(exc)
        try:
            sock.setblocking(False)
            try:
                sock.connect(chosen[4])
            except OSError as exc:
                code = _errno(exc)
                if code not in (_EINPROGRESS, _EALREADY, _EAGAIN,
                                _EWOULDBLOCK):
                    raise
            except BlockingIOError:
                pass
        except Exception as exc:
            try:
                sock.close()
            except Exception:
                pass
            raise _net_error(exc)
        self._sock = sock
        self._deadline = now + self.timeout_ms
        self._state = "connecting"

    def _wrap_tls(self):
        sock = self._sock
        context = None
        creator = getattr(ssl, "create_default_context", None)
        if callable(creator):
            try:
                context = creator()
            except Exception as exc:
                raise NetworkError("TLS: {}".format(exc))
        if context is not None:
            try:
                tls = context.wrap_socket(
                    sock, server_hostname=self.current.host,
                    do_handshake_on_connect=False)
            except TypeError:
                # MicroPython: обёртка TLS умеет делать handshake только
                # в блокирующем режиме; ограничиваем ожидание.
                try:
                    sock.setblocking(True)
                    sock.settimeout(min(self.timeout_ms / 1000.0, 2.0))
                    tls = context.wrap_socket(
                        sock, server_hostname=self.current.host)
                except Exception as exc:
                    raise NetworkError("TLS: {}".format(exc))
                try:
                    tls.setblocking(False)
                except Exception:
                    pass
                self._sock = tls
                self._state = "send"
                return
            except Exception as exc:
                raise NetworkError("TLS: {}".format(exc))
            self._sock = tls
            try:
                tls.setblocking(False)
            except Exception:
                pass
            self._state = "handshake"
            return
        try:
            sock.setblocking(True)
            sock.settimeout(min(self.timeout_ms / 1000.0, 2.0))
            tls = ssl.wrap_socket(sock, server_hostname=self.current.host)
        except Exception as exc:
            raise NetworkError("TLS: {}".format(exc))
        try:
            tls.setblocking(False)
        except Exception:
            pass
        self._sock = tls
        self._state = "send"

    def step(self):
        while True:
            now = _now_ms()
            state = self._state
            if state == "done":
                return None
            if state == "new":
                self._start(now)
                continue
            if state == "connecting":
                sock = self._sock
                if not _poll_ready(
                        sock, _POLLOUT | _POLLERR | _POLLHUP):
                    self._timeout(now)
                    return None
                code = _socket_error(sock)
                if code:
                    raise NetworkError("сеть: ошибка соединения {}".format(code))
                if self.current.secure:
                    self._state = "tls"
                else:
                    self._state = "send"
                continue
            if state == "tls":
                self._wrap_tls()
                continue
            if state == "handshake":
                sock = self._sock
                try:
                    sock.do_handshake()
                except OSError as exc:
                    if _would_block(exc):
                        self._timeout(now)
                        return None
                    raise NetworkError("TLS: {}".format(exc))
                self._state = "send"
                continue
            if state == "send":
                sock = self._sock
                if not self._data:
                    self._data = build_request(self.current, self.headers)
                    self._sent = 0
                try:
                    count = sock.send(self._data[self._sent:])
                except OSError as exc:
                    if _would_block(exc):
                        self._timeout(now)
                        return None
                    raise _net_error(exc)
                if count is None:
                    self._timeout(now)
                    return None
                if not count:
                    raise NetworkError(
                        "соединение закрыто при отправке")
                self._sent += count
                if self._sent >= len(self._data):
                    self._state = "head"
                    self._head = bytearray()
                    continue
                self._timeout(now)
                return None
            # state == "head"
            sock = self._sock
            try:
                chunk = sock.recv(READ_CHUNK)
            except OSError as exc:
                if _would_block(exc):
                    self._timeout(now)
                    return None
                raise _net_error(exc)
            if chunk is None:
                self._timeout(now)
                return None
            if not chunk:
                raise NetworkError(
                    "HTTP: соединение закрыто без ответа")
            self._head.extend(chunk)
            marker = self._head.find(b"\r\n\r\n")
            if marker < 0:
                if len(self._head) > MAX_HEAD:
                    raise PlayerError("HTTP: заголовки слишком большие")
                self._timeout(now)
                return None
            head = bytes(self._head[:marker])
            rest = bytes(self._head[marker + 4:])
            status, reply = _parse_head(head)
            if status in (301, 302, 303, 307, 308):
                location = reply.get("location")
                if not location:
                    raise PlayerError("HTTP: редирект без Location")
                self.redirects += 1
                if self.redirects > self.max_redirects:
                    raise PlayerError("HTTP: слишком много редиректов")
                self.current = parse(join(self.current, location))
                self._reset_connection()
                continue
            sock = self._sock
            self._sock = None
            self._state = "done"
            return Response(sock, status, reply, rest, self.current,
                            nonblocking=True)


class IcyReader:
    """Вырезает блоки `icy-metaint` и собирает `StreamTitle`."""

    def __init__(self, response, metaint):
        if isinstance(metaint, bool) or not isinstance(metaint, int):
            raise PlayerError("icy-metaint должен быть целым")
        if metaint <= 0:
            raise PlayerError("icy-metaint должен быть больше нуля")
        self.response = response
        self.metaint = metaint
        self.metadata = {}
        self._left = metaint
        self._phase = "audio"
        self._meta_need = 0
        self._meta_block = bytearray()
        self.waiting = False

    def _apply_metadata(self):
        block = bytes(self._meta_block)
        text = block.decode("utf-8", "replace").strip("\x00 \r\n")
        for key, name in (("StreamTitle='", "title"),
                          ("StreamUrl='", "stream_url")):
            index = text.find(key)
            if index >= 0:
                start = index + len(key)
                end = text.find("';", start)
                if end < 0:
                    end = text.rfind("'")
                if end > start:
                    self.metadata[name] = text[start:end]

    def _waiting(self):
        return bool(getattr(self.response, "waiting", False))

    def read(self, count=READ_CHUNK):
        out = bytearray()
        while len(out) < count:
            if self._phase == "audio":
                if self._left <= 0:
                    self._phase = "size"
                    continue
                want = min(count - len(out), self._left)
                data = self.response.read(want)
                if not data:
                    if self._waiting():
                        self.waiting = True
                        break
                    self.waiting = False
                    return bytes(out)
                out.extend(data)
                self._left -= len(data)
                continue
            if self._phase == "size":
                head = self.response.read(1)
                if not head:
                    if self._waiting():
                        self.waiting = True
                        break
                    self.waiting = False
                    return bytes(out)
                size = head[0] * 16
                if size <= 0:
                    self._left = self.metaint
                    self._phase = "audio"
                    continue
                self._meta_need = size
                self._meta_block = bytearray()
                self._phase = "meta"
                continue
            # self._phase == "meta"
            need = self._meta_need - len(self._meta_block)
            if need > 0:
                part = self.response.read(min(need, 64))
                if not part:
                    if self._waiting():
                        self.waiting = True
                        break
                    self.waiting = False
                    return bytes(out)
                self._meta_block.extend(part)
                continue
            self._apply_metadata()
            self._meta_block = bytearray()
            self._meta_need = 0
            self._left = self.metaint
            self._phase = "audio"
        if out:
            self.waiting = False
        return bytes(out)
