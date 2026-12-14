"""Потоковый MP3-декодер: `libc_player.so`.

Библиотека собрана из `csrc/mp3.c` на minimp3 и отдаёт PCM `s16le`
моно или стерео с исходной частотой. На плате используется `ffi`,
на CPython - `ctypes`, чтобы тесты шли без MicroPython.
"""

from micro_player.decode.base import Decoder
from micro_player.errors import PlayerError


def _package_dir():
    path = __file__
    index = max(path.rfind("/"), path.rfind("\\"))
    if index >= 0:
        path = path[:index]
    index = max(path.rfind("/"), path.rfind("\\"))
    return path[:index] if index >= 0 else "."


DEFAULT_LIB = _package_dir() + "/bins/libc_player.so"
DEFAULT_RATE_HINT = 24000


class Mp3Decoder(Decoder):
    """Потоковый MP3: байты потока -> PCM."""

    format = "mp3"

    def __init__(self, path=None, lib=None):
        self.path = str(path or DEFAULT_LIB)
        self._lib = lib
        self._backend = None
        self._ffi = None
        self._ctypes = None
        self._opened = False
        if lib is None:
            self._load()

    def _load(self):
        try:
            import ffi
        except ImportError:
            ffi = None
        if ffi is not None:
            self._load_ffi(ffi)
        else:
            self._load_ctypes()

    def _load_ffi(self, ffi):
        try:
            lib = ffi.open(self.path)
        except Exception as exc:
            raise PlayerError("не открыть {}: {}".format(self.path, exc))
        self._ffi = ffi
        self._lib = lib
        self._open = lib.func("i", "pl_open", "i")
        self._feed = lib.func("i", "pl_feed", "pi")
        self._available = lib.func("i", "pl_available", "")
        self._pcm = lib.func("p", "pl_pcm", "")
        self._consume = lib.func("i", "pl_consume", "i")
        self._rate = lib.func("i", "pl_rate", "")
        self._channels = lib.func("i", "pl_channels", "")
        self._error = lib.func("s", "pl_error", "")
        self._close = lib.func("i", "pl_close", "")
        self._backend = "ffi"

    def _load_ctypes(self):
        try:
            import ctypes
        except ImportError as exc:
            raise PlayerError("нет ffi/ctypes для MP3: {}".format(exc))
        try:
            lib = ctypes.CDLL(self.path)
        except OSError as exc:
            raise PlayerError("не открыть {}: {}".format(self.path, exc))
        lib.pl_open.argtypes = [ctypes.c_int]
        lib.pl_open.restype = ctypes.c_int
        lib.pl_feed.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.pl_feed.restype = ctypes.c_int
        lib.pl_available.restype = ctypes.c_int
        lib.pl_pcm.restype = ctypes.c_void_p
        lib.pl_consume.argtypes = [ctypes.c_int]
        lib.pl_consume.restype = ctypes.c_int
        lib.pl_rate.restype = ctypes.c_int
        lib.pl_channels.restype = ctypes.c_int
        lib.pl_error.restype = ctypes.c_char_p
        lib.pl_close.restype = None
        self._ctypes = ctypes
        self._lib = lib
        self._open = lib.pl_open
        self._feed = lib.pl_feed
        self._available = lib.pl_available
        self._pcm = lib.pl_pcm
        self._consume = lib.pl_consume
        self._rate = lib.pl_rate
        self._channels = lib.pl_channels
        self._error = lib.pl_error
        self._close = lib.pl_close
        self._backend = "ctypes"

    def open(self, rate_hint=DEFAULT_RATE_HINT):
        try:
            code = self._open(int(rate_hint))
        except Exception as exc:
            raise PlayerError("MP3 open: {}".format(exc))
        if code != 0:
            raise PlayerError("MP3: {}".format(self.error() or "open"))
        self._opened = True
        return self

    def feed(self, data):
        if not self._opened:
            raise PlayerError("MP3: декодер не открыт")
        if not isinstance(data, (bytes, bytearray)):
            raise PlayerError("MP3: нужны bytes")
        try:
            code = self._feed(bytes(data), len(data))
        except Exception as exc:
            raise PlayerError("MP3 feed: {}".format(exc))
        if code != 0:
            raise PlayerError("MP3: {}".format(self.error() or "feed"))

    def read(self, max_bytes=16384):
        if not self._opened:
            raise PlayerError("MP3: декодер не открыт")
        if max_bytes <= 0:
            return b""
        available = int(self._available())
        count = min(available, int(max_bytes) // 2)
        if count <= 0:
            return b""
        pointer = self._pcm()
        if not pointer:
            return b""
        if self._backend == "ffi":
            data = bytes(self._ffi.as_bytearray(pointer, count * 2))
        else:
            data = self._ctypes.string_at(pointer, count * 2)
        self._consume(count)
        return data

    def rate(self):
        try:
            return int(self._rate())
        except Exception:
            return 0

    def channels(self):
        try:
            return int(self._channels())
        except Exception:
            return 0

    def error(self):
        try:
            value = self._error()
        except Exception:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", "replace")
        return value or ""

    def flush(self):
        return None

    def close(self):
        if self._opened:
            self._opened = False
            try:
                self._close()
            except Exception:
                pass
