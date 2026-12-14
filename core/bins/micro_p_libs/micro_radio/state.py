"""Последняя станция радио: JSON рядом с `radio.txt`.

Файл маленький и необязательный: без него радио работает как раньше.
Запись атомарная - временный файл и `rename`. Ошибки чтения и записи
не поднимаются: `load_last()` отдаёт `None`, `save_last()` - `False`.
"""

import json
import os

STATE_VERSION = 1
DEFAULT_STATE = "radio_state.json"


def load_last(path):
    """Вернуть последнюю станцию `{name, url, source}` или None."""
    try:
        with open(str(path), "r") as handle:
            data = json.loads(handle.read())
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if data.get("version") != STATE_VERSION:
        return None
    url = data.get("url")
    if not isinstance(url, str) or not url.strip():
        return None
    name = data.get("name")
    source = data.get("source")
    return {
        "name": name if isinstance(name, str) else "",
        "url": url.strip(),
        "source": source if isinstance(source, str) else "",
    }


def save_last(path, station):
    """Атомарно сохранить станцию; `True` при успехе."""
    if not isinstance(station, dict):
        return False
    url = station.get("url")
    if not isinstance(url, str) or not url.strip():
        return False
    name = station.get("name")
    source = station.get("source")
    data = {
        "version": STATE_VERSION,
        "name": name if isinstance(name, str) else "",
        "url": url.strip(),
        "source": source if isinstance(source, str) else "",
    }
    target = str(path)
    temp = target + ".tmp"
    try:
        with open(temp, "w") as handle:
            json.dump(data, handle)
        os.rename(temp, target)
        return True
    except Exception:
        try:
            os.remove(temp)
        except Exception:
            pass
        return False


def clear_last(path):
    """Удалить сохранённую последнюю станцию; `True`, если файл был."""
    try:
        os.remove(str(path))
        return True
    except Exception:
        return False
