"""Настройки micro_player и их проверка.

Здесь только значения и проверки: ни сети, ни файлов, ни железа.
Профили задают типовые наборы буфера и задержки под файл, поток и HLS.
"""

from micro_player.errors import PlayerError

DEFAULTS = {
    "profile": "auto",
    "buffer_ms": 2000,
    "start_ms": 500,
    "resume_ms": 300,
    "write_ms": 20,
    "max_write_ms": 200,
    "latency_msec": 300,
    "read_chunk": 4096,
    "decode_bytes": 16384,
    "fill_steps": 4,
    "max_buffer_bytes": 1024 * 1024,
    "timeout_ms": 10000,
    "open_timeout_ms": 8000,
    "read_timeout_ms": 2000,
    "reconnect_ms": 1000,
    "reconnect_max": 5,
    "pause_limit_ms": 10000,
    "user_agent": "micro_player/0.15",
    "sink": "master",
    "max_seconds": 0,
}

PROFILES = {
    "auto": {},
    "file": {
        "buffer_ms": 2000,
        "start_ms": 500,
        "resume_ms": 300,
        "latency_msec": 300,
        "max_buffer_bytes": 1024 * 1024,
    },
    "stream": {
        "buffer_ms": 4000,
        "start_ms": 2500,
        "resume_ms": 500,
        "latency_msec": 500,
        "max_buffer_bytes": 2 * 1024 * 1024,
    },
    "hls": {
        "buffer_ms": 4000,
        "start_ms": 2500,
        "resume_ms": 500,
        "latency_msec": 1500,
        "max_buffer_bytes": 2 * 1024 * 1024,
    },
}


def _int(value, name, low=0, high=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise PlayerError("{} должен быть целым числом".format(name))
    if value < low:
        raise PlayerError("{} должен быть не меньше {}".format(name, low))
    if high is not None and value > high:
        raise PlayerError("{} должен быть не больше {}".format(name, high))
    return value


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise PlayerError("{} должен быть непустой строкой".format(name))
    return value


def _profile(value):
    if not isinstance(value, str) or value not in PROFILES:
        raise PlayerError("неизвестный профиль: {!r}".format(value))
    return value


class PlayerConfig:
    """Параметры плеера.

    Неизвестное имя настройки - ошибка: опечатку в ini видно сразу.
    `profile="auto"` позволяет `open_media()` подставить профиль по
    типу источника; явно заданные поля при этом сохраняются.
    """

    FIELDS = tuple(DEFAULTS)

    def __init__(self, **values):
        unknown = [name for name in values if name not in DEFAULTS]
        if unknown:
            raise PlayerError("неизвестные настройки: {}".format(
                ", ".join(sorted(unknown))))
        profile = _profile(values.get("profile", DEFAULTS["profile"]))
        explicit = {name: value for name, value in values.items()
                    if name != "profile"}
        data = self._merge(profile, explicit)
        self._set(data)
        self.profile = profile
        self._explicit = explicit

    @staticmethod
    def _merge(profile, explicit):
        data = dict(DEFAULTS)
        data.update(PROFILES[profile])
        data.update(explicit)
        buffer = data["buffer_ms"]
        if ("buffer_ms" in explicit
                and isinstance(buffer, int) and not isinstance(buffer, bool)):
            # Профиль не должен делать старт больше явного буфера.
            start = data["start_ms"]
            if ("start_ms" not in explicit and isinstance(start, int)
                    and not isinstance(start, bool) and start > buffer):
                data["start_ms"] = buffer
            resume = data["resume_ms"]
            if ("resume_ms" not in explicit and isinstance(resume, int)
                    and not isinstance(resume, bool) and resume > buffer):
                data["resume_ms"] = buffer
        return data

    def _set(self, data):
        self.buffer_ms = _int(data["buffer_ms"], "buffer_ms", 1)
        self.start_ms = _int(data["start_ms"], "start_ms", 0,
                             self.buffer_ms)
        self.resume_ms = _int(data["resume_ms"], "resume_ms", 0,
                              self.buffer_ms)
        self.write_ms = _int(data["write_ms"], "write_ms", 1)
        self.max_write_ms = _int(
            data["max_write_ms"], "max_write_ms", self.write_ms)
        self.latency_msec = _int(
            data["latency_msec"], "latency_msec", 0, 5000)
        self.read_chunk = _int(data["read_chunk"], "read_chunk", 2)
        self.decode_bytes = _int(data["decode_bytes"], "decode_bytes", 2)
        self.fill_steps = _int(data["fill_steps"], "fill_steps", 1)
        self.max_buffer_bytes = _int(
            data["max_buffer_bytes"], "max_buffer_bytes", 1024)
        self.timeout_ms = _int(data["timeout_ms"], "timeout_ms", 1)
        self.open_timeout_ms = _int(
            data["open_timeout_ms"], "open_timeout_ms", 1)
        self.read_timeout_ms = _int(
            data["read_timeout_ms"], "read_timeout_ms", 1)
        self.reconnect_ms = _int(data["reconnect_ms"], "reconnect_ms", 0)
        self.reconnect_max = _int(
            data["reconnect_max"], "reconnect_max", 0)
        self.pause_limit_ms = _int(
            data["pause_limit_ms"], "pause_limit_ms", 0)
        self.user_agent = _text(data["user_agent"], "user_agent")
        self.sink = _text(data["sink"], "sink")
        self.max_seconds = _int(data["max_seconds"], "max_seconds", 0)

        if self.read_chunk % 2:
            raise PlayerError("read_chunk должен быть кратен 2 байтам")
        if self.decode_bytes % 2:
            raise PlayerError("decode_bytes должен быть кратен 2 байтам")

    def apply_profile(self, name):
        """Подставить профиль, если текущий - `auto`.

        Явно заданные поля не меняются. Возвращает `self`.
        """
        name = _profile(name)
        if self.profile != "auto" or name == "auto":
            return self
        data = self._merge(name, self._explicit)
        self._set(data)
        self.profile = name
        return self

    def as_dict(self):
        return {name: getattr(self, name) for name in self.FIELDS}

    def __repr__(self):
        return "PlayerConfig({})".format(", ".join(
            "{}={!r}".format(name, getattr(self, name))
            for name in self.FIELDS))
