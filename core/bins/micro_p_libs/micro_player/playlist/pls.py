"""Разбор PLS-плейлиста (`[playlist]`, пары `FileN=...`).

PLS - текстовый INI-подобный список: `File1`, `Title1`, `Length1`,
`File2`, ... Ключи и имя секции не зависят от регистра. Парсер
возвращает записи в том же виде, что и m3u: `url`, `title`,
`duration`. Ссылки можно задавать относительно адреса плейлиста.
"""

from micro_player.errors import PlayerError
from micro_player.url import join


def _lines(text):
    if not isinstance(text, str):
        raise PlayerError("плейлист должен быть строкой")
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _duration(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _split_key(name):
    """Разделить `file12` на префикс `file` и номер 12."""
    for prefix in ("file", "title", "length"):
        if name.startswith(prefix) and len(name) > len(prefix):
            suffix = name[len(prefix):]
            if suffix.isdigit():
                return prefix, int(suffix)
    return None, None


def parse_pls(text, base=None):
    """Разобрать PLS в список `{url, title, duration}`."""
    entries = {}
    section = ""
    first = True
    for raw in _lines(text):
        line = raw.strip()
        if first:
            if line.startswith("\ufeff"):
                line = line[1:].strip()
            first = False
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if section and section != "playlist":
            continue
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        prefix, index = _split_key(name.strip().lower())
        if prefix is None:
            continue
        value = value.strip()
        item = entries.get(index)
        if item is None:
            item = {"url": None, "title": "", "duration": 0.0}
            entries[index] = item
        if prefix == "file":
            item["url"] = value
        elif prefix == "title":
            item["title"] = value
        else:
            item["duration"] = _duration(value)
    result = []
    for index in sorted(entries):
        item = entries[index]
        url = item.get("url")
        if not url:
            continue
        if base:
            url = join(base, url)
        result.append({
            "url": url,
            "title": item.get("title") or "",
            "duration": item.get("duration") or 0.0,
        })
    return result


def looks_like_pls(data):
    """Быстрая проверка префикса: первая значимая строка `[playlist]`."""
    if isinstance(data, str):
        data = data.encode("utf-8", "replace")
    if not isinstance(data, (bytes, bytearray)):
        return False
    raw = bytes(data)
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    for line in raw.split(b"\n")[:16]:
        line = line.strip()
        if not line or line.startswith(b";") or line.startswith(b"#"):
            continue
        return line.lower() == b"[playlist]"
    return False
