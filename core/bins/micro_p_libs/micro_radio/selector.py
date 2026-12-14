"""Выбор станции: текст, next, random и история.

Селектор не ходит в сеть и не запускает плеер. Он только принимает
решение по каталогу и возвращает кандидатов. Контроллер радио
помечает станцию проигранной через `mark_played()`.
"""

import random

from micro_radio.quality import base_name
from micro_radio.search import Search

CHOOSE_SCORE = 0.75
MAYBE_SCORE = 0.45
AMBIGUITY = 0.08
RECENT_SKIP = 3
HISTORY_MAX = 20


def _same_family(first, second):
    keys_first = first.get("keys") or []
    keys_second = second.get("keys") or []
    for key in keys_first:
        if key in keys_second:
            return True
    if keys_first and keys_second:
        return base_name(keys_first[0]) == base_name(keys_second[0])
    return False


class Selector:
    """Детерминированный выбор станции из каталога."""

    def __init__(self, stations, search=None):
        self.stations = list(stations)
        self.search = search if search is not None else Search(self.stations)
        self.current = None
        self.history = []

    # --- состояние --------------------------------------------------

    def mark_played(self, station, now=None):
        if not station:
            return None
        self.current = station
        self.history.append({
            "url": station.get("url"),
            "name": station.get("name"),
            "at": int(now or 0),
        })
        if len(self.history) > HISTORY_MAX:
            self.history = self.history[-HISTORY_MAX:]
        return station

    def recent(self, limit=RECENT_SKIP):
        result = []
        for item in reversed(self.history):
            url = item.get("url")
            if url and url not in result:
                result.append(url)
            if len(result) >= limit:
                break
        return result

    def reset(self):
        self.current = None
        self.history = []

    # --- выбор по тексту --------------------------------------------

    def choose(self, text, limit=10):
        results = self.search.search(text, limit=limit)
        if not results:
            return {
                "station": None,
                "score": 0.0,
                "match": None,
                "candidates": [],
                "clarify": True,
            }
        best = results[0]
        candidates = results[:3]
        score = best["score"]
        clarify = False
        if score < MAYBE_SCORE:
            return {
                "station": None,
                "score": score,
                "match": best["match"],
                "candidates": candidates,
                "clarify": True,
            }
        if len(results) > 1 and best["match"] != "token":
            second = results[1]
            if (score - second["score"] < AMBIGUITY
                    and not _same_family(
                        best["station"], second["station"])):
                clarify = True
        return {
            "station": best["station"],
            "score": score,
            "match": best["match"],
            "candidates": candidates,
            "clarify": clarify,
        }

    # --- последовательный выбор --------------------------------------

    def _available(self):
        base = [item for item in self.stations
                if not item.get("excluded")]
        if not base:
            return []
        available = [item for item in base
                     if not item.get("unavailable")]
        return available if available else base

    def first(self):
        if not self.stations:
            return None
        pool = self._available()
        if not pool:
            return None
        recent = set(self.recent())
        for station in pool:
            if station.get("url") not in recent:
                return station
        return pool[0]

    def next(self):
        if not self.stations:
            return None
        pool = self._available()
        if not pool:
            return None
        skip = set(self.recent())
        if self.current is not None:
            skip.add(self.current.get("url"))
        start = 0
        if self.current is not None:
            url = self.current.get("url")
            for index, station in enumerate(pool):
                if station.get("url") == url:
                    start = (index + 1) % len(pool)
                    break
        count = len(pool)
        for offset in range(count):
            station = pool[(start + offset) % count]
            if station.get("url") not in skip:
                return station
        return pool[start]

    def random(self, seed=None):
        if not self.stations:
            return None
        pool_stations = self._available()
        if not pool_stations:
            return None
        skip = set(self.recent())
        if self.current is not None:
            skip.add(self.current.get("url"))
        pool = [item for item in pool_stations
                if item.get("url") not in skip]
        if not pool:
            pool = list(pool_stations)
        if seed is not None:
            random.seed(seed)
        return pool[random.randrange(len(pool))]
