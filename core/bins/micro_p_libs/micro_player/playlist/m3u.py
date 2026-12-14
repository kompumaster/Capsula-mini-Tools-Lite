"""Разбор m3u, m3u8 и HLS-плейлистов.

Чистые функции: ни сети, ни файлов. Абсолютные ссылки собираются
через `micro_player.url.join` относительно адреса плейлиста.
"""

from micro_player.errors import PlayerError
from micro_player.url import join

MASTER_TAGS = ("#EXT-X-STREAM-INF:", "#EXT-X-MEDIA:")


def _lines(text):
    if not isinstance(text, str):
        raise PlayerError("плейлист должен быть строкой")
    result = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip()
        if line:
            result.append(line)
    return result


def is_extm3u(text):
    """Первая строка - `#EXTM3U`."""
    lines = _lines(text)
    return bool(lines) and lines[0].upper().startswith("#EXTM3U")


def is_hls(text):
    """Есть ли тег `#EXT-X-`: это HLS, а не простой список."""
    for line in _lines(text):
        if line.startswith("#EXT-X-"):
            return True
    return False


def _attrs(text):
    """Разобрать список `NAME=VALUE,NAME="VALUE,VALUE"`."""
    result = {}
    index = 0
    size = len(text)
    while index < size:
        while index < size and text[index] in " ,":
            index += 1
        start = index
        while index < size and text[index] not in "=,":
            index += 1
        if index >= size:
            break
        if text[index] != "=":
            index += 1
            continue
        name = text[start:index].strip()
        index += 1
        if index < size and text[index] == '"':
            index += 1
            start = index
            while index < size and text[index] != '"':
                index += 1
            value = text[start:index]
            if index < size:
                index += 1
        else:
            start = index
            while index < size and text[index] != ",":
                index += 1
            value = text[start:index].strip()
        if name:
            result[name] = value
        if index < size and text[index] == ",":
            index += 1
    return result


def _absolute(value, base):
    if value is None:
        return None
    if not base:
        return value
    return join(base, value)


def _float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _duration_title(line):
    """Разобрать `#EXTINF`: запятая-разделитель может быть внутри кавычек."""
    rest = line[len("#EXTINF:"):]
    in_quotes = False
    escaped = False
    separator = -1
    for index, char in enumerate(rest):
        if escaped:
            escaped = False
            continue
        if char == "\\" and in_quotes:
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
        elif char == "," and not in_quotes:
            separator = index
            break
    if separator < 0:
        head = rest
        title = ""
    else:
        head = rest[:separator]
        title = rest[separator + 1:].strip()
    tokens = head.strip().split(None, 1)
    duration = _float(tokens[0].strip()) if tokens else 0.0
    return duration, title


def _byte_range(value):
    length, _, offset = value.partition("@")
    return {
        "length": _int(length, 0),
        "offset": _int(offset, 0) if offset else None,
    }


def parse_m3u(text, base=None):
    """Простой список ссылок с необязательными `#EXTINF`."""
    entries = []
    duration = None
    title = ""
    for line in _lines(text):
        if line.startswith("#EXTINF:"):
            duration, title = _duration_title(line)
        elif line.startswith("#"):
            continue
        else:
            entries.append({
                "url": _absolute(line, base),
                "title": title,
                "duration": duration,
            })
            duration = None
            title = ""
    return entries


def parse_master(text, base=None):
    """Master-плейлист HLS: варианты и альтернативные дорожки."""
    lines = _lines(text)
    variants = []
    renditions = []
    version = None
    pending = None
    for line in lines:
        if line.startswith("#EXT-X-VERSION:"):
            version = _int(line[len("#EXT-X-VERSION:"):], None)
        elif line.startswith("#EXT-X-MEDIA:"):
            attrs = _attrs(line[len("#EXT-X-MEDIA:"):])
            renditions.append({
                "type": attrs.get("TYPE"),
                "group_id": attrs.get("GROUP-ID"),
                "name": attrs.get("NAME"),
                "language": attrs.get("LANGUAGE"),
                "default": attrs.get("DEFAULT") == "YES",
                "url": _absolute(attrs.get("URI"), base),
                "attributes": attrs,
            })
        elif line.startswith("#EXT-X-STREAM-INF:"):
            pending = _attrs(line[len("#EXT-X-STREAM-INF:"):])
        elif line.startswith("#"):
            continue
        elif pending is not None:
            variants.append({
                "url": _absolute(line, base),
                "bandwidth": _int(pending.get("BANDWIDTH"), 0),
                "average_bandwidth": _int(
                    pending.get("AVERAGE-BANDWIDTH"), 0),
                "codecs": pending.get("CODECS", ""),
                "resolution": pending.get("RESOLUTION", ""),
                "audio": pending.get("AUDIO"),
                "attributes": pending,
            })
            pending = None
    return {
        "version": version,
        "variants": variants,
        "renditions": renditions,
    }


