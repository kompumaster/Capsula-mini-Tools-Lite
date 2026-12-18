"""Whisper: локальный HTTP-сервер faster-whisper.

`POST /recognize` с телом - PCM `s16le` моно; ответ - `{"text": "..."}`.
Адрес задаётся `WHISPER_URL` в `/home/.env` или параметром `url`,
например `http://10.115.0.2:8764`.
"""

import json
import time

from micro_asr import audio
from micro_asr.engines.base import AudioFormat, Engine
from micro_asr.errors import AsrError
from micro_asr.net import http

URL_NAMES = ("WHISPER_URL",)
DEFAULT_KEY_FILE = "/home/.env"
DEFAULT_LANGUAGE = "ru-RU"
DEFAULT_TIMEOUT = 60.0
DEFAULT_RETRY_DELAY = 0.5
ENDPOINT = "/recognize"
MAX_SECONDS = 30.0
MAX_BYTES = 4 * 1024 * 1024
MIN_SAMPLE_RATE = 8000
MAX_SAMPLE_RATE = 48000

_LANGUAGE_CHARS = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"
)


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise AsrError("{} должен быть непустой строкой".format(name))
    return value.strip()


def _chars(value, name, allowed):
    value = _text(value, name)
    for char in value:
        if char not in allowed:
            raise AsrError("неверное значение {}: {!r}".format(name, value))
    return value


def _number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AsrError("{} должен быть числом".format(name))
    value = float(value)
    if value < low or value > high:
        raise AsrError("{} должен быть в {}…{}".format(name, low, high))
    return value


def _integer(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        raise AsrError("{} должен быть целым числом".format(name))
    if value < low or value > high:
        raise AsrError("{} должен быть в {}…{}".format(name, low, high))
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
        raise AsrError("URL должен начинаться с http:// или https://")
    scheme, rest = value.split("://", 1)
    scheme = scheme.lower()
    if scheme not in ("http", "https"):
        raise AsrError("URL: схема только http или https")
    if "?" in rest or "#" in rest:
        raise AsrError("URL не должен содержать ? или #")
    if "/" in rest:
        hostpart, path = rest.split("/", 1)
        path = "/" + path
    else:
        hostpart, path = rest, ""
    if not hostpart:
        raise AsrError("URL без хоста")
    if "@" in hostpart:
        raise AsrError("URL с логином не поддерживается")
    if any(char in hostpart for char in (" ", "\t")):
        raise AsrError("URL: пробел в хосте")
    port = None
    if hostpart.startswith("["):
        end = hostpart.find("]")
        if end < 0:
            raise AsrError("URL: незакрытая скобка IPv6")
        host = hostpart[1:end]
        tail = hostpart[end + 1:]
        if tail:
            if not tail.startswith(":"):
                raise AsrError("URL: лишние символы после IPv6")
            port = tail[1:]
    else:
        if hostpart.count(":") > 1:
            raise AsrError("URL: лишние двоеточия")
        if ":" in hostpart:
            host, port = hostpart.split(":", 1)
        else:
            host = hostpart
    if not host:
        raise AsrError("URL без хоста")
    if port:
        try:
            port = int(port)
        except ValueError:
            raise AsrError("URL: порт не число")
        if port < 1 or port > 65535:
            raise AsrError("URL: порт вне 1…65535")
    else:
        port = 443 if scheme == "https" else 80
    path = path.rstrip("/")
    if any(char in path for char in (" ", "\t")):
        raise AsrError("URL: пробел в пути")
    if not path.endswith(ENDPOINT):
        path += ENDPOINT
    return host, port, path, scheme == "https"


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


class WhisperHttpEngine(Engine):
    """Синхронное распознавание через HTTP-сервис faster-whisper."""

    name = "whisper_http"
    version = "1"

    def __init__(self):
        Engine.__init__(self)
        self.host = None
        self.port = None
        self.path = None
        self.secure = False
        self.sample_rate = 16000
        self.language = DEFAULT_LANGUAGE
        self.timeout = DEFAULT_TIMEOUT
        self.retries = 1
        self.retry_delay = DEFAULT_RETRY_DELAY
        self.calls = 0
        self._transport = http

    def open(self, language=None, sample_rate=16000, **options):
        self.language = _chars(
            DEFAULT_LANGUAGE if language is None else language,
            "language", _LANGUAGE_CHARS)
        self.sample_rate = _integer(
            sample_rate, "sample_rate", MIN_SAMPLE_RATE, MAX_SAMPLE_RATE)
        key_file = options.get("key_file", DEFAULT_KEY_FILE)
        url = _pick(options, "url", URL_NAMES, key_file)
        if not url:
            raise AsrError(
                "Whisper: нет адреса; задайте url или WHISPER_URL")
        self.host, self.port, self.path, self.secure = parse_url(url)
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
            "languages": True,
        }

    def format(self):
        self._require_opened()
        return AudioFormat(self.sample_rate)

    def max_seconds(self):
        return MAX_SECONDS

    def max_bytes(self):
        return MAX_BYTES

    def _path(self):
        return "{}?rate={}&language={}".format(
            self.path, self.sample_rate, self.language)

    def _result(self, status, body):
        if status == 200:
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                raise AsrError("Whisper: не разобрать ответ")
            if not isinstance(data, dict):
                raise AsrError("Whisper: не разобрать ответ")
            text = data.get("text")
            if not isinstance(text, str):
                raise AsrError("Whisper: в ответе нет text")
            return text.strip()
        detail = _error_text(body)
        if status == 400:
            message = "Whisper: 400 - неверный запрос"
        elif status == 404:
            message = "Whisper: 404 - адрес не найден"
        elif status == 413:
            message = "Whisper: 413 - аудио слишком большое"
        elif status == 500:
            message = "Whisper: 500 - ошибка сервиса"
        elif status == 503:
            message = "Whisper: 503 - сервис недоступен"
        else:
            message = "Whisper: HTTP {}".format(status)
        if detail:
            message = "{}: {}".format(message, detail)
        raise AsrError(message)

    def _pause(self):
        if self.retry_delay > 0:
            time.sleep(self.retry_delay)

    def recognize(self, pcm):
        self._require_opened()
        audio.validate_pcm(pcm)
        if not pcm:
            raise AsrError("пустое аудио")
        seconds = audio.duration(pcm, self.sample_rate)
        if seconds > MAX_SECONDS:
            raise AsrError(
                "Whisper: аудио {:.1f} с длиннее 30 с".format(seconds))
        if len(pcm) > MAX_BYTES:
            raise AsrError(
                "Whisper: аудио {} байт больше {}".format(
                    len(pcm), MAX_BYTES))
        headers = {"Content-Type": "application/octet-stream"}
        path = self._path()
        attempt = 0
        while True:
            try:
                status, _headers, body = self._transport.post(
                    self.host, path, pcm, headers=headers,
                    timeout=self.timeout, secure=self.secure,
                    port=self.port)
            except AsrError as exc:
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
            return self._result(status, body)

    def close(self):
        self.host = None
        self.port = None
        self.path = None
        self._opened = False
