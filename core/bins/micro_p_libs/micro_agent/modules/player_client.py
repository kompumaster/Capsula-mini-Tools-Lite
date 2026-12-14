"""UDP-клиент сервиса micro_player.

`play/prepare/release/stop/resume` отправляются без ожидания;
`suspend` ждёт ответ, чтобы перед ack/TTS точно освободить pacat.
Статус опрашивается неблокирующе, чтобы цикл агента не ждал насос
плеера.
"""

import socket
import time

from micro_agent.errors import AgentError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8767
DEFAULT_STATUS_MS = 200
DEFAULT_TIMEOUT = 2.0
MAX_BYTES = 2048
MIN_LOST_MS = 1000
OPEN_GRACE_MS = 20000
_HEX = "0123456789ABCDEF"


def _hex_value(char):
    code = ord(char)
    if 0x30 <= code <= 0x39:
        return code - 0x30
    if 0x41 <= code <= 0x46:
        return code - 0x41 + 10
    if 0x61 <= code <= 0x66:
        return code - 0x61 + 10
    return -1


def decode_field(value):
    """Декодировать percent-encoded UTF-8 поле статуса."""
    if not isinstance(value, str):
        return ""
    data = bytearray()
    index = 0
    length = len(value)
    while index < length:
        char = value[index]
        if char == "%" and index + 2 < length:
            high = _hex_value(value[index + 1])
            low = _hex_value(value[index + 2])
            if high >= 0 and low >= 0:
                data.append(high * 16 + low)
                index += 3
                continue
        data.extend(char.encode("utf-8"))
        index += 1
    try:
        return bytes(data).decode("utf-8", "replace")
    except Exception:
        return ""


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    return int(time.monotonic() * 1000)


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _bool(value):
    return str(value).strip() in ("1", "true", "yes", "on")


def _sockaddr(host, port):
    try:
        infos = socket.getaddrinfo(
            host, port, socket.AF_INET, socket.SOCK_DGRAM)
        return infos[0][-1]
    except Exception:
        return (host, port)


def _empty_status():
    return {
        "state": "unknown",
        "url": None,
        "station": None,
        "title": None,
        "rate": 0,
        "channels": 0,
        "buffered_ms": 0,
        "underruns": 0,
        "reconnect": False,
        "finished": False,
        "suspended": False,
        "mode": None,
        "error": None,
        "error_kind": None,
        "service_lost": False,
    }


