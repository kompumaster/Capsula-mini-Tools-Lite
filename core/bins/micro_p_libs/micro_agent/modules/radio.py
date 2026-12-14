"""Радио для агента: каталог и селектор в агенте, звук в сервисе.

Модуль держит каталог станций и `Selector`, а плеер живёт в отдельном
процессе `micro_player`. Агент присылает только URL и команды
play/stop/suspend/resume; блокирующий `Player.pump()` в цикл агента
больше не попадает.
"""

import time

from micro_agent.core.events import (Event, RADIO_FAILED, RADIO_READY,
                                     RADIO_STARTED, RADIO_STOPPED)
from micro_agent.errors import AgentError
from micro_agent.modules.player_client import (
    DEFAULT_HOST, DEFAULT_PORT, DEFAULT_STATUS_MS, DEFAULT_TIMEOUT,
    PlayerClient)
from micro_radio.catalog import load as load_catalog
from micro_radio.excluded import (
    DEFAULT_EXCLUDED, apply as apply_excluded,
    empty as empty_excluded, load as load_excluded,
    mark as mark_excluded, match as match_excluded,
    save as save_excluded)
from micro_radio.selector import Selector
from micro_radio.state import (
    DEFAULT_STATE, clear_last, load_last, save_last)
from micro_radio.unavailable import (
    DEFAULT_UNAVAILABLE, apply as apply_unavailable,
    clear as clear_unavailable, empty as empty_unavailable,
    load as load_unavailable, mark as mark_unavailable,
    save as save_unavailable)

DEFAULT_FILE = "radio.txt"


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    monotonic = getattr(time, "monotonic", None)
    if monotonic is not None:
        return int(monotonic() * 1000)
    return 0


def _http_status(error):
    text = str(error or "").lower()
    for marker in ("http: код ", "hls: код "):
        index = text.find(marker)
        if index >= 0:
            tail = text[index + len(marker):].strip().split(" ", 1)[0]
            try:
                return int(tail)
            except (TypeError, ValueError):
                return None
    return None


def _error_kind(error, kind=None):
    if kind:
        return kind
    text = str(error or "").strip()
    lower = text.lower()
    if (lower.startswith("таймаут") or "таймаут подготовки" in lower
            or "таймаут открытия" in lower or "таймаут плейлиста" in lower
            or "таймаут сегмента" in lower):
        return "timeout"
    if lower.startswith("сеть:") or lower.startswith("tls:"):
        return "network"
    if "http: код " in lower or "hls: код " in lower:
        return "http"
    if ("формат не поддерживается" in lower or lower.startswith("hls:")
            or "плейлист слишком большой" in lower):
        return "format"
    if "декодер" in lower:
        return "decoder"
    if "поток завершился" in lower:
        return "closed"
    return "player"


def _is_transient_error(error, kind=None):
    kind = _error_kind(error, kind)
    if kind in ("network", "timeout"):
        return True
    if kind == "http":
        status = _http_status(error)
        if status is None:
            return False
        return status in (408, 429) or 500 <= status <= 599
    text = str(error or "").lower()
    if text.startswith("сеть:") or text.startswith("tls:"):
        return True
    if "таймаут" in text:
        return True
    return False


def _dirname(path):
    index = max(path.rfind("/"), path.rfind("\\"))
    return path[:index] if index >= 0 else ""


