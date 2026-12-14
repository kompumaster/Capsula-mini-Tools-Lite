"""Выбор играбельного потока из m3u-списка.

Плеер умеет MP3 и WAV. Список радиостанций часто начинается с AAC,
поэтому резолвер пробует ссылки по порядку, читает первые байты,
определяет формат и возвращает первый поддерживаемый поток.
Неподдерживаемые форматы и сетевые ошибки пропускаются.
"""

import time

from micro_player.config import PlayerConfig
from micro_player.decode.aac import AacDecoder
from micro_player.decode.flac import FlacDecoder
from micro_player.decode.mp3 import Mp3Decoder
from micro_player.decode.ogg import OggDecoder
from micro_player.decode.opus import OpusDecoder
from micro_player.decode.wav import WavDecoder
from micro_player.demux.detect import detect
from micro_player.errors import (FormatError, HttpError, NetworkError,
                                OpenTimeoutError, PlayerError)
from micro_player.playlist.m3u import audio_variants
from micro_player.playlist.m3u import parse as parse_playlist
from micro_player.playlist.pls import looks_like_pls, parse_pls
from micro_player.source.base import Source
from micro_player.source.hls import HlsSource
from micro_player.source.http import HttpSource
from micro_player.net.http import HttpConnect

PLAYLIST_TYPES = (
    "audio/x-mpegurl",
    "audio/mpegurl",
    "application/vnd.apple.mpegurl",
    "application/x-mpegurl",
)
PLS_TYPES = (
    "audio/x-scpls",
    "audio/scpls",
    "application/x-scpls",
)
PROBE_BYTES = 4096
MAX_PLAYLIST_BYTES = 1024 * 1024
DEFAULT_MAX_ENTRIES = 20
DEFAULT_DEPTH = 3


class BufferedSource(Source):
    """Отдаёт уже прочитанный префикс, затем остальной источник."""

    def __init__(self, source, prefix):
        self.source = source
        self.prefix = bytes(prefix)
        self.pos = 0

    @property
    def waiting(self):
        return bool(getattr(self.source, "waiting", False))

    @property
    def reconnecting(self):
        return bool(getattr(self.source, "reconnecting", False))

    @property
    def profile(self):
        return getattr(self.source, "profile", None)

    def read(self, size=4096):
        if self.pos < len(self.prefix):
            part = self.prefix[self.pos:self.pos + size]
            self.pos += len(part)
            return part
        return self.source.read(size)

    def metadata(self):
        return self.source.metadata()

    def close(self):
        return self.source.close()


class NamedSource(Source):
    """Добавляет название станции из `#EXTINF` к метаданным."""

    def __init__(self, source, station=None):
        self.source = source
        self.station = station

    @property
    def waiting(self):
        return bool(getattr(self.source, "waiting", False))

    @property
    def reconnecting(self):
        return bool(getattr(self.source, "reconnecting", False))

    @property
    def profile(self):
        return getattr(self.source, "profile", None)

    def read(self, size=4096):
        return self.source.read(size)

    def metadata(self):
        data = self.source.metadata()
        if self.station and not data.get("station"):
            data["station"] = self.station
        return data

    def close(self):
        return self.source.close()


def make_decoder(fmt):
    if fmt == "mp3":
        return Mp3Decoder()
    if fmt == "aac":
        return AacDecoder()
    if fmt == "ogg":
        return OggDecoder()
    if fmt == "opus":
        return OpusDecoder()
    if fmt == "flac":
        return FlacDecoder()
    if fmt == "wav":
        return WavDecoder()
    raise FormatError("формат не поддерживается: {}".format(fmt))


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    monotonic = getattr(time, "monotonic", None)
    if monotonic is not None:
        return int(monotonic() * 1000)
    return 0


def _wait_read(source, size, timeout_ms=5000):
    """Прочитать кусок при открытии, дождавшись первых байтов."""
    deadline = _now_ms() + timeout_ms
    while True:
        part = source.read(size)
        if part:
            return part
        if not getattr(source, "waiting", False):
            return b""
        if getattr(source, "reconnecting", False):
            return b""
        if _now_ms() >= deadline:
            return b""
        time.sleep(0.01)


def _read_all(source, limit=MAX_PLAYLIST_BYTES, timeout_ms=5000):
    data = bytearray()
    deadline = _now_ms() + timeout_ms
    while True:
        part = source.read(PROBE_BYTES)
        if part:
            data.extend(part)
            deadline = _now_ms() + timeout_ms
            if len(data) > limit:
                raise FormatError("плейлист слишком большой")
            continue
        if (getattr(source, "waiting", False)
                and not getattr(source, "reconnecting", False)
                and _now_ms() < deadline):
            time.sleep(0.01)
            continue
        return bytes(data)


