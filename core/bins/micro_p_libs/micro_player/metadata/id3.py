"""ID3v2.2/2.3/2.4: ведущий тег потока и timed metadata HLS.

Парсер читает только ID3v2-тег (до 64 КБ), извлекает TIT2/TPE1 и
PRIV `com.apple.streaming.transportStreamMetadata`, отдаёт одно поле
`title` для протокола статуса. После разбора или при отсутствии тега
потоковый парсер отключается.
"""

MAX_TAG_SIZE = 64 * 1024
MAX_FRAMES = 128
MAX_FIELD_BYTES = 4096


def _decode_latin1(data):
    return "".join(chr(byte) for byte in data)


def _decode_utf16(data, little):
    chars = []
    index = 0
    length = len(data)
    while index + 1 < length:
        if little:
            code = data[index] | (data[index + 1] << 8)
        else:
            code = (data[index] << 8) | data[index + 1]
        index += 2
        if code == 0:
            break
        if 0xD800 <= code <= 0xDBFF and index + 1 < length:
            if little:
                low = data[index] | (data[index + 1] << 8)
            else:
                low = (data[index] << 8) | data[index + 1]
            if 0xDC00 <= low <= 0xDFFF:
                code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                index += 2
        if code > 0x10FFFF:
            continue
        chars.append(chr(code))
    return "".join(chars)


def _decode_text(data, encoding):
    if not data:
        return ""
    if encoding == 0:
        end = 0
        while end < len(data) and data[end] != 0:
            end += 1
        return _decode_latin1(data[:end])
    if encoding == 1:
        if data[:2] == b"\xff\xfe":
            little = True
            data = data[2:]
        elif data[:2] == b"\xfe\xff":
            little = False
            data = data[2:]
        else:
            little = False
        return _decode_utf16(data, little)
    if encoding == 2:
        return _decode_utf16(data, False)
    if encoding == 3:
        end = 0
        while end < len(data) and data[end] != 0:
            end += 1
        try:
            return bytes(data[:end]).decode("utf-8", "replace")
        except Exception:
            return ""
    return ""


def _frame_text(data, start, end):
    if start >= end:
        return ""
    encoding = data[start]
    try:
        return _decode_text(data[start + 1:end], encoding).strip()
    except Exception:
        return ""


def _syncsafe(data, start):
    if start + 4 > len(data):
        return -1
    a, b, c, d = data[start], data[start + 1], data[start + 2], data[start + 3]
    if (a | b | c | d) & 0x80:
        return -1
    return (a << 21) | (b << 14) | (c << 7) | d


def _big_endian(data, start, length):
    value = 0
    for index in range(start, start + length):
        value = (value << 8) | data[index]
    return value


def _printable(text):
    if not text:
        return False
    for char in text:
        code = ord(char)
        if code < 0x20 and char not in "\t":
            return False
        if code == 0x7F:
            return False
    return True


def _tlv_title(data, start):
    pos = start
    while pos + 5 <= len(data):
        length = ((data[pos + 1] << 24) | (data[pos + 2] << 16)
                  | (data[pos + 3] << 8) | data[pos + 4])
        if length <= 0 or pos + 5 + length > len(data):
            return ""
        if length <= MAX_FIELD_BYTES:
            try:
                text = bytes(
                    data[pos + 5:pos + 5 + length]).decode(
                        "utf-8").strip()
            except Exception:
                text = ""
            if text and _printable(text):
                return text
        pos += 5 + length
    return ""


def _priv_title(data, start, end):
    nul = -1
    for index in range(start, end):
        if data[index] == 0:
            nul = index
            break
    if nul < 0:
        return ""
    owner = bytes(data[start:nul]).decode("ascii", "replace").strip()
    if owner != "com.apple.streaming.transportStreamMetadata":
        return ""
    payload = data[nul + 1:end]
    for skip in (4, 8, 0):
        text = _tlv_title(payload, skip)
        if text:
            return text
    return ""


def _compose(fields):
    title = (fields.get("title") or "").strip()
    artist = (fields.get("artist") or "").strip()
    timed = (fields.get("timed_title") or "").strip()
    if title:
        return {"title": (artist + " - " + title) if artist else title}
    if timed:
        return {"title": timed}
    if artist:
        return {"title": artist}
    return None