def parse_status(text):
    """Разобрать строку `status ...`; ошибка может содержать пробелы."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    text = str(text).strip()
    if not text.startswith("status "):
        raise AgentError("не статус: {}".format(text))
    body = text[7:]
    marker = body.find(" error=")
    if marker >= 0:
        head = body[:marker]
        error = body[marker + 7:]
    else:
        head = body
        error = ""
    info = _empty_status()
    for token in head.split(" "):
        if not token or "=" not in token:
            continue
        name, value = token.split("=", 1)
        if name in ("state", "mode", "error_kind"):
            info[name] = None if value == "-" else value
        elif name in ("url", "station"):
            info[name] = None if value == "-" else value
        elif name == "title":
            info[name] = (None if value == "-" or not value
                          else decode_field(value))
        elif name in ("rate", "channels", "buffered_ms", "underruns"):
            info[name] = _int(value)
        elif name in ("reconnect", "finished", "suspended"):
            info[name] = _bool(value)
    info["error"] = error or None
    return info


class PlayerClient:
    """Клиент сервиса micro_player."""

    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT,
                 sock=None, address=None, status_ms=DEFAULT_STATUS_MS,
                 log=None):
        self.host = str(host)
        self.port = _int(port, 0)
        if not self.host:
            raise AgentError("пустой host плеера")
        if self.port < 1 or self.port > 65535:
            raise AgentError("порт плеера вне диапазона")
        self.status_ms = max(0, _int(status_ms, 0))
        self.log = log
        self._sock = sock
        self._address = address
        self._opened = False
        self._last_status = -self.status_ms
        self._pending = False
        self._pending_since = 0
        self._service_lost = False
        self._busy_until = 0
        self._status = _empty_status()

    def open(self):
        if self._opened:
            return self
        if self._sock is None:
            try:
                self._sock = socket.socket(
                    socket.AF_INET, socket.SOCK_DGRAM)
                self._sock.setblocking(False)
                self._address = _sockaddr(self.host, self.port)
            except Exception as exc:
                self._sock = None
                self._address = None
                raise AgentError("плеер: {}".format(exc))
        elif self._address is None:
            self._address = _sockaddr(self.host, self.port)
        self._opened = True
        return self

    def close(self):
        sock = self._sock
        self._sock = None
        self._address = None
        self._opened = False
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        return True

    def _need(self):
        if not self._opened or self._sock is None \
                or self._address is None:
            raise AgentError("клиент плеера не открыт")
        return self._sock

    def _send(self, text):
        sock = self._need()
        try:
            sock.sendto(text.encode("utf-8"), self._address)
            return True
        except Exception as exc:
            raise AgentError("плеер: {}".format(exc))

    def _open_grace(self):
        """Дать сервису время открыть поток без ложного service_lost."""
        until = _now_ms() + OPEN_GRACE_MS
        if until > self._busy_until:
            self._busy_until = until

    def play(self, url):
        if not isinstance(url, str) or not url.strip():
            raise AgentError("пустой URL")
        self._send("play " + url.strip())
        self._open_grace()
        return True

    def prepare(self, url):
        if not isinstance(url, str) or not url.strip():
            raise AgentError("пустой URL")
        self._send("prepare " + url.strip())
        self._open_grace()
        return True

    def release(self):
        self._send("release")
        return True

    def stop(self):
        self._send("stop")
        return True

    def resume(self):
        self._send("resume")
        self._open_grace()
        return True

    def suspend(self, duration_ms=None, timeout=DEFAULT_TIMEOUT):
        text = "suspend"
        if duration_ms is not None:
            text += " " + str(int(duration_ms))
        self._send(text)
        line = self._wait_reply(timeout)
        return bool(line and line.startswith("ok"))

    def ping(self, timeout=DEFAULT_TIMEOUT):
        self._send("ping")
        return self._wait_reply(timeout) == "ok pong"

    def _handle(self, text):
        if text.startswith("status "):
            try:
                info = parse_status(text)
            except AgentError:
                return
            info["service_lost"] = False
            self._status = info
            self._pending = False
            self._service_lost = False

    def _read_nowait(self):
        sock = self._sock
        if sock is None:
            return None
        try:
            data, _ = sock.recvfrom(MAX_BYTES)
        except Exception:
            return None
        return data.decode("utf-8", "replace").strip()

    def _wait_reply(self, timeout):
        sock = self._sock
        if sock is None:
            return None
        try:
            sock.settimeout(timeout)
        except Exception:
            pass
        deadline = _now_ms() + int(timeout * 1000)
        try:
            while _now_ms() <= deadline:
                try:
                    data, _ = sock.recvfrom(MAX_BYTES)
                except Exception:
                    return None
                text = data.decode("utf-8", "replace").strip()
                self._service_lost = False
                self._handle(text)
                if text.startswith("ok ") or text.startswith("err "):
                    return text
            return None
        finally:
            try:
                sock.setblocking(False)
            except Exception:
                pass

    def poll(self, now_ms=None):
        """Отправить запрос статуса и забрать готовые ответы."""
        now = _now_ms() if now_ms is None else int(now_ms)
        if (self._opened and not self._pending
                and now - self._last_status >= self.status_ms):
            try:
                self._send("status")
                self._last_status = now
                self._pending = True
                self._pending_since = now
            except AgentError:
                pass
        while True:
            text = self._read_nowait()
            if text is None:
                break
            self._handle(text)
        limit = self.status_ms * 5
        if limit < MIN_LOST_MS:
            limit = MIN_LOST_MS
        if self._pending and now - self._pending_since > limit:
            if now < self._busy_until:
                return self._status
            self._pending = False
            if not self._service_lost:
                self._service_lost = True
                info = dict(self._status)
                info["service_lost"] = True
                self._status = info
        return self._status

    def status(self):
        return dict(self._status)

    def info(self):
        return {
            "host": self.host,
            "port": self.port,
            "opened": self._opened,
            "pending": self._pending,
            "service_lost": self._service_lost,
            "state": self._status.get("state"),
        }
