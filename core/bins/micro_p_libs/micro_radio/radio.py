"""Контроллер радио: каталог, выбор станции и один `micro_player`.

Иерархия: агент вызывает радио, радио вызывает плеер. Плеер не знает
ни про каталог, ни про станции. Радио не создаёт потоков: агент зовёт
`pump()` в своём тике.
"""

from micro_player.player import Player
from micro_player.resolver import open_media
from micro_radio.errors import RadioError
from micro_radio.selector import Selector

REOPEN_AFTER_MS = 3000
MAX_FAILURES = 2


def _speaker_sink(config):
    from micro_player.sink.speaker import SpeakerSink
    return SpeakerSink(sink=config.sink, latency_msec=config.latency_msec)


def _player(config, sink):
    return Player(config, sink=sink)


class Radio:
    """Радио поверх micro_player."""

    def __init__(self, config, stations=None, catalog=None, selector=None,
                 opener=None, sink_factory=None, player_factory=None,
                 auto_next=True):
        self.config = config
        self.catalog = catalog
        if stations is None and catalog is not None:
            stations = getattr(catalog, "stations", [])
        self.stations = list(stations or [])
        self.selector = selector or Selector(self.stations)
        self.opener = opener or open_media
        self.sink_factory = sink_factory or _speaker_sink
        self.player_factory = player_factory or _player
        self.auto_next = bool(auto_next)
        self.player = None
        self.station = None
        self.state = "idle"
        self.error = None
        self.suspended = False
        self._resume_mode = None
        self._resume_station = None
        self._failures = 0
        self._stopped = False

    # --- выбор без запуска ------------------------------------------

    def choose(self, text, limit=10):
        return self.selector.choose(text, limit=limit)

    def pick_next(self):
        return self.selector.next()

    def pick_first(self):
        return self.selector.first()

    def pick_random(self, seed=None):
        return self.selector.random(seed=seed)

    def start(self, station, mark=True):
        return self._start(station, mark=mark)

    # --- запуск и остановка -----------------------------------------

    def _start(self, station, mark=True):
        if not station or not station.get("url"):
            raise RadioError("нет станции")
        if self.player is not None:
            try:
                self.player.stop()
            except Exception:
                pass
            self.player = None
        source = None
        try:
            source, decoder = self.opener(station["url"], self.config)
            sink = self.sink_factory(self.config)
            player = self.player_factory(self.config, sink)
            player.open(station["url"], source, decoder)
        except Exception:
            if source is not None:
                try:
                    source.close()
                except Exception:
                    pass
            raise
        self.player = player
        self.station = station
        self.state = "opening"
        self.error = None
        if mark:
            self.selector.mark_played(station)
        return station

    def _start_with_fallback(self, station):
        attempts = 0
        while station is not None and attempts < 3:
            try:
                return self._start(station)
            except Exception as exc:
                self.error = str(exc) or exc.__class__.__name__
                attempts += 1
                if not self.auto_next:
                    break
                station = self.selector.next()
        self.player = None
        self.state = "error"
        return None

    def play(self, text=None, station=None):
        self._stopped = False
        self._failures = 0
        choice = None
        if station is None:
            if not text:
                raise RadioError("не задан запрос")
            choice = self.selector.choose(text)
            station = choice["station"]
        result = {
            "station": station,
            "started": False,
            "clarify": choice["clarify"] if choice else False,
            "score": choice["score"] if choice else 1.0,
            "match": choice["match"] if choice else None,
            "candidates": choice["candidates"] if choice else [],
            "error": None,
        }
        if station is None:
            return result
        started = self._start_with_fallback(station)
        result["station"] = self.station
        result["started"] = started is not None
        result["error"] = self.error
        return result

    def play_current(self):
        if self.station is None:
            return None
        self._stopped = False
        self._failures = 0
        return self._start(self.station, mark=False)

    def next(self):
        self._stopped = False
        self._failures = 0
        station = self.selector.next()
        if station is None:
            self.state = "error"
            self.error = "нет станций"
            return {"station": None, "started": False,
                    "clarify": False, "error": self.error}
        started = self._start_with_fallback(station)
        return {
            "station": self.station,
            "started": started is not None,
            "clarify": False,
            "error": self.error,
        }

    def stop(self):
        player = self.player
        self.player = None
        self.station = None
        self.suspended = False
        self._resume_mode = None
        self._resume_station = None
        self._stopped = True
        self.state = "idle"
        if player is not None:
            try:
                return bool(player.stop())
            except Exception:
                return False
        return False

    # --- цикл и состояние -------------------------------------------

    def pump(self, now_ms=None):
        if self.player is None:
            return self.status()
        try:
            self.player.pump(now_ms)
        except Exception as exc:
            self._failure(exc)
            return self.status()
        player_status = self.player.status()
        if player_status.get("state") == "playing":
            self._failures = 0
        if player_status.get("finished") and not self._stopped:
            self._failure(RadioError("поток закончился"))
        return self.status()

    def _failure(self, exc):
        self.error = str(exc) or exc.__class__.__name__
        player = self.player
        self.player = None
        self.state = "error"
        if player is not None:
            try:
                player.stop()
            except Exception:
                pass
        if not self.auto_next or self._stopped:
            return
        if self._failures >= MAX_FAILURES:
            return
        self._failures += 1
        station = self.selector.next()
        if station is None:
            return
        try:
            self._start(station)
        except Exception as next_exc:
            self._failure(next_exc)

    def status(self):
        player_status = None
        state = self.state
        if self.player is not None:
            player_status = self.player.status()
            state = player_status.get("state", state)
        if self.suspended:
            state = "suspended"
        return {
            "state": state,
            "station": self.station.get("name") if self.station else None,
            "url": self.station.get("url") if self.station else None,
            "error": self.error,
            "suspended": self.suspended,
            "auto_next": self.auto_next,
            "failures": self._failures,
            "player": player_status,
        }

    # --- пауза для TTS и ack ----------------------------------------

    def suspend(self, duration_ms=None):
        if self.player is None or self.suspended:
            return False
        station = self.station
        self._resume_station = station
        if duration_ms is not None and duration_ms > REOPEN_AFTER_MS:
            try:
                self.player.stop()
            except Exception:
                pass
            self.player = None
            self._resume_mode = "reopen"
        else:
            try:
                self.player.suspend(close_source=False)
                self._resume_mode = "keep"
            except Exception:
                try:
                    self.player.stop()
                except Exception:
                    pass
                self.player = None
                self._resume_mode = "reopen"
        self.suspended = True
        self.state = "suspended"
        return True

    def resume(self):
        if not self.suspended:
            return False
        mode = self._resume_mode
        station = self._resume_station or self.station
        self.suspended = False
        self._resume_mode = None
        if station is None:
            self.state = "idle"
            return False
        if mode == "keep" and self.player is not None:
            try:
                self.player.resume()
                self.state = self.player.status().get("state", "buffering")
                return True
            except Exception:
                self.player = None
        try:
            self._start(station, mark=False)
            return True
        except Exception as exc:
            self.error = str(exc) or exc.__class__.__name__
            self.state = "error"
            return False
