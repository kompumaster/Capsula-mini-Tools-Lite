"""Каталог станций: `radio.txt` -> m3u-источники -> JSON-кэш.

`radio.txt` лежит рядом с `a_settings.ini` и содержит по одной ссылке
на m3u-плейлист в строке. Каждый плейлист скачивается, разбирается и
превращается в список станций. Результат кэшируется в
`radio_cache.json` рядом с `radio.txt`.

Кэш живёт 3 дня. Если источник не ответил, его станции берутся из
старого кэша; если сети нет совсем, используется весь кэш.
"""

import json
import os
import time

from micro_player.net.http import start
from micro_player.playlist.m3u import parse as parse_playlist
from micro_player.url import parse as parse_url
from micro_radio.errors import RadioError
from micro_radio.text import match_keys
from micro_radio.unavailable import (
    DEFAULT_UNAVAILABLE, apply as apply_unavailable,
    load as load_unavailable, save as save_unavailable)

DEFAULT_SOURCE = "radio.txt"
DEFAULT_CACHE = "radio_cache.json"
CACHE_VERSION = 3
TTL_SECONDS = 3 * 24 * 60 * 60
PLAYLIST_LIMIT = 2 * 1024 * 1024
READ_CHUNK = 16384
DEFAULT_TIMEOUT = 10.0


class Catalog:
    """Разобранный каталог станций."""

    def __init__(self, stations, sources, built_at=0, from_cache=False,
                 cache_path=None, unavailable_path=None):
        self.stations = list(stations)
        self.sources = list(sources)
        self.built_at = int(built_at)
        self.from_cache = bool(from_cache)
        self.cache_path = cache_path
        self.unavailable_path = unavailable_path

    def __len__(self):
        return len(self.stations)

    def failed_sources(self):
        return [item for item in self.sources if not item.get("ok")]


def _dirname(path):
    index = max(path.rfind("/"), path.rfind("\\"))
    return path[:index] if index >= 0 else ""


def _join(directory, name):
    return directory + "/" + name if directory else name


def _fnv1a(text):
    value = 0x811C9DC5
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 0x01000193) & 0xFFFFFFFF
    return "%08x" % value


def read_sources(text):
    """Строки `radio.txt` -> список URL; комментарии и пустые строки."""
    sources = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        lower = line.lower()
        if not (lower.startswith("http://")
                or lower.startswith("https://")):
            raise RadioError("radio.txt: нужна http(s)-ссылка: {}".format(
                line))
        if line not in sources:
            sources.append(line)
    return sources


def fetch_playlist(url, timeout=DEFAULT_TIMEOUT):
    """Скачать m3u-плейлист как текст."""
    response = start(url, timeout=timeout)
    try:
        if response.status not in (200, 206):
            raise RadioError("источник {}: код {}".format(
                url, response.status))
        data = bytearray()
        while len(data) < PLAYLIST_LIMIT:
            part = response.read(READ_CHUNK)
            if not part:
                break
            data.extend(part)
        return bytes(data).decode("utf-8", "replace")
    except RadioError:
        raise
    except Exception as exc:
        raise RadioError("источник {}: {}".format(url, exc))
    finally:
        response.close()


def _host(url):
    try:
        return parse_url(url).host
    except Exception:
        return url


def stations_from_m3u(text, source_url, source_name=None):
    """Разобрать m3u-список станций."""
    parsed = parse_playlist(text, source_url)
    if parsed["kind"] != "list":
        raise RadioError(
            "{}: HLS-плейлист не является списком станций".format(
                source_name or source_url))
    stations = []
    for entry in parsed["data"]:
        url = entry.get("url")
        if not url:
            continue
        lower = url.lower()
        if not (lower.startswith("http://")
                or lower.startswith("https://")):
            continue
        name = (entry.get("title") or "").strip()
        if not name:
            name = _host(url)
        stations.append({
            "name": name,
            "url": url,
            "source": source_name or source_url,
        })
    return stations


