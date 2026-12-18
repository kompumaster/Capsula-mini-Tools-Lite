"""OpenCode: удалённый сервер OpenCode как LLM-движок.

Каждый запрос идёт через сессию OpenCode: агент получает инструменты
(включая MCP-серверы), выполняет их и возвращает финальный текст.

- `POST /api/session` - создать сессию с нужной моделью;
- `POST /api/session/{id}/prompt` - отправить сообщение;
- `POST /api/experimental/session/{id}/wait` - дождаться завершения;
- `GET /api/session/{id}/message?type=assistant` - взять ответ;
- `DELETE /api/session/{id}` - удалить временную сессию.

Настройки берутся из окружения или `/home/.env`:

- `OPENCODE_URL` - полный адрес сервера, например
  `http://10.115.0.2:49374`;
- `OPENCODE_PASSWORD` - пароль Basic auth;
- `OPENCODE_USER` - пользователь Basic auth, по умолчанию `opencode`;
- `OPENCODE_PROVIDER` - провайдер модели, например `strata`;
- `OPENCODE_MODEL` - id модели, например `qwen4-35b-a3b-ud-iq4_xs`;
  можно задать как `provider/id`;
- `OPENCODE_AGENT` - агент OpenCode, по умолчанию серверный `build`;
- `OPENCODE_ALLOW` - список разрешённых действий через запятую, например
  `home-assistant_*`; остальные действия (включая Code Mode `execute`)
  запрещаются в сессии.

Если модель задана без провайдера, движок узнаёт провайдера через
`GET /api/model`. Без `OPENCODE_MODEL` используется модель сервера по
умолчанию.

Как и у `openai`, ошибки настройки и запроса возвращаются текстом
ответа и помечаются `last_error`; клиент такой ответ не пишет в
историю.
"""

import json
import time

from micro_llm.engine.base import Engine, check_messages
from micro_llm.errors import LlmError
from micro_llm.net import http

URL_NAMES = ("OPENCODE_URL",)
PASSWORD_NAMES = ("OPENCODE_PASSWORD",)
USER_NAMES = ("OPENCODE_USER",)
MODEL_NAMES = ("OPENCODE_MODEL",)
PROVIDER_NAMES = ("OPENCODE_PROVIDER",)
AGENT_NAMES = ("OPENCODE_AGENT",)
ALLOW_NAMES = ("OPENCODE_ALLOW",)
DEFAULT_KEY_FILE = "/home/.env"
DEFAULT_USER = "opencode"

SESSION_PATH = "/api/session"
WAIT_PATH = "/api/experimental/session/{}/wait"
MESSAGES_SUFFIX = "/message?type=assistant&order=desc&limit=5"
MODEL_PATH = "/api/model"

DEFAULT_TIMEOUT = 30.0
DEFAULT_RETRY_DELAY = 0.5
MAX_ERROR_BYTES = 64 * 1024

_ERROR_HINTS = {
    400: "неверный запрос",
    401: "пароль не принят",
    403: "доступ запрещён",
    404: "адрес не найден",
    409: "конфликт состояния",
    422: "неверные параметры",
    429: "превышен лимит",
    500: "ошибка сервиса",
    502: "провайдер недоступен",
    503: "сервис перегружен",
}


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise LlmError("{} должен быть непустой строкой".format(name))
    return value.strip()


def _number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LlmError("{} должен быть числом".format(name))
    value = float(value)
    if value < low or value > high:
        raise LlmError("{} должен быть в {}…{}".format(name, low, high))
    return value