class RadioModule:
    """Модуль радио в цикле агента."""

    def __init__(self, settings=None, catalog_loader=None,
                 player_client=None, player_host=DEFAULT_HOST,
                 player_port=DEFAULT_PORT, cache_path=None,
                 state_path=None, log=None, unavailable_path=None,
                 excluded_path=None):
        self.settings = settings
        self.log = log
        self.enabled = True
        self.file = DEFAULT_FILE
        self.cache_path = cache_path
        self.state_file = DEFAULT_STATE
        self.state_path = state_path
        self.unavailable_file = DEFAULT_UNAVAILABLE
        self.unavailable_path = unavailable_path
        self.excluded_file = DEFAULT_EXCLUDED
        self.excluded_path = excluded_path
        self.announce = True
        self.announce_auto = True
        self.auto_next = False
        self.max_failures = 3
        self.player_host = player_host
        self.player_port = player_port
        self.player_enabled = True
        self.player_status_ms = DEFAULT_STATUS_MS
        self.player_timeout = DEFAULT_TIMEOUT
        if settings is not None:
            self.enabled = settings.get_bool("radio", "enabled", True)
            self.file = settings.get("radio", "file", DEFAULT_FILE)
            state = settings.get("radio", "state", DEFAULT_STATE)
            if state:
                self.state_file = state
            unavailable = settings.get("radio", "unavailable")
            if unavailable:
                self.unavailable_file = unavailable
            excluded = settings.get("radio", "excluded")
            if excluded:
                self.excluded_file = excluded
            self.announce = settings.get_bool("radio", "announce", True)
            self.announce_auto = settings.get_bool(
                "radio", "announce_auto", True)
            self.auto_next = settings.get_bool("radio", "auto_next", True)
            self.max_failures = settings.get_int(
                "radio", "max_failures", 1, 10)
            self.prepare_timeout_ms = settings.get_int(
                "radio", "prepare_timeout_ms", 1, 120000)
            self.player_enabled = settings.get_bool(
                "player", "enabled", True)
            host = settings.get("player", "host")
            if host:
                self.player_host = host
            self.player_port = settings.get_int(
                "player", "port", 1, 65535)
            self.player_status_ms = settings.get_int(
                "player", "status_ms", 50, 5000)
            self.player_timeout = settings.get_int(
                "player", "timeout_ms", 100, 10000) / 1000.0
            cache = settings.get("radio", "cache")
            if cache:
                self.cache_path = cache
        self.path = self._source_path()
        if self.state_path is None:
            self.state_path = self._state_path()
        else:
            self.state_path = str(self.state_path)
        if self.unavailable_path is None:
            self.unavailable_path = self._unavailable_path()
        else:
            self.unavailable_path = str(self.unavailable_path)
        if self.excluded_path is None:
            self.excluded_path = self._excluded_path()
        else:
            self.excluded_path = str(self.excluded_path)
        if catalog_loader is None:
            catalog_loader = self._load_catalog
        self.catalog_loader = catalog_loader
        self.catalog = None
        self.unavailable = empty_unavailable()
        self.excluded = empty_excluded()
        self.selector = None
        self.station = None
        self.last_station = None
        self.client = player_client
        self._opened = False
        self._playing = None
        self._error = None
        self._was_active = False
        self._suspended = False
        self._starting = False
        self._service_lost = False
        self._lost_station = None
        self._lost_suspended = False
        self._resume_url = None
        self._holding = False
        self._prepared = False
        self._released = False
        self._prepare_started_ms = None

    def _source_path(self):
        file = str(self.file or DEFAULT_FILE)
        if file.startswith("/"):
            return file
        base = _dirname(self.settings.path) if self.settings is not None else ""
        return base + "/" + file if base else file

    def _state_path(self):
        file = str(self.state_file or DEFAULT_STATE)
        if file.startswith("/"):
            return file
        base = _dirname(self.path)
        return base + "/" + file if base else file

    def _unavailable_path(self):
        file = str(self.unavailable_file or DEFAULT_UNAVAILABLE)
        if file.startswith("/"):
            return file
        base = _dirname(self.path)
        return base + "/" + file if base else file

    def _excluded_path(self):
        file = str(self.excluded_file or DEFAULT_EXCLUDED)
        if file.startswith("/"):
            return file
        base = _dirname(self.path)
        return base + "/" + file if base else file

    @staticmethod
    def _load_catalog(path, cache_path=None):
        if cache_path:
            return load_catalog(path, cache_path=cache_path)
        return load_catalog(path)

    # --- жизненный цикл ---------------------------------------------

    def open(self):
        if self._opened:
            return self
        if not self.enabled:
            self._opened = True
            return self
        if not self.player_enabled:
            raise AgentError("плеер выключен")
        try:
            catalog = self.catalog_loader(
                self.path, cache_path=self.cache_path)
        except Exception as exc:
            raise AgentError("радио: {}".format(exc))
        self.catalog = catalog
        self.unavailable = load_unavailable(self.unavailable_path)
        stations = getattr(catalog, "stations", [])
        self.excluded = load_excluded(self.excluded_path)
        before = list(self.excluded["stations"].keys())
        apply_excluded(stations, self.excluded)
        after = list(self.excluded["stations"].keys())
        if before != after:
            save_excluded(self.excluded_path, self.excluded)
        self.unavailable = load_unavailable(self.unavailable_path)
        before = list(self.unavailable["stations"].keys())
        apply_unavailable(stations, self.unavailable)
        after = list(self.unavailable["stations"].keys())
        if before != after:
            save_unavailable(self.unavailable_path, self.unavailable)
        self.selector = Selector(stations)
        self.last_station = load_last(self.state_path)
        if self.last_station:
            url = self.last_station.get("url")
            found = None
            for item in stations:
                if item.get("url") == url:
                    found = item
                    break
            if found is not None:
                clean = {
                    "name": found.get("name") or self.last_station.get(
                        "name") or "",
                    "url": found.get("url") or url,
                    "source": found.get("source") or self.last_station.get(
                        "source") or "",
                }
                if clean != self.last_station:
                    self.last_station = clean
                    save_last(self.state_path, clean)
            if ((found is not None and found.get("excluded"))
                    or match_excluded(self.excluded,
                                      self.last_station) is not None):
                self.last_station = None
                clear_last(self.state_path)
        if self.last_station:
            self.selector.mark_played(self.last_station)
        if self.client is None:
            self.client = PlayerClient(
                host=self.player_host, port=self.player_port,
                status_ms=self.player_status_ms)
        try:
            self.client.open()
            if not self.client.ping():
                raise AgentError("сервис плеера не отвечает")
        except Exception as exc:
            raise AgentError("радио: {}".format(exc))
        self._opened = True
        return self

    def close(self):
        client = self.client
        self.client = None
        self._opened = False
        self.station = None
        if client is None:
            return True
        try:
            client.stop()
        except Exception:
            pass
        try:
            return bool(client.close())
        except Exception:
            return False

    # --- шаг ---------------------------------------------------------

    def _station_by_url(self, url):
        if not url:
            return None
        stations = getattr(self.catalog, "stations", None)
        if not stations and self.selector is not None:
            stations = self.selector.stations
        for station in stations or ():
            if station.get("url") == url:
                return station
        return None

    def _service_failed(self):
        station = self.station
        if station is not None and (self._playing is not None
                                    or self._suspended):
            self._lost_station = station
            self._lost_suspended = bool(self._suspended)
        else:
            self._lost_station = None
            self._lost_suspended = False
        self._service_lost = True
        self._playing = None
        self._starting = False
        self._suspended = False
        self._was_active = False
        self._resume_url = None
        self._holding = False
        self._prepared = False
        self._released = False
        self._prepare_started_ms = None
        self.station = None
        self._error = "плеер не отвечает"
        return Event(RADIO_FAILED, error=self._error, service_lost=True)

    def poll(self, now_ms=None):
        if not self._opened or self.client is None:
            return []
        now = _now_ms() if now_ms is None else int(now_ms)
        events = []
        try:
            status = self.client.poll(now_ms)
        except Exception:
            if self._service_lost:
                return []
            return [self._service_failed()]
        if status.get("service_lost"):
            if self._service_lost:
                return []
            return [self._service_failed()]
        if self._service_lost:
            self._service_lost = False
            self._error = None
            if (self._lost_station is not None
                    and not self._lost_suspended):
                lost = self._lost_station
                self._lost_station = None
                self._lost_suspended = False
                try:
                    self.start(lost, mark=False)
                except Exception:
                    pass
        state = status.get("state")
        url = status.get("url")
        error = status.get("error")
        finished = bool(status.get("finished"))
        if (self.station is None and url and state in (
                "playing", "suspended", "opening", "buffering",
                "ready")):
            found = self._station_by_url(url)
            if found is not None:
                self.station = found
                if state in ("opening", "buffering"):
                    self._starting = True
                elif state == "ready":
                    self._holding = True
                    self._starting = False
                if state == "suspended" and self._resume_url != url:
                    self._resume_url = url
                    try:
                        self.client.resume()
                    except Exception:
                        pass
            else:
                try:
                    self.client.stop()
                except Exception:
                    pass
                self._playing = None
                self._was_active = False
                return []
        station = self.station.get("name") if self.station else None
        station_url = (self.station.get("url")
                       if self.station else None)
        matched = bool(station_url and url == station_url)
        if (state == "ready" and matched and self._holding
                and not self._prepared and not self._released):
            self._prepared = True
            self._starting = False
            self._prepare_started_ms = None
            self._error = None
            events.append(Event(RADIO_READY, station=station, url=url))
        stale_playing = bool(
            self.station is not None and url
            and self.station.get("url") != url)
        if (state == "playing" and url and url != self._playing
                and not stale_playing):
            self._playing = url
            self._error = None
            self._suspended = False
            self._starting = False
            self._resume_url = None
            self._holding = False
            self._prepared = False
            self._released = False
            self._prepare_started_ms = None
            if (self.station is not None
                    and self.station.get("url") == url):
                self._clear_unavailable(self.station)
                self.last_station = self.station
                save_last(self.state_path, self.station)
            events.append(Event(RADIO_STARTED, station=station, url=url))
        stale_error = bool(
            self.station is not None and url
            and self.station.get("url") != url)
        if (state == "error" and error and error != self._error
                and not stale_error):
            self._error = error
            self._playing = None
            self._starting = False
            self._holding = False
            self._prepared = False
            self._released = False
            self._prepare_started_ms = None
            error_kind = _error_kind(error, status.get("error_kind"))
            if self.station is not None:
                if (not url
                        or self.station.get("url") == url):
                    if not _is_transient_error(error, error_kind):
                        self._mark_unavailable(self.station, error)
                events.append(Event(
                    RADIO_FAILED, station=station, url=url, error=error,
                    error_kind=error_kind))
            else:
                self._was_active = False
                try:
                    self.client.stop()
                except Exception:
                    pass
        failed_now = any(item.kind == RADIO_FAILED for item in events)
        ready_now = any(item.kind == RADIO_READY for item in events)
        idle_failed = False
        if (not failed_now and not ready_now
                and self._holding and self._playing is None
                and self.station is not None
                and (state == "idle" or finished)
                and (matched or self._prepared or self._released)):
            reason = error or "поток завершился"
            self._error = reason
            self._playing = None
            self._starting = False
            self._holding = False
            self._prepared = False
            self._released = False
            self._prepare_started_ms = None
            self._was_active = False
            self._mark_unavailable(self.station, reason)
            events.append(Event(RADIO_FAILED, station=station,
                                url=station_url or url, error=reason))
            failed_now = True
            idle_failed = True
        if (not failed_now and not ready_now
                and self._holding and not self._prepared
                and not self._released
                and self._prepare_started_ms is not None
                and now - self._prepare_started_ms
                >= self.prepare_timeout_ms):
            try:
                self.client.stop()
            except Exception:
                pass
            reason = "таймаут подготовки"
            self._error = reason
            self._playing = None
            self._starting = False
            self._holding = False
            self._prepared = False
            self._released = False
            self._prepare_started_ms = None
            self._was_active = False
            events.append(Event(RADIO_FAILED, station=station,
                                url=station_url, error=reason,
                                error_kind="timeout"))
            failed_now = True
        if (state == "idle" and self._was_active
                and not self._starting and not self._holding
                and not self._prepared and not self._released
                and not idle_failed and not failed_now):
            self._playing = None
            events.append(Event(RADIO_STOPPED, station=station))
        self._suspended = bool(status.get("suspended"))
        self._was_active = state not in (None, "idle", "unknown")
        return events

    # --- примитивы ---------------------------------------------------

    def _mark_unavailable(self, station, reason):
        if not station:
            return
        try:
            mark_unavailable(self.unavailable, station, reason)
            save_unavailable(self.unavailable_path, self.unavailable)
        except Exception:
            pass
        if isinstance(station, dict):
            station["unavailable"] = True

    def _clear_unavailable(self, station):
        if not station:
            return
        try:
            if clear_unavailable(self.unavailable, station):
                save_unavailable(self.unavailable_path, self.unavailable)
        except Exception:
            pass
        if isinstance(station, dict) and "unavailable" in station:
            station.pop("unavailable")

    def _require(self):
        if not self.enabled:
            raise AgentError("радио выключено")
        if not self._opened or self.selector is None:
            raise AgentError("радио не открыто")

    def pick(self, text, limit=10):
        self._require()
        return self.selector.choose(text, limit=limit)

    def pick_next(self):
        self._require()
        return self.selector.next()

    def pick_first(self):
        self._require()
        return self.selector.first()

    def pick_last(self):
        self._require()
        if self.last_station is None:
            return None
        if (self.last_station.get("excluded")
                or match_excluded(self.excluded,
                                  self.last_station) is not None):
            return None
        return self.last_station

    def pick_random(self, seed=None):
        self._require()
        return self.selector.random(seed=seed)

    def current_station(self):
        self._require()
        return self.station

    def exclude_current(self):
        """Исключить текущую станцию и убрать её из последней/выбора."""
        self._require()
        station = self.station
        if not station or not station.get("url"):
            return None
        try:
            mark_excluded(self.excluded, station)
            save_excluded(self.excluded_path, self.excluded)
        except Exception:
            pass
        station["excluded"] = True
        for item in self.selector.stations:
            if (item.get("url") == station.get("url")
                    or match_excluded(self.excluded, item) is not None):
                item["excluded"] = True
        if self.last_station is not None:
            url = self.last_station.get("url")
            if ((url and url == station.get("url"))
                    or match_excluded(self.excluded,
                                      self.last_station) is not None):
                self.last_station = None
                clear_last(self.state_path)
        return station

    def start(self, station, mark=True):
        self._require()
        if self.client is None:
            raise AgentError("сервис плеера не открыт")
        if not station or not station.get("url"):
            raise AgentError("нет станции")
        self.client.play(station["url"])
        self.station = station
        self._lost_station = None
        self._lost_suspended = False
        self._error = None
        self._playing = None
        self._suspended = False
        self._starting = True
        self._resume_url = None
        self._holding = False
        self._prepared = False
        self._released = False
        self._prepare_started_ms = None
        if mark:
            self.selector.mark_played(station)
        return station

    def prepare(self, station, mark=True, now_ms=None):
        """Подготовить поток: открыть и наполнить буфер без звука."""
        self._require()
        if self.client is None:
            raise AgentError("сервис плеера не открыт")
        if not station or not station.get("url"):
            raise AgentError("нет станции")
        self.client.prepare(station["url"])
        self.station = station
        self._lost_station = None
        self._lost_suspended = False
        self._error = None
        self._playing = None
        self._suspended = False
        self._starting = True
        self._resume_url = None
        self._holding = True
        self._prepared = False
        self._released = False
        self._prepare_started_ms = (
            _now_ms() if now_ms is None else int(now_ms))
        if mark:
            self.selector.mark_played(station)
        return station

    def release(self):
        """Разрешить вывод подготовленного потока."""
        self._require()
        if self.client is None:
            return False
        if not self._holding or self._released:
            return False
        self.client.release()
        self._released = True
        self._prepared = False
        self._starting = False
        self._prepare_started_ms = None
        return True

    def play(self, text):
        self._require()
        choice = self.selector.choose(text)
        station = choice.get("station")
        result = {
            "station": station,
            "started": False,
            "clarify": choice.get("clarify", False),
            "score": choice.get("score", 0.0),
            "match": choice.get("match"),
            "candidates": choice.get("candidates", []),
            "error": None,
        }
        if station is None:
            return result
        self.start(station)
        result["started"] = True
        return result

    def stop(self):
        self._require()
        if self.client is not None:
            self.client.stop()
        self.station = None
        if self.selector is not None:
            self.selector.current = None
        self._lost_station = None
        self._lost_suspended = False
        self._suspended = False
        self._playing = None
        self._starting = False
        self._resume_url = None
        self._holding = False
        self._prepared = False
        self._released = False
        self._prepare_started_ms = None
        return True

    def suspend(self, duration_ms=None):
        self._require()
        if self.client is None:
            return False
        result = bool(self.client.suspend(
            duration_ms, timeout=self.player_timeout))
        if result:
            self._suspended = True
        return result

    def resume(self):
        self._require()
        if self._lost_station is not None:
            if self._service_lost:
                self._lost_suspended = False
                self._suspended = False
                return True
            lost = self._lost_station
            self._lost_station = None
            self._lost_suspended = False
            self._suspended = False
            try:
                self.start(lost, mark=False)
                return True
            except Exception:
                return False
        if self.client is None:
            return False
        result = bool(self.client.resume())
        if result:
            self._suspended = False
        return result

    def status(self):
        radio = None
        if self.client is not None:
            radio = dict(self.client.status())
            if "title" not in radio:
                radio["title"] = None
            if self._service_lost:
                radio.update({
                    "state": "error", "url": None, "station": None,
                    "title": None, "rate": 0, "channels": 0,
                    "buffered_ms": 0, "underruns": 0, "suspended": False,
                    "error": self._error, "service_lost": True,
                })
            elif self.station is None:
                radio.update({
                    "state": "idle", "url": None, "title": None,
                    "rate": 0, "channels": 0, "buffered_ms": 0,
                    "underruns": 0, "suspended": False, "error": None,
                })
            else:
                radio["station"] = self.station.get("name")
                if self._starting:
                    radio["state"] = "opening"
                    radio["url"] = self.station.get("url")
                if self._prepared:
                    radio["state"] = "ready"
                    radio["url"] = self.station.get("url")
                if self._suspended:
                    radio["state"] = "suspended"
                    radio["suspended"] = True
        stations = 0
        if self.catalog is not None:
            stations = len(self.catalog)
        last = None
        if self.last_station:
            last = {
                "name": self.last_station.get("name"),
                "url": self.last_station.get("url"),
            }
        return {
            "enabled": self.enabled,
            "opened": self._opened,
            "path": self.path,
            "state_path": self.state_path,
            "unavailable_path": self.unavailable_path,
            "unavailable": len(self.unavailable.get("stations", {})),
            "excluded_path": self.excluded_path,
            "excluded": len(self.excluded.get("stations", {})),
            "stations": stations,
            "announce": self.announce,
            "announce_auto": self.announce_auto,
            "auto_next": self.auto_next,
            "max_failures": self.max_failures,
            "player_enabled": self.player_enabled,
            "player_host": self.player_host,
            "player_port": self.player_port,
            "last": last,
            "radio": radio,
        }
