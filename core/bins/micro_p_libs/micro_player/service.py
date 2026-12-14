"""Сервис micro_player: один Player в отдельном процессе.

Протокол - текстовые UDP-команды на loopback. Сервис не знает про
каталог и станции: агент присылает URL, сервис играет и отдаёт
статус.
"""

import time

try:
    import uselect as _select
except ImportError:
    import select as _select

import socket

from micro_player.config import PlayerConfig
from micro_player.player import Player
from micro_player.resolver import MediaOpener

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8767
MAX_BYTES = 1024
REOPEN_AFTER_MS = 3000
TITLE_LIMIT_BYTES = 160
_HEX = "0123456789ABCDEF"


class ServiceError(Exception):
    """Ошибка команды или плеера."""


def encode_field(value, limit=TITLE_LIMIT_BYTES):
    """Percent-кодировать UTF-8 строку для поля статуса без пробелов."""
    if not isinstance(value, str) or not value:
        return ""
    chars = []
    used = 0
    for char in value:
        raw = char.encode("utf-8")
        if limit and used + len(raw) > limit:
            break
        used += len(raw)
        for byte in raw:
            if ((0x30 <= byte <= 0x39) or (0x41 <= byte <= 0x5A)
                    or (0x61 <= byte <= 0x7A)
                    or byte in (0x2E, 0x5F, 0x7E)):
                chars.append(chr(byte))
            else:
                chars.append("%")
                chars.append(_HEX[byte >> 4])
                chars.append(_HEX[byte & 0x0F])
    return "".join(chars)


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    return int(time.monotonic() * 1000)


def _elapsed_ms(start_ms, now_ms):
    ticks_diff = getattr(time, "ticks_diff", None)
    if ticks_diff is not None:
        try:
            return int(ticks_diff(now_ms, start_ms))
        except Exception:
            pass
    return max(0, int(now_ms) - int(start_ms))


def _speaker_sink(config):
    from micro_player.sink.speaker import SpeakerSink
    return SpeakerSink(sink=config.sink,
                       latency_msec=config.latency_msec)


def _player(config, sink):
    return Player(config, sink=sink)


