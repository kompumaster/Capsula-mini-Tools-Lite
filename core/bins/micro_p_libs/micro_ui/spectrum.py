"""Обёртка над `libc_spectrum.so`: шесть полос без блокировки UI.

C-поток читает `master.monitor`, а `bands()` забирает готовый снимок.
Модуль не поднимает ошибки в цикл UI: `open()` и `start()` возвращают
`False`, `bands()` - `None`. `ready` отличает "данных ещё не было" от
"данные были, но устарели": в первом случае кольцо использует старый
эффект, во втором - гаснет.
"""

from micro_ui.errors import UiError

DEFAULT_PATH = "/home/microp/micro_ui/bins/libc_spectrum.so"
DEFAULT_SOURCE = "master.monitor"
DEFAULT_RATE = 48000
DEFAULT_CHANNELS = 2
DEFAULT_HOP_FRAMES = 0
DEFAULT_STALE_MS = 2000
DEFAULT_BANDS = 6


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise UiError("{} должен быть непустой строкой".format(name))
    return value


def _int(value, name, low, high=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise UiError("{} должен быть целым числом".format(name))
    if value < low or (high is not None and value > high):
        raise UiError("{} вне допустимого диапазона".format(name))
    return value


def _default_server():
    """Адрес Pulse из `micro_hal.hal_pulse` или None."""
    try:
        from micro_hal import hal_pulse
        return hal_pulse.server()
    except Exception:
        return None


class _Library:
    """Тонкая обёртка над `libc_spectrum.so`; в тестах подменяется."""

    def __init__(self, path=DEFAULT_PATH):
        import ffi

        self._ffi = ffi
        self._lib = ffi.open(str(path))
        self._start = self._lib.func(
            "i", "spectrum_start", "ssiii")
        self._stop = self._lib.func("i", "spectrum_stop", "")
        self._bands = self._lib.func("p", "spectrum_bands", "")
        self._count = self._lib.func("i", "spectrum_count", "")
        self._age = self._lib.func("i", "spectrum_age_ms", "")
        self._latency = self._lib.func("i", "spectrum_latency_ms", "")
        self._state = self._lib.func("i", "spectrum_state", "")
        self._error = self._lib.func("s", "spectrum_error", "")

    def start(self, server, source, rate, channels, hop_frames):
        return int(self._start(
            server or "", source, int(rate), int(channels),
            int(hop_frames)))

    def stop(self):
        return int(self._stop())

    def count(self):
        return int(self._count())

    def bands(self):
        count = self.count()
        return bytes(self._ffi.as_bytearray(self._bands(), count))

    def age_ms(self):
        return int(self._age())

    def latency_ms(self):
        return int(self._latency())

    def state(self):
        return int(self._state())

    def error(self):
        try:
            return str(self._error() or "")
        except Exception:
            return ""


class Spectrum:
    """Неблокирующий источник полос для кольца."""

    def __init__(self, lib=None, path=DEFAULT_PATH, server=None,
                 source=DEFAULT_SOURCE, rate=DEFAULT_RATE,
                 channels=DEFAULT_CHANNELS,
                 hop_frames=DEFAULT_HOP_FRAMES,
                 stale_ms=DEFAULT_STALE_MS, log=None):
        self.path = _text(path, "path")
        self.server = None if server is None else _text(server, "server")
        self._server_fixed = server is not None
        self.source = _text(source, "source")
        self.rate = _int(rate, "rate", 1)
        self.channels = _int(channels, "channels", 1, 2)
        self.hop_frames = _int(
            hop_frames, "hop_frames", 0, 2048)
        self.stale_ms = _int(stale_ms, "stale_ms", 1)
        self.log = log
        self._lib = lib
        self._opened = False
        self._started = False
        self._ready = False
        self._last_error = None
        self._logged_error = None
        self._last_bands = None
        self.count = DEFAULT_BANDS

    # --- состояние --------------------------------------------------

    @property
    def opened(self):
        return self._opened

    @property
    def started(self):
        return self._started

    @property
    def ready(self):
        return self._ready

    def _set_error(self, message):
        self._last_error = str(message)
        if (callable(self.log) and self._last_error
                and self._last_error != self._logged_error):
            try:
                self.log("SPECTRUM {}".format(self._last_error))
            except Exception:
                pass
            self._logged_error = self._last_error

    def _lib_error(self, default):
        if self._lib is None:
            return default
        try:
            text = self._lib.error()
        except Exception:
            text = ""
        return str(text) if text else default

    # --- жизненный цикл ---------------------------------------------

    def open(self):
        if self._opened:
            return True
        if self._lib is None:
            try:
                self._lib = _Library(self.path)
            except Exception as exc:
                self._set_error("нет библиотеки: {}".format(exc))
                return False
        try:
            count = int(self._lib.count())
        except Exception:
            count = DEFAULT_BANDS
        if count != DEFAULT_BANDS:
            self._set_error(
                "ожидается {} полос, получено {}".format(
                    DEFAULT_BANDS, count))
            return False
        self.count = count
        self._opened = True
        self._last_error = None
        self._logged_error = None
        return True

    def start(self):
        if self._started:
            return True
        if not self._opened and not self.open():
            return False
        if self._server_fixed:
            server = self.server
        else:
            server = _default_server()
            self.server = server
        try:
            code = int(self._lib.start(
                server or "", self.source, self.rate,
                self.channels, self.hop_frames))
        except Exception as exc:
            self._set_error("запуск: {}".format(exc))
            return False
        if code != 0:
            self._set_error(self._lib_error("спектр не запустился"))
            return False
        self._started = True
        self._ready = False
        self._last_bands = None
        self._last_error = None
        self._logged_error = None
        return True

    def stop(self):
        if not self._started:
            self._ready = False
            self._last_bands = None
            return True
        try:
            code = int(self._lib.stop())
        except Exception as exc:
            self._set_error("остановка: {}".format(exc))
            code = -1
        self._started = False
        self._ready = False
        self._last_bands = None
        if code != 0:
            return False
        self._last_error = None
        self._logged_error = None
        return True

    def close(self):
        self.stop()
        self._opened = False
        return True

    def restart(self):
        """Перезапустить захват; сервер Pulse ищется заново."""
        self.stop()
        return self.start()

    # --- данные -----------------------------------------------------

    def bands(self):
        """Шесть значений 0…255 или None; исключения не поднимаются."""
        if not self._started:
            return None
        try:
            age = int(self._lib.age_ms())
        except Exception as exc:
            self._set_error("возраст: {}".format(exc))
            return None
        if age < 0 or age > self.stale_ms:
            return None
        try:
            data = self._lib.bands()
        except Exception as exc:
            self._set_error("данные: {}".format(exc))
            return None
        try:
            values = tuple(int(value) for value in data)
        except Exception as exc:
            self._set_error("данные: {}".format(exc))
            return None
        if len(values) != self.count:
            self._set_error(
                "ожидается {} полос, получено {}".format(
                    self.count, len(values)))
            return None
        for value in values:
            if value < 0 or value > 255:
                self._set_error("полоса вне 0…255")
                return None
        self._ready = True
        self._last_bands = values
        self._last_error = None
        self._logged_error = None
        return values

    def _age_ms(self):
        if self._lib is None:
            return -1
        try:
            return int(self._lib.age_ms())
        except Exception:
            return -1

    def latency_ms(self):
        if self._lib is None:
            return -1
        try:
            return int(self._lib.latency_ms())
        except Exception:
            return -1

    def state(self):
        if self._lib is None:
            return -1
        try:
            return int(self._lib.state())
        except Exception:
            return -1

    def error(self):
        if self._last_error:
            return self._last_error
        if self._lib is None:
            return ""
        try:
            return str(self._lib.error() or "")
        except Exception:
            return ""

    def info(self):
        return {
            "opened": self._opened,
            "started": self._started,
            "ready": self._ready,
            "state": self.state(),
            "age_ms": self._age_ms(),
            "latency_ms": self.latency_ms(),
            "error": self.error(),
            "bands": self._last_bands,
            "source": self.source,
            "server": self.server,
        }