def _is_pls(prefix, content_type):
    if content_type in PLS_TYPES:
        return True
    return looks_like_pls(prefix)


def _is_playlist(prefix, content_type):
    if content_type in PLAYLIST_TYPES or content_type in PLS_TYPES:
        return True
    data = bytes(prefix)
    if data.startswith(b"#EXTM3U"):
        return True
    return looks_like_pls(data)


AUDIO_FORMATS = ("mp3", "aac", "ogg", "opus", "flac", "wav")


def _request_headers(config, headers):
    result = dict(headers or {})
    names = {name.lower() for name in result}
    if "user-agent" not in names:
        result["User-Agent"] = config.user_agent
    return result


class MediaOpener:
    """Кооперативное открытие потока или плейлиста.

    `step()` выполняет небольшой неблокирующий шаг и возвращает
    `(source, decoder)` или `None`, если нужно продолжить на следующем
    шаге. Внутри используется `HttpConnect` и неблокирующие источники,
    поэтому цикл сервиса не замирает на сети.
    """

    def __init__(self, url, config=None, headers=None, depth=0,
                 max_entries=DEFAULT_MAX_ENTRIES, clock=None):
        self.url = str(url)
        self.config = config if config is not None else PlayerConfig()
        self.headers = dict(headers or {})
        self.depth = int(depth)
        self.max_entries = int(max_entries)
        self._clock = clock if clock is not None else _now_ms
        self._deadline = None
        self._candidates = [{
            "url": self.url, "depth": self.depth, "title": "",
        }]
        self._current = None
        self._last_error = None
        self._from_playlist = False
        self._result = None
        self._closed = False

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._close_current()
        self._candidates = []

    def _close_current(self):
        current = self._current
        self._current = None
        if not current:
            return
        attempt = current.get("connect")
        if attempt is not None:
            try:
                attempt.close()
            except Exception:
                pass
        source = current.get("source")
        if source is not None:
            try:
                source.close()
            except Exception:
                pass

    def _begin_candidate(self, candidate, now):
        attempt = HttpConnect(
            candidate["url"],
            headers=_request_headers(self.config, self.headers),
            timeout=self.config.open_timeout_ms / 1000.0)
        self._current = {
            "url": candidate["url"],
            "depth": candidate["depth"],
            "title": candidate.get("title") or "",
            "mode": "connect",
            "connect": attempt,
            "source": None,
            "hls": False,
            "pls": False,
            "buffer": bytearray(),
        }

    def _finish_error(self):
        if self._from_playlist:
            if self._last_error is not None:
                raise PlayerError(
                    "нет играбельного потока: {}".format(self._last_error),
                    kind=self._last_error.kind)
            raise FormatError("нет играбельного потока")
        if self._last_error is not None:
            raise self._last_error
        raise FormatError("нет играбельного потока")

    def _children(self, entries, current):
        result = []
        depth = current["depth"] + 1
        parent_title = current.get("title") or ""
        limit = entries[:self.max_entries]
        for entry in limit:
            if not isinstance(entry, dict):
                continue
            url = entry.get("url")
            if not url:
                continue
            result.append({
                "url": url,
                "depth": depth,
                "title": entry.get("title") or parent_title,
            })
        return result

    def _audio_result(self, current, fmt, prefix):
        source = current["source"]
        decoder = make_decoder(fmt)
        wrapped = BufferedSource(source, prefix)
        if current.get("title"):
            wrapped = NamedSource(wrapped, current["title"])
        current["source"] = None
        return wrapped, decoder

    def _playlist_ready(self, current, text):
        base = current["url"]
        if current.get("pls"):
            entries = parse_pls(text, base)
            self._from_playlist = True
            self._candidates = self._children(entries, current) + self._candidates
            self._current = None
            return None
        parsed = parse_playlist(text, base)
        kind = parsed["kind"]
        if kind == "list":
            self._from_playlist = True
            self._candidates = (
                self._children(parsed["data"], current)
                + self._candidates)
            self._current = None
            return None
        if kind == "master":
            master = parsed["data"]
            variants = audio_variants(master)
            variants = sorted(
                variants, key=lambda item: item.get("bandwidth", 0))
            entries = []
            for variant in variants[:self.max_entries]:
                entries.append({
                    "url": variant.get("url"),
                    "title": current.get("title") or "",
                })
            for rendition in master.get("renditions", []):
                if (rendition.get("type") == "AUDIO"
                        and rendition.get("url")):
                    entries.append({
                        "url": rendition["url"],
                        "title": current.get("title") or "",
                    })
            children = self._children(entries, current)
            if not children:
                raise FormatError("HLS: нет играбельного варианта")
            self._from_playlist = True
            self._candidates = children + self._candidates
            self._current = None
            return None
        if kind == "media":
            # Начальный плейлист уже прочитан: не скачиваем его повторно
            # и не блокируем цикл сервиса.
            hls = HlsSource(
                base, self.config, self.headers, playlist_text=text)
            current["source"] = hls
            current["mode"] = "probe"
            current["hls"] = True
            current["buffer"] = bytearray()
            return None
        raise FormatError("неизвестный тип плейлиста")

    def _advance(self, now):
        current = self._current
        mode = current["mode"]
        if mode == "connect":
            attempt = current["connect"]
            response = attempt.step()
            if response is None:
                return None
            current["connect"] = None
            attempt.close()
            if response.status not in (200, 206):
                code = response.status
                response.close()
                raise HttpError(
                    "HTTP: код {}".format(code), status=code)
            try:
                source = HttpSource(
                    current["url"], self.config, self.headers,
                    response=response)
            except Exception:
                try:
                    response.close()
                except Exception:
                    pass
                raise
            current["source"] = source
            current["mode"] = "probe"
            return None
        if mode == "probe":
            source = current["source"]
            prefix = source.read(PROBE_BYTES)
            if not prefix:
                if getattr(source, "waiting", False):
                    return None
                if getattr(source, "reconnecting", False):
                    return None
                if current.get("hls"):
                    raise FormatError("HLS: нет данных")
                raise FormatError("формат не поддерживается: None")
            content_type = getattr(source, "content_type", "")
            if not current.get("hls"):
                pls = _is_pls(prefix, content_type)
                if pls or _is_playlist(prefix, content_type):
                    current["mode"] = "playlist"
                    current["pls"] = pls
                    current["buffer"] = bytearray(prefix)
                    return None
                fmt = detect(prefix, content_type)
                if fmt in AUDIO_FORMATS:
                    return self._audio_result(current, fmt, prefix)
                source.close()
                current["source"] = None
                raise FormatError(
                    "формат не поддерживается: {}".format(fmt))
            fmt = detect(prefix, content_type)
            if fmt in AUDIO_FORMATS:
                return self._audio_result(current, fmt, prefix)
            source.close()
            current["source"] = None
            raise FormatError(
                "HLS: формат не поддерживается: {}".format(fmt))
        # mode == "playlist"
        source = current["source"]
        buffer = current["buffer"]
        done = False
        for _ in range(8):
            part = source.read(PROBE_BYTES)
            if part:
                buffer.extend(part)
                if len(buffer) > MAX_PLAYLIST_BYTES:
                    raise FormatError("плейлист слишком большой")
                continue
            if getattr(source, "waiting", False):
                return None
            if getattr(source, "reconnecting", False):
                if buffer:
                    done = True
                    break
                raise NetworkError("поток закрыт")
            done = True
            break
        if not done:
            return None
        source.close()
        current["source"] = None
        text = bytes(buffer).decode("utf-8", "replace")
        return self._playlist_ready(current, text)

    def step(self, now_ms=None):
        if self._result is not None:
            return self._result
        if self._closed:
            raise PlayerError("открытие закрыто")
        now = self._clock() if now_ms is None else int(now_ms)
        if self._deadline is None:
            self._deadline = now + self.config.open_timeout_ms
        while True:
            if now >= self._deadline:
                self._close_current()
                raise OpenTimeoutError("сеть: таймаут открытия")
            if self._current is None:
                if not self._candidates:
                    self._finish_error()
                candidate = self._candidates.pop(0)
                if candidate["depth"] > DEFAULT_DEPTH:
                    self._last_error = FormatError(
                        "слишком глубокая вложенность плейлиста")
                    continue
                self._begin_candidate(candidate, now)
                continue
            try:
                result = self._advance(now)
            except PlayerError as exc:
                self._close_current()
                self._last_error = exc
                continue
            if result is not None:
                source, decoder = result
                self._current = None
                if self.depth == 0 and self.config.profile == "auto":
                    profile = getattr(source, "profile", None)
                    if profile:
                        self.config.apply_profile(profile)
                self._result = (source, decoder)
                return self._result
            return None


def open_media(url, config=None, headers=None, depth=0,
               max_entries=DEFAULT_MAX_ENTRIES):
    """Открыть URL, m3u/PLS или HLS; вернуть `(source, decoder)`.

    Синхронная обёртка над `MediaOpener` для тестов и библиотечного
    использования. Сервис `micro_player` двигает `MediaOpener`
    пошагово, не блокируя UDP-цикл.
    """
    if config is None:
        config = PlayerConfig()
    opener = MediaOpener(
        url, config, headers, depth=depth, max_entries=max_entries)
    try:
        while True:
            result = opener.step()
            if result is not None:
                return result
            time.sleep(0.005)
    except Exception:
        opener.close()
        raise
