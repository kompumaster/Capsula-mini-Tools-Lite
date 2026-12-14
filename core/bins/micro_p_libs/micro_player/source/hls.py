"""HLS-источник: media-плейлист, сегменты и живое окно.

Master-плейлисты разбирает резолвер, сюда приходит media-плейлист.
Сегмент читается потоково: `read()` отдаёт то, что уже пришло, и не
блокирует цикл на скачивание всего сегмента. Пока нового сегмента
нет, возвращается `b""` и поднимается `waiting`.

Пока поддержаны сегменты с сырым AAC/MP3. MPEG-TS, AES-128 и fMP4
отклоняются с понятной ошибкой: это следующие шаги.
"""

import time

from micro_player.config import PlayerConfig
from micro_player.errors import (FormatError, HttpError,
                                OpenTimeoutError, PlayerError)
from micro_player.net.http import HttpConnect, start
from micro_player.metadata.id3 import MAX_TAG_SIZE, parse_tag
from micro_player.demux.ts import TsDemuxer
from micro_player.playlist.m3u import parse as parse_playlist
from micro_player.source.base import Source

PLAYLIST_LIMIT = 1024 * 1024
READ_CHUNK = 4096
MIN_REFRESH_MS = 1000
LIVE_BACK = 1


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    monotonic = getattr(time, "monotonic", None)
    if monotonic is not None:
        return int(monotonic() * 1000)
    return 0


