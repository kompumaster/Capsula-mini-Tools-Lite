"""Определение формата по заголовку ответа и первым байтам.

Источник отдаёт `Content-Type` и префикс потока; функция возвращает
имя формата или None. Сигнатуры важнее заголовка: серверы Icecast
часто отдают `application/octet-stream`.
"""

CONTENT_TYPES = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/aac": "aac",
    "audio/aacp": "aac",
    "audio/x-aac": "aac",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/flac": "flac",
    "audio/ogg": "ogg",
    "application/ogg": "ogg",
    "audio/opus": "opus",
    "audio/mp4": "mp4",
    "video/mp4": "mp4",
    "video/mp2t": "ts",
    "audio/mp2t": "ts",
    "application/vnd.apple.mpegurl": "m3u8",
    "audio/mpegurl": "m3u8",
    "application/x-mpegurl": "m3u8",
}


def _by_content_type(value):
    if not value:
        return None
    name = str(value).split(";", 1)[0].strip().lower()
    return CONTENT_TYPES.get(name)


def _mp3_or_aac(data):
    if len(data) < 2:
        return None
    if data[0] != 0xFF or (data[1] & 0xE0) != 0xE0:
        return None
    # ADTS: слой 00; MP3: 01, 10 или 11.
    if (data[1] & 0x06) == 0:
        return "aac"
    return "mp3"


def _id3_end(data):
    """Конец ведущих ID3v2-тегов или None, если тег обрезан."""
    pos = 0
    while data[pos:pos + 3] == b"ID3":
        if pos + 10 > len(data):
            return None
        size = ((data[pos + 6] << 21) | (data[pos + 7] << 14)
                | (data[pos + 8] << 7) | data[pos + 9])
        total = 10 + size
        if data[pos + 5] & 0x10:
            total += 10
        if pos + total > len(data):
            return None
        pos += total
    return pos


def _is_ts(data):
    if not data or data[0] != 0x47:
        return False
    if len(data) < 188:
        return True
    if data[188] != 0x47:
        return False
    if len(data) >= 377 and data[376] != 0x47:
        return False
    return True


def detect(head, content_type=None):
    """Формат потока: `mp3`, `aac`, `wav`, `ogg`, `flac`, `mp4`, `ts`, `m3u8`."""
    data = bytes(head or b"")
    if data.startswith(b"#EXTM3U"):
        return "m3u8"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"OggS":
        if b"OpusHead" in data[:512]:
            return "opus"
        if b"\x7fFLAC" in data[:512]:
            return "flac"
        return "ogg"
    if data[:4] == b"fLaC":
        return "flac"
    if len(data) >= 8 and data[4:8] == b"ftyp":
        return "mp4"
    if _is_ts(data):
        return "ts"
    if data[:3] == b"ID3":
        end = _id3_end(data)
        if end is None:
            return _by_content_type(content_type) or "mp3"
        audio = _mp3_or_aac(data[end:])
        return audio or "mp3"
    audio = _mp3_or_aac(data)
    if audio:
        return audio
    return _by_content_type(content_type)
