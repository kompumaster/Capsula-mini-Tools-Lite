"""Ogg metadata: Vorbis, Opus и Ogg FLAC, включая chained streams.

Парсер читает заголовки Ogg-страниц и собирает только пакеты
заголовков (до comment/OpusTags/FLAC metadata). После получения
метаданных для logical stream его страницы пропускаются без
буферизации; для нового serial (chained stream) разбор начинается
заново.
"""

from micro_player.metadata.flac import FlacBlockParser
from micro_player.metadata.vorbis import parse_comments

MAX_PAGE = 131072
MAX_PACKET = 65535


class OggMetadataParser:
    def __init__(self):
        self.done = False
        self._buffer = bytearray()
        self._skip = 0
        self._streams = {}

    def _new_stream(self):
        return {
            "kind": None,
            "packet": bytearray(),
            "skip_cont": False,
            "done": False,
            "blocks": None,
        }

    def feed(self, data):
        if self.done or not data:
            return None
        if isinstance(data, str):
            data = data.encode("utf-8")
        if self._skip:
            if len(data) <= self._skip:
                self._skip -= len(data)
                return None
            data = data[self._skip:]
            self._skip = 0
        self._buffer.extend(data)
        result = None
        while not self.done:
            buf = self._buffer
            if len(buf) < 4:
                break
            if buf[:4] != b"OggS":
                index = buf.find(b"OggS")
                if index < 0:
                    if len(buf) > 3:
                        self._buffer = buf[len(buf) - 3:]
                    break
                self._buffer = buf[index:]
                continue
            if len(buf) < 27:
                break
            segments = buf[26]
            header_len = 27 + segments
            if len(buf) < header_len:
                break
            payload_len = 0
            for index in range(segments):
                payload_len += buf[27 + index]
            if payload_len > MAX_PAGE:
                self.done = True
                break
            serial = (buf[14] | (buf[15] << 8) | (buf[16] << 16)
                      | (buf[17] << 24))
            state = self._streams.get(serial)
            if state is None:
                state = self._new_stream()
                self._streams[serial] = state
            header_type = buf[5]
            if state["done"]:
                buf = buf[header_len:]
                drop = payload_len if payload_len <= len(buf) else len(buf)
                if drop:
                    buf = buf[drop:]
                self._buffer = buf
                self._skip = payload_len - drop
                if self._skip:
                    break
                continue
            total = header_len + payload_len
            if len(buf) < total:
                break
            continuation = bool(header_type & 0x01)
            if continuation and not state["packet"]:
                state["skip_cont"] = True
            elif not continuation and state["packet"]:
                state["packet"] = bytearray()
            body = header_len
            for index in range(segments):
                lace = buf[27 + index]
                start = body
                body += lace
                if state["skip_cont"]:
                    if lace < 255:
                        state["skip_cont"] = False
                    continue
                if state["done"]:
                    continue
                if lace:
                    if len(state["packet"]) + lace <= MAX_PACKET:
                        state["packet"].extend(buf[start:body])
                    else:
                        state["done"] = True
                        state["packet"] = bytearray()
                        continue
                if lace < 255:
                    packet = state["packet"]
                    state["packet"] = bytearray()
                    update = self._packet(state, packet)
                    if update:
                        if result is None:
                            result = {}
                        result.update(update)
            self._buffer = buf[total:]
        return result

    def _packet(self, state, packet):
        if not packet:
            return None
        kind = state["kind"]
        if kind is None:
            if packet[:7] == b"\x01vorbis":
                state["kind"] = "vorbis"
                return None
            if packet[:7] == b"\x03vorbis":
                state["kind"] = "vorbis"
                state["done"] = True
                return parse_comments(packet, 7)
            if packet[:8] == b"OpusHead":
                state["kind"] = "opus"
                return None
            if packet[:8] == b"OpusTags":
                state["kind"] = "opus"
                state["done"] = True
                return parse_comments(packet, 8)
            if packet[:5] == b"\x7fFLAC" or packet.find(b"fLaC") >= 0:
                state["kind"] = "flac"
                index = packet.find(b"fLaC")
                if index < 0:
                    state["done"] = True
                    return None
                blocks = FlacBlockParser()
                state["blocks"] = blocks
                result = blocks.feed(packet[index + 4:])
                if blocks.done:
                    state["done"] = True
                return result
            state["done"] = True
            return None
        if kind == "vorbis":
            if packet[:7] == b"\x03vorbis":
                state["done"] = True
                return parse_comments(packet, 7)
            if packet[:7] == b"\x05vorbis":
                state["done"] = True
            return None
        if kind == "opus":
            if packet[:8] == b"OpusTags":
                state["done"] = True
                return parse_comments(packet, 8)
            if packet[:8] != b"OpusHead":
                state["done"] = True
            return None
        if kind == "flac":
            blocks = state["blocks"]
            if blocks is not None and not blocks.done:
                result = blocks.feed(packet)
                if blocks.done:
                    state["done"] = True
                return result
            state["done"] = True
            return None
        state["done"] = True
        return None
