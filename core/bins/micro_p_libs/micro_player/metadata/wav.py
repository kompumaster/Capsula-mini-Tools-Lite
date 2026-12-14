"""WAV RIFF metadata: LIST/INFO (INAM, IART) и chunk `id3 `.

Парсер читает только заголовки чанков до `data`; большие чужие
чанки пропускаются без буферизации. После `data` или ошибки
отключается.
"""

from micro_player.metadata.id3 import MAX_TAG_SIZE, parse_tag

MAX_LIST_BYTES = 16 * 1024
MAX_FIELD_BYTES = 2048


def _le32(data, pos):
    if pos < 0 or pos + 4 > len(data):
        return -1
    return (data[pos] | (data[pos + 1] << 8)
            | (data[pos + 2] << 16) | (data[pos + 3] << 24))


def _parse_info(payload):
    if len(payload) < 4 or payload[:4] != b"INFO":
        return None
    fields = {}
    pos = 4
    while pos + 8 <= len(payload):
        chunk_id = bytes(payload[pos:pos + 4])
        length = _le32(payload, pos + 4)
        pos += 8
        if length < 0 or pos + length > len(payload):
            break
        if length <= MAX_FIELD_BYTES and chunk_id in (b"INAM", b"IART"):
            raw = bytes(payload[pos:pos + length]).strip(
                b"\x00 \r\n\t")
            try:
                value = raw.decode("utf-8", "replace").strip()
            except Exception:
                value = ""
            if value:
                key = "title" if chunk_id == b"INAM" else "artist"
                if key not in fields:
                    fields[key] = value
        pos += length + (length & 1)
    title = fields.get("title", "")
    artist = fields.get("artist", "")
    if title:
        return {"title": (artist + " - " + title) if artist else title}
    if artist:
        return {"title": artist}
    return None


class WavMetadataParser:
    def __init__(self):
        self.done = False
        self._buffer = bytearray()
        self._skip = 0
        self._state = "riff"
        self._need = 0
        self._pad = 0

    def feed(self, data):
        if self.done or not data:
            return None
        if self._skip:
            if len(data) <= self._skip:
                self._skip -= len(data)
                return None
            data = data[self._skip:]
            self._skip = 0
        self._buffer.extend(data)
        result = None
        while not self.done:
            if self._state == "riff":
                if len(self._buffer) < 12:
                    break
                head = bytes(self._buffer[:12])
                self._buffer = self._buffer[12:]
                if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                    self.done = True
                    break
                self._state = "chunk"
                continue
            if self._state == "chunk":
                if len(self._buffer) < 8:
                    break
                chunk_id = bytes(self._buffer[:4])
                length = _le32(self._buffer, 4)
                self._buffer = self._buffer[8:]
                if length < 0:
                    self.done = True
                    break
                if chunk_id == b"data":
                    self.done = True
                    break
                if (chunk_id == b"LIST" and 0 < length <= MAX_LIST_BYTES):
                    self._state = "list"
                    self._need = length
                    self._pad = length & 1
                    continue
                if (chunk_id == b"id3 " and 0 < length <= MAX_TAG_SIZE):
                    self._state = "id3"
                    self._need = length
                    self._pad = length & 1
                    continue
                total = length + (length & 1)
                if total:
                    if len(self._buffer) >= total:
                        self._buffer = self._buffer[total:]
                    else:
                        self._skip = total - len(self._buffer)
                        self._buffer = bytearray()
                        break
                continue
            if len(self._buffer) < self._need:
                break
            payload = bytes(self._buffer[:self._need])
            self._buffer = self._buffer[self._need:]
            if self._state == "list":
                parsed = _parse_info(payload)
            else:
                parsed = parse_tag(payload, 0)
            if parsed:
                result = parsed
            pad = self._pad
            self._state = "chunk"
            self._need = 0
            self._pad = 0
            if pad:
                if self._buffer:
                    self._buffer = self._buffer[1:]
                else:
                    self._skip += 1
        return result