def _parse_frames(data, start, end, major, flags):
    offset = start
    if flags & 0x40:
        if major == 2 or offset + 4 > end:
            return {}
        if major == 3:
            ext = _big_endian(data, offset, 4)
            offset += 4 + ext
        else:
            ext = _syncsafe(data, offset)
            if ext < 4:
                return {}
            offset += ext
    if offset >= end:
        return {}
    fields = {}
    if major == 2:
        title_id, artist_id = "TT2", "TP1"
        head_size, id_size = 6, 3
    else:
        title_id, artist_id = "TIT2", "TPE1"
        head_size, id_size = 10, 4
    for _ in range(MAX_FRAMES):
        if offset + head_size > end or data[offset] == 0:
            break
        try:
            frame_id = bytes(data[offset:offset + id_size]).decode("ascii")
        except Exception:
            break
        if major == 2:
            frame_size = _big_endian(data, offset + 3, 3)
        elif major == 3:
            frame_size = _big_endian(data, offset + 4, 4)
        else:
            frame_size = _syncsafe(data, offset + 4)
        body = offset + head_size
        if frame_size <= 0 or body + frame_size > end:
            break
        if frame_id == title_id and "title" not in fields:
            fields["title"] = _frame_text(data, body, body + frame_size)
        elif frame_id == artist_id and "artist" not in fields:
            fields["artist"] = _frame_text(data, body, body + frame_size)
        elif frame_id == "PRIV" and "timed_title" not in fields:
            value = _priv_title(data, body, body + frame_size)
            if value:
                fields["timed_title"] = value
        offset = body + frame_size
    return fields


def id3_size(data, offset=0):
    """Полный размер ID3v2-тега (header+payload+footer).

    -1 - не ID3 или неподдерживаемый тег, 0 - нужно ещё байт.
    """
    remaining = len(data) - offset
    if remaining < 3:
        return 0
    if data[offset:offset + 3] != b"ID3":
        return -1
    if remaining < 10:
        return 0
    major = data[offset + 3]
    flags = data[offset + 5]
    if major not in (2, 3, 4) or flags & 0x80:
        return -1
    size = _syncsafe(data, offset + 6)
    if size < 0:
        return -1
    total = 10 + size
    if flags & 0x10:
        total += 10
    return total


def parse_tag(data, offset=0, max_size=MAX_TAG_SIZE):
    """Разобрать один полный ID3v2-тег из data[offset:]."""
    size = id3_size(data, offset)
    if size <= 0 or size > max_size or offset + size > len(data):
        return None
    major = data[offset + 3]
    flags = data[offset + 5]
    payload_size = _syncsafe(data, offset + 6)
    if payload_size < 0:
        return None
    fields = _parse_frames(data, offset + 10,
                           offset + 10 + payload_size, major, flags)
    return _compose(fields)


class Id3Parser:
    """Извлечь `title` из ведущего ID3v2-тега без блокировки."""

    def __init__(self, max_size=MAX_TAG_SIZE):
        self.max_size = int(max_size)
        self.done = False
        self._buffer = bytearray()

    def feed(self, data):
        if self.done or not data:
            return None
        if isinstance(data, str):
            data = data.encode("utf-8")
        self._buffer.extend(data)
        return self._parse()

    def _parse(self):
        data = self._buffer
        if len(data) < 3:
            if b"ID3".startswith(bytes(data)):
                return None
            self.done = True
            self._buffer = None
            return None
        if data[:3] != b"ID3":
            self.done = True
            self._buffer = None
            return None
        if len(data) < 10:
            return None
        major = data[3]
        flags = data[5]
        size = _syncsafe(data, 6)
        total = 10 + size
        if (size < 0 or total > self.max_size or flags & 0x80
                or major not in (2, 3, 4)):
            self.done = True
            self._buffer = None
            return None
        if len(data) < total:
            return None
        fields = _parse_frames(data, 10, total, major, flags)
        metadata = _compose(fields)
        self.done = True
        self._buffer = None
        return metadata
