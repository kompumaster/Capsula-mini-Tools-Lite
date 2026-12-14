"""Поиск станции по названию.

Порядок: exact, prefix, ключевые слова, fuzzy. Ключи станций уже
лежат в кэше каталога, поэтому на лету ничего не нормализуется.
"""

from micro_radio.phonetic import key as phonetic_key
from micro_radio.phonetic import simplify as phonetic_simplify
from micro_radio.quality import base_name, is_format_suffix, score as quality_score
from micro_radio.text import match_keys, normalize, translit

FUZZY_THRESHOLD = 0.72
ALIAS_EXACT_SCORE = 0.97
ALIAS_PREFIX_SCORE = 0.87
FORMAT_SUFFIX_SCORE = ALIAS_EXACT_SCORE

_SYNONYM_PAIRS = (
    ("джаз", "jazz"),
    ("рок", "rock"),
    ("поп", "pop"),
    ("классика", "classical"),
    ("новости", "news"),
    ("электро", "electronic"),
    ("рэп", "rap"),
    ("метал", "metal"),
    ("инди", "indie"),
    ("ретро", "retro"),
    ("хип", "hip"),
    ("хоп", "hop"),
)


def _synonyms():
    result = {}
    for first, second in _SYNONYM_PAIRS:
        result.setdefault(first, []).append(second)
        result.setdefault(second, []).append(first)
    return result


SYNONYMS = _synonyms()


def _distance(first, second):
    if first == second:
        return 0
    if not first:
        return len(second)
    if not second:
        return len(first)
    previous = list(range(len(second) + 1))
    for row, left in enumerate(first, 1):
        current = [row]
        for column, right in enumerate(second, 1):
            cost = 0 if left == right else 1
            current.append(min(
                previous[column] + 1,
                current[column - 1] + 1,
                previous[column - 1] + cost))
        previous = current
    return previous[-1]


def _similarity(first, second):
    if first == second:
        return 1.0
    if not first or not second:
        return 0.0
    longest = len(first) if len(first) > len(second) else len(second)
    return 1.0 - _distance(first, second) / float(longest)


def _variants(token):
    result = [token]
    for synonym in SYNONYMS.get(token, ()):
        if synonym not in result:
            result.append(synonym)
    return result


def _token_match(query_tokens, name_tokens):
    for token in query_tokens:
        found = False
        for variant in _variants(token):
            if variant in name_tokens:
                found = True
                break
        if not found:
            return False
    return True


def _token_similarity(query_tokens, name_tokens):
    if not query_tokens or not name_tokens:
        return 0.0
    total = 0.0
    for token in query_tokens:
        best = 0.0
        for variant in _variants(token):
            for name in name_tokens:
                longest = (len(variant) if len(variant) > len(name)
                           else len(name))
                if not longest:
                    continue
                if abs(len(variant) - len(name)) * 2 > longest:
                    continue
                value = _similarity(variant, name)
                if value > best:
                    best = value
        total += best
    return total / len(query_tokens)


def _fuzzy(query, query_translit, keys, query_tokens):
    best = 0.0
    for key in keys:
        if not key:
            continue
        tokens = key.split(" ")
        longest = len(query) if len(query) > len(key) else len(key)
        value = 0.0
        if longest and abs(len(query) - len(key)) * 2 <= longest:
            value = _similarity(query, key)
            other = _similarity(query_translit, key)
            if other > value:
                value = other
        tokens_value = _token_similarity(query_tokens, tokens)
        if tokens_value > value:
            value = tokens_value
        if value > best:
            best = value
    return best