class HlsSource(Source):
    """Сегменты HLS как один поток байтов."""

    profile = "hls"

    def __init__(self, url, config=None, headers=None, clock=None,
                 playlist_text=None):
        self.url = str(url)
        self.config = config if config is not None else PlayerConfig()
        self.headers = dict(headers or {})
        self._clock = clock if clock is not None else _now_ms
        self._segments = []
        self._next_seq = None
        self._buffer = b""
        self._response = None
        self._segment = None
        self._ts = None
        self._segment_ready = False
        self._head = bytearray()
        self._skip_left = 0
        self._id3_data = None
        self._id3_left = 0
        self._id3_footer = 0
        self._metadata = {}
        self._segment_attempt = None
        self._last_segment_data_ms = 0
        self._refresh = None
        self._target = 6.0
        self._endlist = False
        self._closed = False
        self._refresh_at = 0
        self._range_end = {}
        self._range = None
        self.waiting = False
        self.discontinuities = 0
        self.content_type = ""
        if playlist_text is not None:
            self._apply_playlist(playlist_text, initial=True)
        else:
            self._load(initial=True)

    # --- плейлист ---------------------------------------------------

    def _load(self, initial):
        text = self._get_playlist()
        self._apply_playlist(text, initial)

    def _apply_playlist(self, text, initial):
        if isinstance(text, (bytes, bytearray)):
            text = text.decode("utf-8", "replace")
        parsed = parse_playlist(text, self.url)
        if parsed["kind"] != "media":
            raise FormatError("HLS: ожидался media-плейлист")
        media = parsed["data"]
        self._apply_playlist_metadata(media)
        self._target = media["target_duration"] or 6.0
        self._endlist = bool(media["endlist"])
        self._check_supported(media["segments"])
        base_seq = media["media_sequence"]
        items = []
        for index, segment in enumerate(media["segments"]):
            segment = dict(segment)
            segment["seq"] = base_seq + index
            items.append(segment)
        if not items:
            self._segments = []
            self._schedule_refresh()
            return
        if initial:
            if self._endlist:
                self._next_seq = items[0]["seq"]
            else:
                # Живой край: начинаем на сегмент раньше последнего,
                # чтобы следующий успел появиться до опустошения буфера.
                index = len(items) - 1 - LIVE_BACK
                if index < 0:
                    index = 0
                self._next_seq = items[index]["seq"]
        first = items[0]["seq"]
        if self._next_seq < first:
            # Окно уехало вперёд: старые сегменты уже недоступны.
            self._next_seq = first
        self._segments = [
            item for item in items if item["seq"] >= self._next_seq]
        self._schedule_refresh()

    def _apply_playlist_metadata(self, media):
        meta = {}
        for attrs in media.get("dateranges", ()):
            artist = (attrs.get("X-ARTIST") or "").strip()
            title = (attrs.get("X-TITLE") or "").strip()
            if title or artist:
                value = (artist + " - " + title) if (artist and title) \
                    else (title or artist)
                meta["title"] = value
        if meta:
            self._metadata.update(meta)

    def _check_supported(self, segments):
        for segment in segments:
            if segment.get("map"):
                raise FormatError(
                    "HLS: fMP4 (EXT-X-MAP) пока не поддерживается")
            key = segment.get("key")
            if key and (key.get("METHOD") or "").upper() != "NONE":
                raise FormatError("HLS: AES-128 пока не поддерживается")

    def _schedule_refresh(self):
        delay = int(self._target * 1000 / 2)
        if delay < MIN_REFRESH_MS:
            delay = MIN_REFRESH_MS
        self._refresh_at = self._clock() + delay

    # --- сеть -------------------------------------------------------

    def _get_playlist(self):
        data = bytearray()
        response = start(
            self.url, headers=dict(self.headers),
            timeout=self.config.open_timeout_ms / 1000.0)
        try:
            if response.status not in (200, 206):
                raise HttpError("HLS: код {}".format(response.status), status=response.status)
            try:
                response.set_timeout(
                    self.config.read_timeout_ms / 1000.0)
            except PlayerError:
                pass
            while len(data) < PLAYLIST_LIMIT:
                part = response.read(READ_CHUNK)
                if not part:
                    break
                data.extend(part)
        finally:
            response.close()
        return bytes(data)

    def _begin_refresh(self):
        self._refresh = {
            "attempt": HttpConnect(
                self.url, headers=dict(self.headers),
                timeout=self.config.open_timeout_ms / 1000.0),
            "response": None,
            "data": bytearray(),
            "deadline": self._clock() + self.config.read_timeout_ms,
        }

    def _poll_refresh(self):
        state = self._refresh
        if state is None:
            return True
        if state["response"] is None:
            attempt = state["attempt"]
            try:
                response = attempt.step()
            except Exception:
                self._refresh = None
                attempt.close()
                raise
            if response is None:
                return False
            state["response"] = response
            attempt.close()
            if response.status not in (200, 206):
                code = response.status
                response.close()
                self._refresh = None
                raise HttpError("HLS: код {}".format(code), status=code)
        response = state["response"]
        part = response.read(READ_CHUNK)
        if part:
            state["data"].extend(part)
            state["deadline"] = self._clock() + self.config.read_timeout_ms
            if len(state["data"]) > PLAYLIST_LIMIT:
                response.close()
                self._refresh = None
                raise PlayerError("HLS: плейлист слишком большой")
            return False
        if response.waiting:
            if self._clock() >= state["deadline"]:
                response.close()
                self._refresh = None
                raise OpenTimeoutError("HLS: таймаут плейлиста")
            return False
        response.close()
        self._refresh = None
        self._apply_playlist(
            bytes(state["data"]), initial=False)
        return True

    def _open_segment(self):
        segment = self._segments.pop(0)
        if segment.get("discontinuity"):
            # Новый период: счётчик для диагностики; TS-демуксер и так
            # создаётся заново на каждый сегмент.
            self.discontinuities += 1
        headers = dict(self.headers)
        byte_range = segment.get("byte_range")
        if byte_range:
            length = byte_range.get("length") or 0
            offset = byte_range.get("offset")
            if offset is None:
                offset = self._range_end.get(segment["url"], 0)
            if length > 0:
                end = offset + length - 1
                headers["Range"] = "bytes={}-{}".format(offset, end)
                self._range_end[segment["url"]] = end + 1
        self._segment = segment
        self._segment_attempt = HttpConnect(
            segment["url"], headers=headers,
            timeout=self.config.open_timeout_ms / 1000.0)
        self._segment_ready = False
        self._head = bytearray()
        self._skip_left = 0
        self._id3_data = None
        self._id3_left = 0
        self._id3_footer = 0
        self._last_segment_data_ms = self._clock()

    def _poll_segment_connect(self):
        attempt = self._segment_attempt
        try:
            response = attempt.step()
        except Exception:
            self._segment_attempt = None
            attempt.close()
            self._segment = None
            raise
        if response is None:
            return False
        self._segment_attempt = None
        attempt.close()
        if response.status not in (200, 206):
            code = response.status
            response.close()
            self._segment = None
            raise HttpError("HLS: код {}".format(code), status=code)
        self._response = response
        self._last_segment_data_ms = self._clock()
        content_type = response.content_type()
        if content_type:
            self.content_type = content_type
        return True

    def _prepare_segment(self):
        """Начало сегмента без ожидания: ID3-метаданные и формат."""
        response = self._response
        while True:
            if self._id3_data is not None:
                if self._id3_left > 0:
                    part = response.read(min(self._id3_left, READ_CHUNK))
                    if not part:
                        if response.waiting:
                            return False
                        self._id3_data = None
                        self._id3_left = 0
                        self._id3_footer = 0
                        self._skip_left = 0
                        self._buffer = b""
                        self._segment_ready = True
                        return True
                    self._last_segment_data_ms = self._clock()
                    self._id3_data.extend(part)
                    self._id3_left -= len(part)
                    continue
                tag = bytes(self._id3_data)
                self._id3_data = None
                self._id3_left = 0
                footer = self._id3_footer
                self._id3_footer = 0
                parsed = parse_tag(tag, 0)
                if parsed:
                    self._metadata.update(parsed)
                if footer:
                    self._skip_left += footer
                continue
            if self._skip_left > 0:
                part = response.read(min(self._skip_left, READ_CHUNK))
                if not part:
                    if response.waiting:
                        return False
                    self._skip_left = 0
                    self._buffer = b""
                    self._segment_ready = True
                    return True
                self._last_segment_data_ms = self._clock()
                self._skip_left -= len(part)
                continue
            need = 10 - len(self._head)
            if need > 0:
                part = response.read(need)
                if not part:
                    if response.waiting:
                        return False
                    self._buffer = bytes(self._head)
                    self._head = bytearray()
                    self._segment_ready = True
                    self._detect_segment()
                    return True
                self._last_segment_data_ms = self._clock()
                self._head.extend(part)
                if len(self._head) < 10:
                    continue
            if self._head[:3] == b"ID3":
                head = bytes(self._head)
                self._head = bytearray()
                size = ((head[6] << 21) | (head[7] << 14)
                        | (head[8] << 7) | head[9])
                footer = 10 if head[5] & 0x10 else 0
                if size <= MAX_TAG_SIZE:
                    self._id3_data = bytearray(head)
                    self._id3_left = size
                    self._id3_footer = footer
                else:
                    self._skip_left = size + footer
                continue
            self._buffer = bytes(self._head)
            self._head = bytearray()
            self._segment_ready = True
            self._detect_segment()
            return True

    def _detect_segment(self):
        if self._buffer[:8][4:8] == b"ftyp":
            raise FormatError("HLS: fMP4 пока не поддерживается")
        if self._buffer[:1] == b"\x47":
            demuxer = TsDemuxer()
            self._buffer = demuxer.feed(self._buffer)
            self._ts = demuxer
            meta = demuxer.metadata()
            if meta:
                self._metadata.update(meta)

    def _check_segment_timeout(self):
        limit = self.config.read_timeout_ms
        if limit <= 0:
            return
        if self._clock() - self._last_segment_data_ms >= limit:
            self._close_segment()
            raise OpenTimeoutError("HLS: таймаут сегмента")

    # --- поток ------------------------------------------------------

    def read(self, size=READ_CHUNK):
        if self._closed:
            raise PlayerError("HLS-источник закрыт")
        if size <= 0:
            return b""
        loads = 0
        while True:
            if self._buffer:
                data = self._buffer[:size]
                self._buffer = self._buffer[size:]
                self.waiting = False
                return data
            if self._segment_attempt is not None:
                if not self._poll_segment_connect():
                    self.waiting = True
                    return b""
                continue
            if self._response is not None and not self._segment_ready:
                if not self._prepare_segment():
                    self._check_segment_timeout()
                    self.waiting = True
                    return b""
                continue
            if self._ts is not None:
                while True:
                    part = self._response.read(READ_CHUNK)
                    if part:
                        self._last_segment_data_ms = self._clock()
                        audio = self._ts.feed(part)
                        meta = self._ts.metadata()
                        if meta:
                            self._metadata.update(meta)
                        if audio:
                            self.waiting = False
                            self._buffer = audio[size:]
                            return audio[:size]
                        continue
                    if self._response.waiting:
                        self._check_segment_timeout()
                        self.waiting = True
                        return b""
                    self._close_segment()
                    break
                continue
            if self._response is not None:
                part = self._response.read(size)
                if part:
                    self._last_segment_data_ms = self._clock()
                    self.waiting = False
                    return part
                if self._response.waiting:
                    self._check_segment_timeout()
                    self.waiting = True
                    return b""
                self._close_segment()
                continue
            if self._segments:
                self._open_segment()
                continue
            if self._endlist:
                self.waiting = False
                return b""
            now = self._clock()
            if self._refresh is None and now >= self._refresh_at \
                    and loads < 2:
                loads += 1
                self._begin_refresh()
            if self._refresh is not None:
                if not self._poll_refresh():
                    self.waiting = True
                    return b""
                if self._segments:
                    continue
                now = self._clock()
            if self._endlist:
                self.waiting = False
                return b""
            self.waiting = True
            return b""

    def _close_segment(self):
        attempt = self._segment_attempt
        self._segment_attempt = None
        if attempt is not None:
            try:
                attempt.close()
            except Exception:
                pass
        response = self._response
        self._response = None
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        segment = self._segment
        self._segment = None
        self._ts = None
        self._segment_ready = False
        self._head = bytearray()
        self._skip_left = 0
        self._id3_data = None
        self._id3_left = 0
        self._id3_footer = 0
        if segment is not None:
            self._next_seq = segment["seq"] + 1

    def metadata(self):
        if self._ts is not None:
            try:
                meta = self._ts.metadata()
            except Exception:
                meta = None
            if meta:
                self._metadata.update(meta)
        return dict(self._metadata)

    def close(self):
        self._closed = True
        self.waiting = False
        self._segments = []
        self._buffer = b""
        self._ts = None
        refresh = self._refresh
        self._refresh = None
        if refresh is not None:
            response = refresh.get("response")
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
            attempt = refresh.get("attempt")
            if attempt is not None:
                try:
                    attempt.close()
                except Exception:
                    pass
        self._close_segment()
