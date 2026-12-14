"""Разбор URL и склейка относительных ссылок.

Поддерживаются `http`, `https` и `file`. Для плейлистов важна
склейка относительных ссылок: сегмент HLS обычно указан путём
относительно плейлиста.
"""

from micro_player.errors import PlayerError

DEFAULT_PORTS = {"http": 80, "https": 443}


class Url:
    """Разобранный URL."""

    def __init__(self, scheme, host, port, path, query="", secure=None,
                 explicit_port=False):
        self.scheme = scheme
        self.host = host
        self.port = port
        self.path = path
        self.query = query
        self.secure = bool(secure)
        self.explicit_port = bool(explicit_port)

    def origin(self):
        """Схема, хост и порт без пути."""
        if self.scheme == "file":
            return "file://"
        host = self.host
        if ":" in host and not host.startswith("["):
            host = "[{}]".format(host)
        port = ""
        default = DEFAULT_PORTS.get(self.scheme)
        if self.explicit_port or self.port != default:
            port = ":{:d}".format(self.port)
        return "{}://{}{}".format(self.scheme, host, port)

    def text(self):
        if self.scheme == "file":
            return "file://" + self.path
        query = "?" + self.query if self.query else ""
        return self.origin() + self.path + query

    def __str__(self):
        return self.text()

    def __repr__(self):
        return "Url({!r})".format(self.text())


def _normalize(path):
    """Убрать `.` и `..` из пути."""
    parts = []
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts)


def parse(value):
    """Разобрать URL; неверный адрес - `PlayerError`."""
    if isinstance(value, Url):
        return value
    if not isinstance(value, str):
        raise PlayerError("URL должен быть строкой")
    text = value.strip()
    if not text:
        raise PlayerError("пустой URL")
    if (" " in text or "\t" in text or "\r" in text or "\n" in text):
        raise PlayerError("URL содержит пробел или перевод строки")
    index = text.find("://")
    if index <= 0:
        raise PlayerError("URL без схемы: {!r}".format(text))
    scheme = text[:index].lower()
    if scheme not in DEFAULT_PORTS and scheme != "file":
        raise PlayerError("схема не поддерживается: {}".format(scheme))
    rest = text[index + 3:]
    if scheme == "file":
        if not rest:
            raise PlayerError("пустой путь file://")
        return Url("file", "", None, rest, "")

    slash = rest.find("/")
    if slash < 0:
        authority, tail = rest, ""
    else:
        authority, tail = rest[:slash], rest[slash:]
    if not authority:
        raise PlayerError("URL без хоста")
    if "@" in authority:
        authority = authority.rsplit("@", 1)[1]
    if authority.startswith("["):
        end = authority.find("]")
        if end < 0:
            raise PlayerError("неверный IPv6-хост")
        host = authority[1:end]
        port_text = authority[end + 1:]
        if port_text and not port_text.startswith(":"):
            raise PlayerError("неверный порт")
        port_text = port_text[1:] if port_text else ""
    elif ":" in authority:
        host, port_text = authority.rsplit(":", 1)
    else:
        host, port_text = authority, ""
    if not host:
        raise PlayerError("URL без хоста")
    explicit = bool(port_text)
    if port_text:
        if not port_text.isdigit():
            raise PlayerError("неверный порт: {!r}".format(port_text))
        port = int(port_text)
        if port < 1 or port > 65535:
            raise PlayerError("порт вне диапазона: {}".format(port))
    else:
        port = DEFAULT_PORTS[scheme]
    path, _, query = tail.partition("?")
    if not path:
        path = "/"
    return Url(scheme, host, port, path, query,
               scheme == "https", explicit)


def join(base, ref):
    """Склеить относительную ссылку с базовым URL."""
    if not isinstance(ref, str):
        raise PlayerError("ссылка должна быть строкой")
    ref = ref.strip()
    if not ref:
        return base.text() if isinstance(base, Url) else base
    lower = ref.lower()
    if lower.startswith(("http://", "https://", "file://")):
        return ref
    base = parse(base)
    if base.scheme == "file":
        if ref.startswith("/"):
            return "file://" + _normalize(ref)
        directory = base.path.rsplit("/", 1)[0]
        return "file://" + _normalize(directory + "/" + ref)
    if ref.startswith("//"):
        return base.scheme + ":" + ref
    if ref.startswith("?"):
        return base.origin() + base.path + ref
    path, sep, query = ref.partition("?")
    if path.startswith("/"):
        target = _normalize(path)
    else:
        directory = base.path.rsplit("/", 1)[0]
        target = _normalize(directory + "/" + path)
    return base.origin() + target + (("?" + query) if sep else "")


def query_value(url, name):
    """Значение параметра из query или None (без декодирования)."""
    url = parse(url)
    if not url.query:
        return None
    for item in url.query.split("&"):
        key, sep, value = item.partition("=")
        if key == name:
            return value if sep else ""
    return None
