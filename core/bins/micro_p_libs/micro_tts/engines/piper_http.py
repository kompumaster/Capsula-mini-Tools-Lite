"""Piper TTS через локальный HTTP-сервис.

Сервис принимает `POST /synthesize` с JSON `{"text": ...}` и возвращает
WAV (`s16le`, моно). Адрес задаётся `PIPER_URL` в `/home/.env` или
параметром `url`, например `http://10.115.0.2:8763`. Частота по
умолчанию 22050 Гц (`PIPER_RATE`, если голос другой).
"""

import json
import time

from micro_tts.engine.base import AudioFormat, Engine
from micro_tts.errors import TtsError
from micro_tts.net import http

URL_NAMES = ("PIPER_URL",)
RATE_NAMES = ("PIPER_RATE",)
DEFAULT_KEY_FILE = "/home/.env"
DEFAULT_RATE = 22050
DEFAULT_TIMEOUT = 20.0
DEFAULT_RETRY_DELAY = 0.5
ENDPOINT = "/synthesize"
MAX_CHARS = 10000


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise TtsError("{} должен быть непустой строкой".format(name))
    return value.strip()


def _number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TtsError("{} должен быть числом".format(name))
    value = float(value)
    if value < low or value > high:
        raise TtsError("{} должен быть в {}…{}".format(name, low, high))
    return value