class Search:
    """Поиск по списку станций каталога."""

    def __init__(self, stations):
        self.stations = list(stations)
        self.buckets = {}
        self._phonetic_keys = None
        self._phonetic_buckets = None
        for index, station in enumerate(self.stations):
            keys = station.get("keys")
            if not keys:
                keys = match_keys(station.get("name", ""))["keys"]
            prefixes = []
            for key in keys:
                if len(key) < 2:
                    continue
                prefix = key[:2]
                if prefix in prefixes:
                    continue
                prefixes.append(prefix)
                bucket = self.buckets.get(prefix)
                if bucket is None:
                    self.buckets[prefix] = [index]
                else:
                    bucket.append(index)
        self._build_phonetic()

    def _build_phonetic(self):
        keys_list = []
        buckets = {}
        for index, station in enumerate(self.stations):
            keys = station.get("keys")
            if not keys:
                keys = match_keys(station.get("name", ""))["keys"]
            variants = []
            for value in keys[:2]:
                base = base_name(value)
                texts = (value,) if base == value else (value, base)
                for text in texts:
                    key = phonetic_key(text)
                    if key and key not in variants:
                        variants.append(key)
            keys_list.append(variants)
            prefixes = []
            for key in variants:
                if len(key) < 2:
                    continue
                prefix = key[:2]
                if prefix in prefixes:
                    continue
                prefixes.append(prefix)
                bucket = buckets.get(prefix)
                if bucket is None:
                    buckets[prefix] = [index]
                else:
                    bucket.append(index)
        self._phonetic_keys = keys_list
        self._phonetic_buckets = buckets

    def _phonetic_search(self, query):
        query_key = phonetic_simplify(query)
        if not query_key:
            return []
        if self._phonetic_keys is None:
            self._build_phonetic()
        if len(query_key) >= 2:
            indexes = self._phonetic_buckets.get(query_key[:2], ())
        else:
            indexes = range(len(self.stations))
        matches = []
        prefix = query_key + " "
        for index in indexes:
            variants = self._phonetic_keys[index]
            score = 0.0
            for key in variants:
                if key == query_key:
                    score = 0.84
                    break
                if score < 0.8 and key.startswith(prefix):
                    score = 0.8
            if score > 0.0:
                matches.append((index, score))
        return matches

    def _direct(self, station, query, query_translit, query_tokens):
        keys = station.get("keys")
        if not keys:
            keys = match_keys(station.get("name", ""))["keys"]
        full = keys[0] if keys else ""
        full_tokens = len(full.split(" ")) if full else 0
        score = 0.0
        kind = None
        for key in keys:
            if key == query or key == query_translit:
                # Полное имя (или его транслит) важнее короткого алиаса:
                # «Европа Плюс» раньше «Европа Плюс (Пермь)».
                is_full = (key == full or
                           (key == query_translit
                            and len(key.split(" ")) == full_tokens))
                return keys, 1.0 if is_full else ALIAS_EXACT_SCORE, "exact"
            if key.startswith(query) or key.startswith(query_translit):
                matched = query if key.startswith(query) else query_translit
                remainder = key[len(matched):]
                if is_format_suffix(remainder):
                    value = FORMAT_SUFFIX_SCORE
                else:
                    is_full = (key == full or
                               len(key.split(" ")) == full_tokens)
                    value = 0.9 if is_full else ALIAS_PREFIX_SCORE
                if value > score:
                    score = value
                    kind = "prefix"
        if kind is None:
            name_tokens = full.split(" ") if full else []
            if _token_match(query_tokens, name_tokens):
                score = 0.7
                kind = "token"
        return keys, score, kind

    @staticmethod
    def _order(item, query_tokens):
        station = item["station"]
        keys = station.get("keys") or []
        full = keys[0] if keys else ""
        name = station.get("name", "")
        full_tokens = len(full.split(" ")) if full else 0
        extra = full_tokens - len(query_tokens)
        if extra < 0:
            extra = 0
        brackets = 0
        for char in "([{":
            if char in name:
                brackets = 1
                break
        return (
            -item["score"],
            1 if station.get("unavailable") else 0,
            -item.get("_quality", 0),
            extra,
            brackets,
            item.get("_index", 0),
            name,
            station.get("url", ""),
        )

    def search(self, text, limit=10):
        query = normalize(text)
        if not query:
            return []
        query_translit = translit(query)
        query_tokens = query.split(" ")
        results = []
        seen = set()
        for index, station in enumerate(self.stations):
            keys, score, kind = self._direct(
                station, query, query_translit, query_tokens)
            if kind is None:
                continue
            results.append({
                "station": station,
                "score": score,
                "match": kind,
                "_index": index,
                "_quality": quality_score(station.get("name", "")),
            })
            seen.add(station.get("url"))
        if not results:
            for index, value in self._phonetic_search(query):
                station = self.stations[index]
                if station.get("url") in seen:
                    continue
                results.append({
                    "station": station,
                    "score": value,
                    "match": "phonetic",
                    "_index": index,
                    "_quality": quality_score(station.get("name", "")),
                })
                seen.add(station.get("url"))
        if len(results) < limit:
            prefixes = []
            for value in (query, query_translit):
                if len(value) >= 2 and value[:2] not in prefixes:
                    prefixes.append(value[:2])
            for token in query_tokens:
                for variant in _variants(token):
                    if len(variant) < 2:
                        continue
                    prefix = variant[:2]
                    if prefix not in prefixes:
                        prefixes.append(prefix)
            indexes = []
            picked = set()
            for prefix in prefixes:
                for index in self.buckets.get(prefix, ()):
                    if index not in picked:
                        picked.add(index)
                        indexes.append(index)
            for index in indexes:
                station = self.stations[index]
                if station.get("url") in seen:
                    continue
                keys = station.get("keys")
                if not keys:
                    keys = match_keys(station.get("name", ""))["keys"]
                value = _fuzzy(
                    query, query_translit, keys, query_tokens)
                if value >= FUZZY_THRESHOLD:
                    results.append({
                        "station": station,
                        "score": value * 0.8,
                        "match": "fuzzy",
                        "_index": index,
                        "_quality": quality_score(
                            station.get("name", "")),
                    })
        results.sort(key=lambda item: self._order(item, query_tokens))
        results = results[:limit]
        for item in results:
            item.pop("_index", None)
            item.pop("_quality", None)
        return results