class PlayerService:
    """Один Player и его состояние без сокетов."""

    def __init__(self, config=None, opener=None, sink_factory=None,
                 player_factory=None, opener_factory=None):
        self.config = config if config is not None else PlayerConfig()
        self.opener = opener
        if opener_factory is not None:
            self.opener_factory = opener_factory
        elif opener is not None:
            self.opener_factory = None
        else:
            self.opener_factory = MediaOpener
        self.sink_factory = sink_factory or _speaker_sink
        self.player_factory = player_factory or _player
        self.player = None
        self._opening = None
        self._opening_hold = False
        self.url = None
        self.state = "idle"
        self.error = None
        self.error_kind = None
        self.suspended = False
        self.mode = None
        self.resume_url = None
        self._suspended_at_ms = None

    # --- управление -------------------------------------------------

    def _close_player(self):
        player = self.player
        self.player = None
        if player is not None:
            try:
                player.stop()
            except Exception:
                pass

    def _current_format(self):
        player = self.player
        if player is None:
            return None
        try:
            status = player.status()
        except Exception:
            return None
        if isinstance(status, dict):
            value = status.get("format")
            if isinstance(value, str):
                return value
        return None

    def _close_opening(self):
        opening = self._opening
        self._opening = None
        self._opening_hold = False
        if opening is not None:
            closer = getattr(opening, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass

    def play(self, url):
        return self._start(url, False)

    def prepare(self, url):
        """Открыть поток и наполнить буфер без вывода звука."""
        return self._start(url, True)

    def _start(self, url, hold):
        if not isinstance(url, str) or not url.strip():
            raise ServiceError("пустой URL")
        url = url.strip()
        self._close_opening()
        self._close_player()
        self.url = url
        self.resume_url = url
        self.suspended = False
        self.mode = None
        self._suspended_at_ms = None
        self.error = None
        self.error_kind = None
        self.state = "opening"
        if self.opener_factory is None:
            # Совместимый синхронный путь для внедрённого opener-функции.
            source = None
            try:
                source, decoder = self.opener(url, self.config)
                sink = self.sink_factory(self.config)
                player = self.player_factory(self.config, sink)
                if hold:
                    player.open(url, source, decoder, hold=True)
                else:
                    player.open(url, source, decoder)
            except Exception as exc:
                if source is not None:
                    try:
                        source.close()
                    except Exception:
                        pass
                self.player = None
                self.state = "error"
                self.error = str(exc) or exc.__class__.__name__
                self.error_kind = getattr(exc, "kind", "player")
                raise ServiceError(self.error)
            self.player = player
            self.state = "opening"
            return True
        try:
            opening = self.opener_factory(url, self.config)
        except Exception as exc:
            self.player = None
            self.state = "error"
            self.error = str(exc) or exc.__class__.__name__
            self.error_kind = getattr(exc, "kind", "player")
            raise ServiceError(self.error)
        self._opening = opening
        self._opening_hold = bool(hold)
        return True

    def release(self):
        """Разрешить вывод подготовленного потока."""
        if self.player is None:
            return False
        try:
            return bool(self.player.release())
        except Exception:
            return False

    def stop(self):
        self._close_opening()
        self._close_player()
        self.url = None
        self.resume_url = None
        self.suspended = False
        self.mode = None
        self._suspended_at_ms = None
        self.error = None
        self.error_kind = None
        self.state = "idle"
        return True

    def suspend(self, duration_ms=None):
        if self.player is None:
            return False
        self.resume_url = self.url
        fmt = self._current_format()
        reopen = fmt == "flac" or (
            duration_ms is not None and duration_ms > REOPEN_AFTER_MS)
        if reopen:
            self._close_player()
            self.mode = "reopen"
        else:
            try:
                kept = bool(self.player.suspend(close_source=False))
            except Exception:
                kept = False
            if kept:
                self.mode = "keep"
            else:
                self._close_player()
                self.mode = "reopen"
        self.suspended = True
        self.state = "suspended"
        self._suspended_at_ms = _now_ms()
        return True

    def resume(self):
        if not self.suspended:
            return False
        mode = self.mode
        url = self.resume_url or self.url
        started = self._suspended_at_ms
        self.suspended = False
        self.mode = None
        self._suspended_at_ms = None
        if not url:
            self.state = "idle"
            return False
        if mode == "keep" and self.player is not None:
            stale = bool(
                started is not None
                and _elapsed_ms(started, _now_ms()) > REOPEN_AFTER_MS)
            if not stale:
                try:
                    self.player.resume()
                    self.state = self.status()["state"]
                    return True
                except Exception:
                    self._close_player()
            else:
                self._close_player()
        try:
            self.play(url)
            return True
        except ServiceError:
            return False

    def pump(self, now_ms=None):
        if self._opening is not None:
            now = _now_ms() if now_ms is None else int(now_ms)
            opening = self._opening
            try:
                result = opening.step(now)
            except Exception as exc:
                self._opening = None
                self._opening_hold = False
                closer = getattr(opening, "close", None)
                if callable(closer):
                    try:
                        closer()
                    except Exception:
                        pass
                self.player = None
                self.state = "error"
                self.error = str(exc) or exc.__class__.__name__
                self.error_kind = getattr(exc, "kind", "player")
                return self.status()
            if result is None:
                return self.status()
            hold = self._opening_hold
            self._opening = None
            self._opening_hold = False
            source, decoder = result
            try:
                sink = self.sink_factory(self.config)
                player = self.player_factory(self.config, sink)
                if hold:
                    player.open(self.url, source, decoder, hold=True)
                else:
                    player.open(self.url, source, decoder)
            except Exception as exc:
                try:
                    source.close()
                except Exception:
                    pass
                closer = getattr(opening, "close", None)
                if callable(closer):
                    try:
                        closer()
                    except Exception:
                        pass
                self.player = None
                self.state = "error"
                self.error = str(exc) or exc.__class__.__name__
                self.error_kind = getattr(exc, "kind", "player")
                return self.status()
            closer = getattr(opening, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass
            self.player = player
            self.state = "opening"
        player = self.player
        if player is None:
            return self.status()
        try:
            player.pump(now_ms)
        except Exception as exc:
            self.error = str(exc) or exc.__class__.__name__
            self.error_kind = getattr(exc, "kind", "player")
            self._close_player()
            self.state = "error"
            return self.status()
        status = player.status()
        if status.get("state") == "playing":
            self.error = None
            self.error_kind = None
            self.state = "playing"
        elif status.get("state") == "ready":
            self.error = None
            self.error_kind = None
            self.state = "ready"
        elif status.get("finished"):
            self.state = "idle"
        return self.status()

    # --- состояние --------------------------------------------------

    def status(self):
        player = self.player
        player_status = player.status() if player is not None else None
        if self.suspended:
            state = "suspended"
        elif player_status is not None:
            state = player_status.get("state", self.state)
        else:
            state = self.state
        info = {
            "state": state,
            "url": self.url,
            "station": None,
            "title": None,
            "rate": 0,
            "channels": 0,
            "buffered_ms": 0,
            "underruns": 0,
            "reconnect": 0,
            "finished": False,
            "error": self.error,
            "error_kind": self.error_kind,
            "suspended": self.suspended,
            "mode": self.mode,
            "player": player_status,
        }
        if player_status is not None:
            title = player_status.get("title")
            if isinstance(title, str) and title.strip():
                info["title"] = title
            for name in ("rate", "channels", "buffered_ms", "underruns",
                         "reconnect", "finished", "error"):
                if name in player_status:
                    info[name] = player_status[name]
        return info

    def close(self):
        self._close_opening()
        self._close_player()
        self.state = "idle"


def parse(text):
    """Разобрать строку команды."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if not isinstance(text, str):
        raise ServiceError("команда должна быть строкой")
    text = text.strip()
    if not text:
        raise ServiceError("пустая команда")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ServiceError("команда длиннее {} байт".format(MAX_BYTES))
    parts = text.split(" ", 1)
    command = parts[0].lower()
    argument = parts[1].strip() if len(parts) > 1 else ""
    if command == "play":
        if not argument:
            raise ServiceError("формат: play <url>")
        return {"type": "play", "url": argument}
    if command == "prepare":
        if not argument:
            raise ServiceError("формат: prepare <url>")
        return {"type": "prepare", "url": argument}
    if command == "suspend":
        if not argument:
            return {"type": "suspend", "duration_ms": None}
        try:
            value = int(argument)
        except ValueError:
            raise ServiceError("suspend: не целое число")
        if value < 0:
            raise ServiceError("suspend: отрицательное время")
        return {"type": "suspend", "duration_ms": value}
    if command in ("release", "stop", "resume", "status", "ping",
                   "shutdown"):
        if argument:
            raise ServiceError("{} не принимает аргументов".format(command))
        return {"type": command}
    raise ServiceError("неизвестная команда: {}".format(command))


def format_status(info):
    """Статус одной строкой; `error` идёт последним."""
    player = info.get("player") or {}
    values = {
        "state": info.get("state"),
        "url": info.get("url") or "-",
        "station": info.get("station") or "-",
        "title": encode_field(info.get("title") or "") or "-",
        "rate": info.get("rate", 0),
        "channels": info.get("channels", 0),
        "buffered_ms": info.get("buffered_ms", 0),
        "underruns": info.get("underruns", 0),
        "reconnect": 1 if info.get("reconnect") else 0,
        "finished": 1 if info.get("finished") else 0,
        "suspended": 1 if info.get("suspended") else 0,
        "mode": info.get("mode") or "-",
        "error_kind": info.get("error_kind") or "-",
    }
    parts = ["status", "state=" + str(values["state"]),
             "url=" + str(values["url"])]
    for name in ("station", "title", "rate", "channels", "buffered_ms",
                 "underruns", "reconnect", "finished", "suspended",
                 "mode", "error_kind"):
        parts.append("{}={}".format(name, values[name]))
    error = info.get("error") or player.get("error") or ""
    error = str(error).replace("\n", " ").replace("\r", " ")
    parts.append("error=" + error)
    return " ".join(parts)


class PlayerServer:
    """UDP-сервер поверх `PlayerService`."""

    def __init__(self, service, host=DEFAULT_HOST, port=DEFAULT_PORT,
                 log=None):
        self.service = service
        self.host = str(host)
        self.port = int(port)
        self.log = log
        self._sock = None
        self._poller = None
        self._running = False
        self._opened = False
        self.address = None

    def _sockaddr(self):
        try:
            infos = socket.getaddrinfo(
                self.host, self.port, socket.AF_INET, socket.SOCK_DGRAM)
            return infos[0][-1]
        except Exception:
            return (self.host, self.port)

    def open(self):
        if self._opened:
            return self
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            option = getattr(socket, "SO_REUSEADDR", None)
            if option is not None:
                try:
                    sock.setsockopt(socket.SOL_SOCKET, option, 1)
                except Exception:
                    pass
            sock.bind(self._sockaddr())
            sock.setblocking(False)
            poller = _select.poll()
            poller.register(sock, _select.POLLIN)
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise
        self._sock = sock
        self._poller = poller
        self._opened = True
        self._running = True
        try:
            self.address = sock.getsockname()
        except Exception:
            self.address = (self.host, self.port)
        return self

    def close(self):
        self._running = False
        if self._poller is not None:
            try:
                self._poller.unregister(self._sock)
            except Exception:
                pass
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
        self._sock = None
        self._poller = None
        self._opened = False
        self.service.close()
        return True

    def handle(self, text):
        try:
            command = parse(text)
        except ServiceError as exc:
            return "err " + str(exc)
        kind = command["type"]
        try:
            if kind == "play":
                self.service.play(command["url"])
                return "ok play"
            if kind == "prepare":
                self.service.prepare(command["url"])
                return "ok prepare"
            if kind == "release":
                return "ok release" if self.service.release() \
                    else "err not prepared"
            if kind == "stop":
                self.service.stop()
                return "ok stop"
            if kind == "suspend":
                return "ok suspend" if self.service.suspend(
                    command.get("duration_ms")) else "err not playing"
            if kind == "resume":
                return "ok resume" if self.service.resume() \
                    else "err not suspended"
            if kind == "status":
                return format_status(self.service.status())
            if kind == "ping":
                return "ok pong"
            if kind == "shutdown":
                self._running = False
                return "ok shutdown"
        except ServiceError as exc:
            return "err " + str(exc)
        except Exception as exc:
            return "err " + (str(exc) or exc.__class__.__name__)
        return "err неизвестная команда"

    def poll(self, now_ms=None):
        """Принять доступные команды и выполнить шаг плеера."""
        if not self._opened:
            return 0
        handled = 0
        while True:
            try:
                events = self._poller.poll(0)
            except Exception:
                break
            if not events:
                break
            for _, mask in events:
                if not mask & _select.POLLIN:
                    continue
                try:
                    data, address = self._sock.recvfrom(MAX_BYTES + 1)
                except Exception:
                    continue
                if len(data) > MAX_BYTES:
                    reply = "err команда слишком большая"
                else:
                    reply = self.handle(data)
                try:
                    self._sock.sendto(reply.encode("utf-8"), address)
                except Exception:
                    pass
                handled += 1
        self.service.pump(now_ms)
        return handled

    def serve_forever(self, should_stop=None):
        if not self._opened:
            self.open()
        while self._running:
            self.poll(_now_ms())
            if should_stop is not None and should_stop():
                break
            try:
                self._poller.poll(10)
            except Exception:
                pass
        return 0


def main(host=DEFAULT_HOST, port=DEFAULT_PORT):
    service = PlayerService()
    server = PlayerServer(service, host=host, port=port, log=print)
    try:
        server.open()
        print("PLAYER READY", server.address)
        server.serve_forever()
    finally:
        server.close()
        print("PLAYER STOP")


if __name__ == "__main__":
    main()