def _integer(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TtsError("{} должен быть целым числом".format(name))
    if value < low or value > high:
        raise TtsError("{} должен быть в {}…{}".format(name, low, high))
    return value


def _file_value(path, names):
    try:
        handle = open(path, "r")
    except OSError:
        return None
    try:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name.strip() in names:
                value = value.strip().strip('"').strip("'")
                if value:
                    return value
    finally:
        handle.close()
    return None


def _env_value(names):
    try:
        import os
    except ImportError:
        return None
    for name in names:
        value = os.getenv(name)
        if value and value.strip():
            return value.strip()
    return None


def _pick(options, option, names, key_file):
    value = options.get(option)
    if value is not None:
        return _text(value, option)
    value = _env_value(names)
    if value:
        return value
    if key_file is not None:
        value = _file_value(key_file, names)
        if value:
            return value
    return None


def parse_url(text):
    """Разобрать адрес сервера: `(host, port, path, secure)`."""
    value = _text(text, "url")
    if "://" not in value:
        raise TtsError("URL должен начинаться с http:// или https://")
    scheme, rest = value.split("://", 1)
    scheme = scheme.lower()
    if scheme not in ("http", "https"):
        raise TtsError("URL: схема только http или https")
    if "?" in rest or "#" in rest:
        raise TtsError("URL не должен содержать ? или #")
    if "/" in rest:
        hostpart, path = rest.split("/", 1)
        path = "/" + path
    else:
        hostpart, path = rest, ""
    if not hostpart:
        raise TtsError("URL без хоста")
    if "@" in hostpart:
        raise TtsError("URL с логином не поддерживается")
    if any(char in hostpart for char in (" ", "\t")):
        raise TtsError("URL: пробел в хосте")
    port = None
    if hostpart.startswith("["):
        end = hostpart.find("]")
        if end < 0:
            raise TtsError("URL: незакрытая скобка IPv6")
        host = hostpart[1:end]
        tail = hostpart[end + 1:]
        if tail:
            if not tail.startswith(":"):
                raise TtsError("URL: лишние символы после IPv6")
            port = tail[1:]
    else:
        if hostpart.count(":") > 1:
            raise TtsError("URL: лишние двоеточия")
        if ":" in hostpart:
            host, port = hostpart.split(":", 1)
        else:
            host = hostpart
    if not host:
        raise TtsError("URL без хоста")
    if port:
        try:
            port = int(port)
        except ValueError:
            raise TtsError("URL: порт не число")
        if port < 1 or port > 65535:
            raise TtsError("URL: порт вне 1…65535")
    else:
        port = 443 if scheme == "https" else 80
    path = path.rstrip("/")
    if any(char in path for char in (" ", "\t")):
        raise TtsError("URL: пробел в пути")
    if not path.endswith(ENDPOINT):
        path += ENDPOINT
    return host, port, path, scheme == "https"


def _u16(data, offset):
    return data[offset] | (data[offset + 1] << 8)


def _u32(data, offset):
    return (data[offset] | (data[offset + 1] << 8)
            | (data[offset + 2] << 16) | (data[offset + 3] << 24))


def parse_wav(body):
    """Разобрать WAV: `(pcm, rate)`; нужен `s16le` моно."""
    data = bytes(body)
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise TtsError("Piper: ответ не WAV")
    pos = 12
    rate = None
    channels = None
    width = None
    pcm = None
    while pos + 8 <= len(data):
        chunk = data[pos:pos + 4]
        size = _u32(data, pos + 4)
        start = pos + 8
        if start + size > len(data):
            raise TtsError("Piper: обрезанный WAV")
        if chunk == b"fmt " and size >= 16:
            channels = _u16(data, start + 2)
            rate = _u32(data, start + 4)
            width = _u16(data, start + 14) // 8
        elif chunk == b"data":
            pcm = data[start:start + size]
        pos = start + size + (size & 1)
    if pcm is None or not pcm:
        raise TtsError("Piper: пустой WAV")
    if channels != 1 or width != 2:
        raise TtsError(
            "Piper: нужен моно s16le, получено channels={} width={}".format(
                channels, width))
    if rate is None:
        raise TtsError("Piper: в WAV нет частоты")
    return pcm, int(rate)


def _error_text(body):
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        try:
            return body.decode("utf-8").strip()[:200]
        except Exception:
            return ""
    if isinstance(data, dict):
        for name in ("error", "message", "detail"):
            value = data.get(name)
            if isinstance(value, str) and value:
                return value
    return ""


def _network_error(exc):
    return str(exc).startswith("сеть:")


class PiperHttpEngine(Engine):
    """Синтез через локальный HTTP-сервис Piper."""

    name = "piper_http"
    version = "1"

    def __init__(self):
        Engine.__init__(self)
        self.host = None
        self.port = None
        self.path = None
        self.secure = False
        self.voice = None
        self.speed = 1.0
        self.sample_rate = DEFAULT_RATE
        self.timeout = DEFAULT_TIMEOUT
        self.retries = 1
        self.retry_delay = DEFAULT_RETRY_DELAY
        self.calls = 0
        self._transport = http

    def open(self, voice=None, rate=1.0, pitch=1.0, **options):
        key_file = options.get("key_file", DEFAULT_KEY_FILE)
        url = _pick(options, "url", URL_NAMES, key_file)
        if not url:
            raise TtsError(
                "Piper: нет адреса; задайте url или PIPER_URL")
        self.host, self.port, self.path, self.secure = parse_url(url)
        value = _pick(options, "piper_rate", RATE_NAMES, key_file)
        if value is not None:
            self.sample_rate = _integer(
                int(value) if isinstance(value, str) else value,
                "piper_rate", 8000, 48000)
        else:
            self.sample_rate = DEFAULT_RATE
        self.voice = None if voice is None else str(voice)
        self.speed = _number(
            options.get("speed", rate), "speed", 0.5, 2.0)
        self.timeout = _number(
            options.get("timeout", DEFAULT_TIMEOUT), "timeout", 1, 120)
        self.retries = _integer(
            options.get("retries", 1), "retries", 0, 5)
        self.retry_delay = _number(
            options.get("retry_delay", DEFAULT_RETRY_DELAY),
            "retry_delay", 0, 10)
        self._transport = options.get("transport") or http
        self.calls = 0
        self._opened = True
        return self

    def capabilities(self):
        return {
            "stream": False,
            "ssml": False,
            "rate": True,
            "pitch": False,
            "voices": False,
        }

    def cache_tag(self):
        return "{}:{}:{}:{}:{}:{:.2f}".format(
            self.name, self.version, self.host, self.port,
            self.sample_rate, self.speed)

    def format(self):
        self._require_opened()
        return AudioFormat(self.sample_rate)

    def _payload(self, text):
        return {
            "text": text,
            "length_scale": 1.0 / self.speed,
        }

    def _audio(self, status, body):
        if status == 200:
            pcm, rate = parse_wav(body)
            if rate != self.sample_rate:
                raise TtsError(
                    "Piper: частота {} не совпадает с {}; "
                    "задайте PIPER_RATE={}".format(
                        rate, self.sample_rate, rate))
            return pcm
        detail = _error_text(body)
        if status == 400:
            message = "Piper: 400 - неверный запрос"
        elif status == 404:
            message = "Piper: 404 - адрес не найден"
        elif status == 500:
            message = "Piper: 500 - ошибка сервиса"
        elif status == 503:
            message = "Piper: 503 - сервис недоступен"
        else:
            message = "Piper: HTTP {}".format(status)
        if detail:
            message = "{}: {}".format(message, detail)
        raise TtsError(message)

    def _pause(self):
        if self.retry_delay > 0:
            time.sleep(self.retry_delay)

    def synthesize(self, text):
        self._require_opened()
        text = _text(text, "text")
        if len(text) > MAX_CHARS:
            raise TtsError(
                "Piper: текст {} символов, максимум {}".format(
                    len(text), MAX_CHARS))
        body = json.dumps(self._payload(text)).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        attempt = 0
        while True:
            try:
                status, _headers, payload = self._transport.post(
                    self.host, self.path, body, headers=headers,
                    timeout=self.timeout, secure=self.secure,
                    port=self.port)
            except TtsError as exc:
                if attempt >= self.retries or not _network_error(exc):
                    raise
                attempt += 1
                self._pause()
                continue
            if status >= 500 and attempt < self.retries:
                attempt += 1
                self._pause()
                continue
            self.calls += 1
            return self._audio(status, payload)

    def close(self):
        self.host = None
        self.port = None
        self.path = None
        self._opened = False