def _read_cache(path):
    try:
        with open(path, "r") as handle:
            data = json.loads(handle.read())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        return None
    if not isinstance(data.get("stations"), list):
        return None
    return data


def _write_cache(path, data):
    tmp = path + ".tmp"
    try:
        with open(tmp, "w") as handle:
            json.dump(data, handle)
        os.rename(tmp, path)
        return True
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass
        return False


def _dedupe(stations):
    seen = set()
    result = []
    for station in stations:
        url = station.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        result.append(station)
    return result


def _apply_unavailable(catalog, path):
    if not path:
        return catalog
    store = load_unavailable(path)
    before = list(store["stations"].keys())
    apply_unavailable(catalog.stations, store)
    after = list(store["stations"].keys())
    if before != after:
        save_unavailable(path, store)
    return catalog


def load(path=None, cache_path=None, ttl=TTL_SECONDS, force=False,
         timeout=DEFAULT_TIMEOUT, now=None, fetch=None,
         unavailable_path=None):
    """Загрузить каталог; при свежем кэше сеть не нужна."""
    path = path or DEFAULT_SOURCE
    if cache_path is None:
        cache_path = _join(_dirname(path), DEFAULT_CACHE)
    if unavailable_path is None:
        unavailable_path = _join(_dirname(path), DEFAULT_UNAVAILABLE)
    try:
        with open(path, "r") as handle:
            text = handle.read()
    except OSError as exc:
        raise RadioError("не открыть {}: {}".format(path, exc))
    sources = read_sources(text)
    if not sources:
        raise RadioError("{}: нет источников".format(path))
    sources_hash = _fnv1a(text)
    stamp = int(time.time()) if now is None else int(now)
    cached = _read_cache(cache_path)
    if (cached and not force
            and cached.get("sources_hash") == sources_hash
            and 0 <= stamp - int(cached.get("built_at", 0)) < int(ttl)):
        result = Catalog(
            cached["stations"], cached.get("sources", []),
            cached.get("built_at", 0), from_cache=True,
            cache_path=cache_path, unavailable_path=unavailable_path)
        return _apply_unavailable(result, unavailable_path)

    fetcher = fetch or fetch_playlist
    stations = []
    statuses = []
    ok_count = 0
    for url in sources:
        try:
            playlist = fetcher(url, timeout)
        except RadioError as exc:
            statuses.append({"url": url, "ok": False, "error": str(exc)})
            continue
        except Exception as exc:
            statuses.append({"url": url, "ok": False, "error": str(exc)})
            continue
        try:
            items = stations_from_m3u(playlist, url, url)
        except RadioError as exc:
            statuses.append({"url": url, "ok": False, "error": str(exc)})
            continue
        stations.extend(items)
        statuses.append({"url": url, "ok": True, "error": None})
        ok_count += 1

    if ok_count == 0:
        if cached and cached.get("stations"):
            result = Catalog(
                cached["stations"], statuses, cached.get("built_at", 0),
                from_cache=True, cache_path=cache_path,
                unavailable_path=unavailable_path)
            return _apply_unavailable(result, unavailable_path)
        errors = "; ".join(item["error"] for item in statuses)
        raise RadioError("каталог недоступен: {}".format(errors))

    if cached:
        failed = set()
        for item in statuses:
            if not item["ok"]:
                failed.add(item["url"])
        for station in cached.get("stations", []):
            if station.get("source") in failed:
                stations.append(station)

    stations = _dedupe(stations)
    for station in stations:
        if not station.get("keys"):
            station["keys"] = match_keys(station["name"])["keys"]
    result = Catalog(stations, statuses, stamp, from_cache=False,
                     cache_path=cache_path,
                     unavailable_path=unavailable_path)
    _write_cache(cache_path, {
        "version": CACHE_VERSION,
        "built_at": stamp,
        "sources_hash": sources_hash,
        "sources": statuses,
        "stations": stations,
    })
    return _apply_unavailable(result, unavailable_path)