def parse_media(text, base=None):
    """Media-плейлист HLS: сегменты и параметры обновления."""
    result = {
        "version": None,
        "target_duration": 0.0,
        "media_sequence": 0,
        "endlist": False,
        "playlist_type": None,
        "segments": [],
        "dateranges": [],
    }
    duration = None
    title = ""
    byte_range = None
    discontinuity = False
    date_time = None
    current_map = None
    current_key = None
    for line in _lines(text):
        if line.startswith("#EXT-X-VERSION:"):
            result["version"] = _int(line[len("#EXT-X-VERSION:"):], None)
        elif line.startswith("#EXT-X-TARGETDURATION:"):
            result["target_duration"] = _float(
                line[len("#EXT-X-TARGETDURATION:"):])
        elif line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            result["media_sequence"] = _int(
                line[len("#EXT-X-MEDIA-SEQUENCE:"):])
        elif line.startswith("#EXT-X-ENDLIST"):
            result["endlist"] = True
        elif line.startswith("#EXT-X-PLAYLIST-TYPE:"):
            result["playlist_type"] = line[
                len("#EXT-X-PLAYLIST-TYPE:"):].strip()
        elif line.startswith("#EXT-X-MAP:"):
            attrs = _attrs(line[len("#EXT-X-MAP:"):])
            current_map = {
                "url": _absolute(attrs.get("URI"), base),
                "byte_range": attrs.get("BYTERANGE"),
            }
        elif line.startswith("#EXT-X-KEY:"):
            current_key = _attrs(line[len("#EXT-X-KEY:"):])
        elif line.startswith("#EXT-X-BYTERANGE:"):
            byte_range = _byte_range(line[len("#EXT-X-BYTERANGE:"):])
        elif line.startswith("#EXT-X-DISCONTINUITY"):
            discontinuity = True
        elif line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
            date_time = line[len("#EXT-X-PROGRAM-DATE-TIME:"):].strip()
        elif line.startswith("#EXT-X-DATERANGE:"):
            result["dateranges"].append(
                _attrs(line[len("#EXT-X-DATERANGE:"):]))
        elif line.startswith("#EXTINF:"):
            duration, title = _duration_title(line)
        elif line.startswith("#"):
            continue
        else:
            result["segments"].append({
                "url": _absolute(line, base),
                "duration": duration or 0.0,
                "title": title,
                "byte_range": byte_range,
                "discontinuity": discontinuity,
                "date_time": date_time,
                "map": current_map,
                "key": current_key,
            })
            duration = None
            title = ""
            byte_range = None
            discontinuity = False
            date_time = None
    return result


def parse(text, base=None):
    """Определить вид плейлиста и разобрать его."""
    if is_hls(text):
        if any(tag in text for tag in MASTER_TAGS):
            return {"kind": "master", "data": parse_master(text, base)}
        return {"kind": "media", "data": parse_media(text, base)}
    return {"kind": "list", "data": parse_m3u(text, base)}


def _is_video(codecs):
    codecs = (codecs or "").lower()
    for name in ("avc1", "avc3", "hvc1", "hev1", "vp09", "av01"):
        if name in codecs:
            return True
    return False


def audio_variants(master):
    """Варианты без видеокодека; если таких нет - все."""
    variants = master.get("variants", [])
    result = [item for item in variants if not _is_video(item.get("codecs"))]
    return result or variants


def choose_variant(master, max_bandwidth=None):
    """Выбрать вариант по потолку битрейта.

    Без потолка берётся самый лёгкий: для колонки важнее стабильность.
    Если потолок задан, берётся самый высокий из подходящих.
    """
    variants = audio_variants(master)
    if not variants:
        return None
    if max_bandwidth is None:
        return min(variants, key=lambda item: item.get("bandwidth", 0))
    allowed = [item for item in variants
               if item.get("bandwidth", 0) <= max_bandwidth]
    if not allowed:
        return min(variants, key=lambda item: item.get("bandwidth", 0))
    return max(allowed, key=lambda item: item.get("bandwidth", 0))