def _integer(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        raise LlmError("{} должен быть целым числом".format(name))
    if value < low or value > high:
        raise LlmError("{} должен быть в {}…{}".format(name, low, high))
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
    """Опция, окружение, файл; None, если нигде нет."""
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
    """Разобрать адрес сервера: `(host, port, prefix, secure)`."""
    value = _text(text, "url")
    if "://" not in value:
        raise LlmError(
            "URL должен начинаться с http:// или https://")
    scheme, rest = value.split("://", 1)
    scheme = scheme.lower()
    if scheme not in ("http", "https"):
        raise LlmError("URL: схема только http или https")
    if "?" in rest or "#" in rest:
        raise LlmError("URL не должен содержать ? или #")
    if "/" in rest:
        hostpart, path = rest.split("/", 1)
        path = "/" + path
    else:
        hostpart, path = rest, ""
    if not hostpart:
        raise LlmError("URL без хоста")
    if "@" in hostpart:
        raise LlmError("URL с логином не поддерживается")
    if any(char in hostpart for char in (" ", "\t")):
        raise LlmError("URL: пробел в хосте")

    port = None
    if hostpart.startswith("["):
        end = hostpart.find("]")
        if end < 0:
            raise LlmError("URL: незакрытая скобка IPv6")
        host = hostpart[1:end]
        tail = hostpart[end + 1:]
        if tail:
            if not tail.startswith(":"):
                raise LlmError("URL: лишние символы после IPv6")
            port = tail[1:]
    else:
        if hostpart.count(":") > 1:
            raise LlmError("URL: лишние двоеточия")
        if ":" in hostpart:
            host, port = hostpart.split(":", 1)
        else:
            host = hostpart
    if not host:
        raise LlmError("URL без хоста")
    if port:
        try:
            port = int(port)
        except ValueError:
            raise LlmError("URL: порт не число")
        if port < 1 or port > 65535:
            raise LlmError("URL: порт вне 1…65535")
    else:
        port = 443 if scheme == "https" else 80

    path = path.rstrip("/")
    if any(char in path for char in (" ", "\t")):
        raise LlmError("URL: пробел в пути")
    return host, port, path, scheme == "https"


def _endpoint(prefix, suffix):
    """Путь API относительно префикса адреса сервера."""
    if prefix.endswith(suffix):
        return prefix
    return prefix + suffix


def _b64(data):
    try:
        import binascii
    except ImportError:
        import ubinascii as binascii
    value = binascii.b2a_base64(data).strip()
    if isinstance(value, bytes):
        value = value.decode("ascii")
    return value


def _basic_auth(user, password):
    raw = (user + ":" + password).encode("utf-8")
    return "Basic " + _b64(raw)


def _render_prompt(messages):
    """Собрать `messages` в одну строку для `generate/text`."""
    parts = []
    for item in messages:
        role = item["role"]
        content = item["content"]
        if role == "system":
            parts.append(content)
        elif role == "user":
            parts.append("Пользователь: " + content)
        else:
            parts.append("Ассистент: " + content)
    if (len(messages) == 1 and messages[0]["role"] == "user"):
        return messages[0]["content"]
    return "\n\n".join(parts)


def _network_error(exc):
    return str(exc).startswith("сеть:")


def _failure(exc):
    text = str(exc)
    if text.startswith("OpenCode:"):
        return text
    return "OpenCode: " + text


def _error_text(body):
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    if isinstance(error, dict):
        for name in ("message", "type", "code"):
            value = error.get(name)
            if isinstance(value, str) and value:
                return value
    for name in ("message", "error", "_tag"):
        value = data.get(name)
        if isinstance(value, str) and value:
            return value
    return ""


class OpenCodeEngine(Engine):
    """Удалённый OpenCode: `messages` → текст ответа."""

    name = "opencode"
    version = "1"

    def __init__(self):
        Engine.__init__(self)
        self.model_name = None
        self.provider = None
        self.agent_name = None
        self.allow = []
        self.host = None
        self.port = None
        self.prefix = ""
        self.secure = True
        self.timeout = DEFAULT_TIMEOUT
        self.retries = 1
        self.retry_delay = DEFAULT_RETRY_DELAY
        self.calls = 0
        self.last_usage = None
        self._auth = None
        self._config_error = None
        self._model_cache = None
        self._transport = http

    def open(self, model=None, **options):
        self.last_error = None
        self._config_error = None
        self._model_cache = None
        self.model_name = None
        self.provider = None
        self.agent_name = None
        self.allow = []
        self._auth = None
        self.calls = 0
        self.last_usage = None
        self._opened = True

        try:
            self.timeout = _number(
                options.get("timeout", DEFAULT_TIMEOUT), "timeout", 1, 120)
            self.retries = _integer(
                options.get("retries", 1), "retries", 0, 5)
            self.retry_delay = _number(
                options.get("retry_delay", DEFAULT_RETRY_DELAY),
                "retry_delay", 0, 10)
            self._transport = options.get("transport") or http
        except LlmError as exc:
            self._config_error = _failure(exc)
            return self

        key_file = options.get("key_file", DEFAULT_KEY_FILE)
        problems = []

        url = _pick(options, "url", URL_NAMES, key_file)
        if not url:
            problems.append("нет OPENCODE_URL")
        else:
            try:
                self.host, self.port, self.prefix, self.secure = \
                    parse_url(url)
            except LlmError as exc:
                problems.append(str(exc))

        password = options.get("password")
        if password is None:
            password = _pick({}, "password", PASSWORD_NAMES, key_file)
        if not password:
            problems.append("нет OPENCODE_PASSWORD")
        else:
            try:
                password = _text(password, "password")
            except LlmError as exc:
                problems.append(str(exc))
                password = None

        user = _pick(options, "user", USER_NAMES, key_file)
        if user is None:
            user = DEFAULT_USER
        try:
            user = _text(user, "user")
        except LlmError as exc:
            problems.append(str(exc))
            user = DEFAULT_USER
        if password:
            self._auth = _basic_auth(user, password)

        value = model if model is not None else _pick(
            options, "model", MODEL_NAMES, key_file)
        if value is not None:
            try:
                self.model_name = _text(value, "model")
            except LlmError as exc:
                problems.append(str(exc))
        provider = _pick(options, "provider", PROVIDER_NAMES, key_file)
        if provider is not None:
            try:
                self.provider = _text(provider, "provider")
            except LlmError as exc:
                problems.append(str(exc))
        agent = _pick(options, "agent", AGENT_NAMES, key_file)
        if agent is not None:
            try:
                self.agent_name = _text(agent, "agent")
            except LlmError as exc:
                problems.append(str(exc))
        allow = options.get("allow")
        if allow is None:
            allow = _pick({}, "allow", ALLOW_NAMES, key_file)
        if allow is not None:
            try:
                if isinstance(allow, str):
                    self.allow = [
                        item.strip() for item in allow.split(",")
                        if item.strip()]
                elif isinstance(allow, (list, tuple)):
                    self.allow = [
                        _text(item, "allow") for item in allow]
                else:
                    raise LlmError(
                        "allow должен быть строкой или списком")
            except LlmError as exc:
                problems.append(str(exc))

        if problems:
            self._config_error = "OpenCode: " + "; ".join(problems)
        return self

    def capabilities(self):
        return {
            "stream": False,
            "system": True,
        }

    def model(self):
        return self.model_name or ""

    def cache_tag(self):
        return "{}:{}:{}".format(
            self.name, self.version, self.model_name or "default")

    def _headers(self, accept=None):
        headers = {"Authorization": self._auth}
        if accept:
            headers["Accept"] = accept
        return headers

    def _split_model(self, value):
        if "/" not in value:
            raise LlmError(
                "OpenCode: не удалось определить провайдера модели {}".format(
                    value))
        provider, model = value.split("/", 1)
        provider = provider.strip()
        model = model.strip()
        if not provider or not model:
            raise LlmError(
                "OpenCode: неверная модель {!r}".format(value))
        return {"id": model, "providerID": provider}

    def _request(self, method, path, data=None):
        """HTTP-запрос к OpenCode с повторами при сетевых ошибках и 5xx."""
        headers = self._headers()
        body = b""
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            headers["Content-Type"] = "application/json"
        attempt = 0
        while True:
            try:
                if method == "GET":
                    status, _headers, payload = self._transport.get(
                        self.host, path, headers=headers,
                        timeout=self.timeout, secure=self.secure,
                        port=self.port)
                elif method == "DELETE":
                    status, _headers, payload = self._transport.delete(
                        self.host, path, headers=headers,
                        timeout=self.timeout, secure=self.secure,
                        port=self.port)
                else:
                    status, _headers, payload = self._transport.post(
                        self.host, path, body, headers=headers,
                        timeout=self.timeout, secure=self.secure,
                        port=self.port)
            except LlmError as exc:
                if attempt >= self.retries or not _network_error(exc):
                    raise
                attempt += 1
                self._pause()
                continue
            if status >= 500 and attempt < self.retries:
                attempt += 1
                self._pause()
                continue
            return status, payload

    def _resolve_model(self):
        raw = self.model_name
        if not raw:
            return None
        if self.provider:
            model = raw
            if "/" in raw:
                head, tail = raw.split("/", 1)
                if head.strip() == self.provider:
                    model = tail.strip()
            return {"id": model, "providerID": self.provider}
        if self._model_cache is not None:
            return self._model_cache
        if "/" in raw:
            self._model_cache = self._split_model(raw)
            return self._model_cache
        path = _endpoint(self.prefix, MODEL_PATH)
        status, payload = self._request("GET", path)
        if status != 200:
            self._raise_status(status, payload)
        data = self._parse_json(payload, "не разобрать список моделей")
        items = data.get("data") if isinstance(data, dict) else None
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                if (item.get("id") == raw
                        or item.get("modelID") == raw):
                    provider = item.get("providerID")
                    if isinstance(provider, str) and provider.strip():
                        self._model_cache = {
                            "id": raw, "providerID": provider.strip()}
                        return self._model_cache
        raise LlmError(
            "OpenCode: модель {} не найдена на сервере".format(raw))

    def _parse_json(self, body, message):
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception:
            raise LlmError("OpenCode: " + message)
        if not isinstance(data, dict):
            raise LlmError("OpenCode: " + message)
        return data

    def _raise_status(self, status, body):
        detail = _error_text(body)
        hint = _ERROR_HINTS.get(status)
        if hint:
            message = "OpenCode: {} - {}".format(status, hint)
        else:
            message = "OpenCode: HTTP {}".format(status)
        if detail:
            message = "{}: {}".format(message, detail)
        raise LlmError(message)

    def _create_session(self):
        payload = {"title": "micro_agent"}
        ref = self._resolve_model()
        if ref is not None:
            payload["model"] = ref
        if self.agent_name:
            payload["agent"] = self.agent_name
        if self.allow:
            permissions = [
                {"action": "*", "resource": "*", "effect": "deny"}]
            for action in self.allow:
                permissions.append({
                    "action": action, "resource": "*",
                    "effect": "allow"})
            payload["permissions"] = permissions
        path = _endpoint(self.prefix, SESSION_PATH)
        status, body = self._request("POST", path, payload)
        if status != 200:
            self._raise_status(status, body)
        data = self._parse_json(body, "не разобрать ответ сессии")
        item = data.get("data")
        sid = item.get("id") if isinstance(item, dict) else None
        if not isinstance(sid, str) or not sid.strip():
            raise LlmError("OpenCode: сессия без id")
        return sid.strip()

    def _prompt(self, session_id, text):
        path = _endpoint(
            self.prefix, SESSION_PATH + "/" + session_id + "/prompt")
        status, body = self._request("POST", path, {"text": text})
        if status != 200:
            self._raise_status(status, body)

    def _wait(self, session_id):
        path = _endpoint(
            self.prefix, WAIT_PATH.format(session_id))
        status, body = self._request("POST", path, {})
        if status not in (200, 204):
            self._raise_status(status, body)

    def _answer(self, session_id):
        path = _endpoint(
            self.prefix,
            SESSION_PATH + "/" + session_id + MESSAGES_SUFFIX)
        status, body = self._request("GET", path)
        if status != 200:
            self._raise_status(status, body)
        data = self._parse_json(body, "не разобрать ответ")
        items = data.get("data")
        if not isinstance(items, list):
            raise LlmError("OpenCode: не разобрать ответ")
        for message in items:
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if not isinstance(content, list):
                continue
            parts = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") != "text":
                    continue
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
            if parts:
                self.last_usage = message.get("tokens")
                return " ".join(parts)
        raise LlmError("OpenCode: пустой ответ")

    def _delete_session(self, session_id):
        path = _endpoint(
            self.prefix, SESSION_PATH + "/" + session_id)
        try:
            self._request("DELETE", path)
        except Exception:
            pass

    def _pause(self):
        if self.retry_delay > 0:
            time.sleep(self.retry_delay)

    def complete(self, messages):
        """Список сообщений → текст ответа (или текст ошибки)."""
        self._require_opened()
        self.last_error = None
        if self._config_error:
            self.last_error = self._config_error
            return self._config_error
        session_id = None
        try:
            items = check_messages(messages)
            prompt = _render_prompt(items)
            session_id = self._create_session()
            self._prompt(session_id, prompt)
            self._wait(session_id)
            text = self._answer(session_id)
            self.calls += 1
            return text
        except LlmError as exc:
            self.last_error = _failure(exc)
            return self.last_error
        finally:
            if session_id is not None:
                self._delete_session(session_id)

    def stream(self, messages):
        """Ответ одним куском: сессия OpenCode возвращает итоговый текст."""
        text = self.complete(messages)
        if text:
            yield text

    def close(self):
        self._auth = None
        self._model_cache = None
        self._opened = False
