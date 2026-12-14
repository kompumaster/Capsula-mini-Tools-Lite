"""Недоступные станции: отдельный JSON рядом с `radio.txt`.

Файл переживает обновление списков из m3u и пересборку
`radio_cache.json`. Запись атомарная; отсутствующий или битый файл
читается как пустой, ошибки записи не поднимаются.

Запись ищется сначала по точному URL, затем по нормализованному имени
и источнику - это позволяет сохранить пометку, если в m3u поменялся
URL той же станции.
"""

import json
import os
import time

from micro_radio.text import normalize

UNAVAILABLE_VERSION = 1
DEFAULT_UNAVAILABLE = "radio_unavailable.json"


def empty():
    return {"version": UNAVAILABLE_VERSION, "stations": {}}


def _text(value):
    return value if isinstance(value, str) else ""


def _int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def _clean_entry(key, meta):
    if not isinstance(key, str) or not key.strip():
        return None, None
    if not isinstance(meta, dict):
        return None, None
    url = meta.get("url")
    if not isinstance(url, str) or not url.strip():
        url = key
    url = url.strip()
    if not url:
        return None, None
    return key.strip(), {
        "name": _text(meta.get("name")),
        "url": url,
        "source": _text(meta.get("source")),
        "reason": _text(meta.get("reason")),
        "failures": _int(meta.get("failures")),
        "failed_at": _int(meta.get("failed_at")),
    }


def load(path):
    """Прочитать пометки; при ошибке вернуть пустую структуру."""
    try:
        with open(str(path), "r") as handle:
            data = json.loads(handle.read())
    except Exception:
        return empty()
    if not isinstance(data, dict):
        return empty()
    if data.get("version") != UNAVAILABLE_VERSION:
        return empty()
    entries = data.get("stations")
    if not isinstance(entries, dict):
        return empty()
    clean = {}
    for key, meta in entries.items():
        name, entry = _clean_entry(key, meta)
        if name is not None:
            clean[name] = entry
    return {"version": UNAVAILABLE_VERSION, "stations": clean}


def save(path, data):
    """Атомарно сохранить пометки; `True` при успехе."""
    if not isinstance(data, dict):
        return False
    stations = data.get("stations")
    if not isinstance(stations, dict):
        return False
    payload = {"version": UNAVAILABLE_VERSION, "stations": stations}
    target = str(path)
    temp = target + ".tmp"
    try:
        with open(temp, "w") as handle:
            json.dump(payload, handle)
        os.rename(temp, target)
        return True
    except Exception:
        try:
            os.remove(temp)
        except Exception:
            pass
        return False


def _fields(station):
    if isinstance(station, str):
        return station.strip(), "", ""
    if not isinstance(station, dict):
        return "", "", ""
    url = station.get("url")
    name = station.get("name")
    source = station.get("source")
    url = url.strip() if isinstance(url, str) else ""
    name = name if isinstance(name, str) else ""
    source = source if isinstance(source, str) else ""
    return url, name, source


def find_key(data, station):
    """Найти ключ пометки: URL, затем имя+источник."""
    if not isinstance(data, dict):
        return None
    stations = data.get("stations")
    if not isinstance(stations, dict):
        return None
    url, name, source = _fields(station)
    if url and url in stations:
        return url
    if not name or not source:
        return None
    wanted = normalize(name)
    if not wanted:
        return None
    for key, meta in stations.items():
        if not isinstance(meta, dict):
            continue
        if normalize(_text(meta.get("name"))) != wanted:
            continue
        if _text(meta.get("source")) == source:
            return key
    return None


def mark(data, station, reason="", now=None):
    """Пометить станцию недоступной; вернуть True при изменении."""
    if not isinstance(data, dict):
        return False
    stations = data.get("stations")
    if not isinstance(stations, dict):
        return False
    url, name, source = _fields(station)
    if not url:
        return False
    key = find_key(data, station)
    previous = stations.pop(key, None) if key and key != url else None
    if previous is None and key is not None:
        previous = stations.get(key)
    if previous is None and isinstance(stations.get(url), dict):
        previous = stations.get(url)
    failures = 1
    if isinstance(previous, dict):
        failures = _int(previous.get("failures")) + 1
        if not name:
            name = _text(previous.get("name"))
        if not source:
            source = _text(previous.get("source"))
    if now is None:
        try:
            now = int(time.time())
        except Exception:
            now = 0
    stations[url] = {
        "name": name,
        "url": url,
        "source": source,
        "reason": _text(reason),
        "failures": failures,
        "failed_at": _int(now),
    }
    return True


def clear(data, station):
    """Снять пометку; вернуть True, если запись была удалена."""
    if not isinstance(data, dict):
        return False
    stations = data.get("stations")
    if not isinstance(stations, dict):
        return False
    key = find_key(data, station)
    if key is None:
        return False
    stations.pop(key, None)
    return True


def match(data, station):
    """Вернуть запись пометки для станции или None."""
    key = find_key(data, station)
    if key is None:
        return None
    meta = data.get("stations", {}).get(key)
    return meta if isinstance(meta, dict) else None


def apply(stations, data):
    """Проставить `station["unavailable"]`; вернуть число применённых."""
    applied = 0
    if not isinstance(data, dict):
        return applied
    items = data.get("stations")
    if not isinstance(items, dict):
        return applied
    for station in stations:
        if not isinstance(station, dict):
            continue
        key = find_key(data, station)
        if key is None:
            if "unavailable" in station:
                station.pop("unavailable")
            continue
        meta = items.get(key)
        if not isinstance(meta, dict):
            if "unavailable" in station:
                station.pop("unavailable")
            continue
        url, name, source = _fields(station)
        if key != url and url:
            items.pop(key)
            remapped = dict(meta)
            remapped["url"] = url
            if name:
                remapped["name"] = name
            if source:
                remapped["source"] = source
            items[url] = remapped
        station["unavailable"] = True
        applied += 1
    return applied
