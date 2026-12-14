"""Координатор медиаплеера.

Плеер не создаёт потоков: вызывающий периодически зовёт `pump()`.
Один шаг читает данные из источника, кормит декодер, складывает PCM
в буфер и отдаёт порцию в приёмник.

Разделены два вида паузы:

- `pause()` - короткая пауза: приёмник остаётся открытым;
- `suspend()` - освобождение динамика: приёмник останавливается, а
  источник можно закрыть. Это нужно перед TTS и коротким сигналом.
"""

import time

from micro_player import state as states
from micro_player.buffer import PcmBuffer
from micro_player.config import PlayerConfig
from micro_player.errors import PlayerError
from micro_player.metadata import MetadataTracker, parser_for
from micro_player.url import parse as parse_url


def _now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    monotonic = getattr(time, "monotonic", None)
    if monotonic is not None:
        return int(monotonic() * 1000)
    return 0


def _non_negative_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PlayerError("{} должен быть целым неотрицательным".format(name))
    return value


def _headers(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PlayerError("headers должен быть словарём")
    result = {}
    for name, item in value.items():
        if not isinstance(name, str) or not name.strip():
            raise PlayerError("неверное имя заголовка")
        text = str(item)
        if ("\r" in text or "\n" in text
                or "\r" in name or "\n" in name):
            raise PlayerError("неверный заголовок {}".format(name))
        result[name] = text
    return result


class Player:
    """Один сеанс воспроизведения."""

    def __init__(self, config=None, source_factory=None,
                 decoder_factory=None, sink_factory=None, sink=None,
                 clock=None):
        self.config = config if config is not None else PlayerConfig()
        self._source_factory = source_factory
        self._decoder_factory = decoder_factory
        self._sink_factory = sink_factory
        self._sink = sink
        self._sink_open = False
        self._source = None
        self._decoder = None
        self._buffer = PcmBuffer(self.config.max_buffer_bytes)
        self._clock = clock if clock is not None else _now_ms
        self._state = states.IDLE
        self._url = None
        self._headers = {}
        self._format = None
        self._rate = 0
        self._channels = 0
        self._metadata = {}
        self._metadata_tracker = None
        self._played_bytes = 0
        self._underruns = 0
        self._resume_ready = False
        self._dry_since = None
        self._finished = False
        self._reconnect = False
        self._suspended = False
        self._error = None
        self._started_ms = None
        self._paused_ms = None
        self._last_pump_ms = None
        self._hold = False

    # --- открытие и закрытие ---------------------------------------

    def open(self, url, source=None, decoder=None, headers=None,
             hold=False):
        """Открыть источник и декодер; сеанс начинается в `buffering`.

        `hold=True` удерживает вывод: при готовности плеер переходит в
        `ready`, не открывая приёмник, до вызова `release()`.
        """
        if self._state not in (states.IDLE, states.ERROR):
            raise PlayerError("плеер уже открыт")
        target = parse_url(url)
        headers = _headers(headers)
        try:
            if source is None:
                if self._source_factory is None:
                    raise PlayerError("источник не задан")
                source = self._source_factory(
                    target, self.config, headers)
            if decoder is None:
                if self._decoder_factory is None:
                    raise PlayerError("декодер не задан")
                decoder = self._decoder_factory(
                    source, self.config, headers)
            decoder.open()
        except Exception as exc:
            if source is not None:
                try:
                    source.close()
                except Exception:
                    pass
            if isinstance(exc, PlayerError):
                raise
            raise PlayerError("открытие: {}".format(exc))

        profile = getattr(source, "profile", None)
        if profile and self.config.profile == "auto":
            self.config.apply_profile(profile)
        self._source = source
        self._decoder = decoder
        self._url = target
        self._headers = headers
        self._format = getattr(decoder, "format", None)
        self._rate = 0
        self._channels = 0
        self._metadata = {}
        self._metadata_tracker = self._make_metadata_tracker(self._format)
        if self._buffer.limit_bytes != self.config.max_buffer_bytes:
            self._buffer = PcmBuffer(self.config.max_buffer_bytes)
        self._buffer.clear()
        self._buffer.dropped = 0
        self._played_bytes = 0
        self._underruns = 0
        self._resume_ready = False
        self._dry_since = None
        self._finished = False
        self._reconnect = False
        self._suspended = False
        self._error = None
        self._started_ms = self._clock()
        self._paused_ms = None
        self._last_pump_ms = None
        self._hold = bool(hold)
        self._state = states.BUFFERING
        return self

    def _make_pipeline(self, target):
        """Создать источник и декодер заново после `suspend()`."""
        if (self._source_factory is None
                or self._decoder_factory is None):
            raise PlayerError("нет фабрик источника и декодера")
        source = None
        try:
            source = self._source_factory(
                target, self.config, self._headers)
            decoder = self._decoder_factory(
                source, self.config, self._headers)
            decoder.open()
            return source, decoder
        except Exception as exc:
            if source is not None:
                try:
                    source.close()
                except Exception:
                    pass
            if isinstance(exc, PlayerError):
                raise
            raise PlayerError("переподключение: {}".format(exc))

    def close(self):
        """Остановить и освободить всё; повторный вызов безопасен."""
        return self.stop()

    def stop(self):
        """Остановить сеанс сразу; `True`, если что-то было открыто."""
        if self._state == states.IDLE:
            return False
        self._state = states.STOPPING
        self._close_sink(immediate=True)
        self._close_pipeline()
        self._state = states.IDLE
        self._finished = False
        self._suspended = False
        self._reconnect = False
        self._paused_ms = None
        self._last_pump_ms = None
        self._resume_ready = False
        self._dry_since = None
        self._hold = False
        return True

    def _close_sink(self, immediate=False):
        """Закрыть приёмник: `stop` сразу или `close` с доигрыванием."""
        sink = self._sink
        self._sink_open = False
        if self._sink_factory is not None:
            # Новый приёмник создаст фабрика при следующем старте.
            self._sink = None
        if sink is None:
            return False
        try:
            if immediate:
                stop = getattr(sink, "stop", None)
                if callable(stop):
                    return bool(stop())
            return bool(sink.close())
        except Exception:
            return False

    def _close_pipeline(self):
        self._snapshot_metadata()
        self._metadata_tracker = None
        source = self._source
        decoder = self._decoder
        self._source = None
        self._decoder = None
        if decoder is not None:
            try:
                decoder.close()
            except Exception:
                pass
        if source is not None:
            try:
                source.close()
            except Exception:
                pass
        self._buffer.clear()

    # --- метаданные ------------------------------------------------

    def _make_metadata_tracker(self, fmt):
        try:
            parser = parser_for(fmt)
        except Exception:
            return None
        return MetadataTracker(parser) if parser is not None else None

    def _merge_track_metadata(self, data):
        tracker = self._metadata_tracker
        if tracker is None:
            return data
        tracked = tracker.metadata()
        for key, value in tracked.items():
            if not value:
                continue
            if key == "title":
                if not data.get("title"):
                    data["title"] = value
            elif not data.get(key):
                data[key] = value
        return data

    def _feed_metadata(self, data):
        tracker = self._metadata_tracker
        if tracker is None:
            return
        tracker.feed(data)
        if tracker.done():
            self._merge_track_metadata(self._metadata)
            self._metadata_tracker = None

    def _snapshot_metadata(self):
        source = self._source
        if source is not None:
            getter = getattr(source, "metadata", None)
            if callable(getter):
                try:
                    data = getter()
                except Exception:
                    data = None
                if isinstance(data, dict):
                    self._metadata.update(data)
        self._merge_track_metadata(self._metadata)

    def metadata(self):
        data = dict(self._metadata)
        source = self._source
        if source is not None:
            getter = getattr(source, "metadata", None)
            if callable(getter):
                try:
                    current = getter()
                except Exception:
                    current = None
                if isinstance(current, dict):
                    data.update(current)
        return self._merge_track_metadata(data)

    # --- настройки под текущий поток -------------------------------

    def _frame_bytes(self):
        return max(2, self._channels * 2)

    def _ms_bytes(self, value):
        if self._rate <= 0 or self._channels <= 0:
            return 0
        count = self._rate * self._channels * 2 * int(value) // 1000
        frame = self._frame_bytes()
        if count < frame:
            count = frame
        count -= count % frame
        return count

    def _target_bytes(self):
        return self._ms_bytes(self.config.buffer_ms)

    def _start_bytes(self):
        count = self._ms_bytes(self.config.start_ms)
        return count if count else self._frame_bytes()

    def _resume_bytes(self):
        count = self._ms_bytes(self.config.resume_ms)
        return count if count else self._frame_bytes()

    def _reserve_bytes(self):
        """Резерв, который не отдаём в приёмник до конца потока."""
        resume = self._resume_bytes()
        start = self._start_bytes()
        return resume if resume < start else start

    def _ready(self):
        if self._rate <= 0 or self._channels <= 0:
            return False
        need = self._resume_bytes() if self._resume_ready \
            else self._start_bytes()
        return self._buffer.level_bytes >= need

    def _update_format(self):
        try:
            rate = int(self._decoder.rate())
            channels = int(self._decoder.channels())
        except Exception as exc:
            raise PlayerError("декодер: {}".format(exc))
        if rate <= 0 or channels <= 0:
            return
        if self._rate and (rate != self._rate or channels != self._channels):
            # Частота или каналы сменились: старый `pacat` не подходит.
            self._close_sink(immediate=True)
            self._buffer.clear()
            self._state = states.BUFFERING
            self._resume_ready = False
            self._dry_since = None
        self._rate = rate
        self._channels = channels
        if self._format is None:
            self._format = getattr(self._decoder, "format", None)

    # --- шаг --------------------------------------------------------

    def pump(self, now_ms=None, budget_ms=None):
        """Один шаг: наполнить буфер и отдать порцию в приёмник.

        `now_ms` включает адаптивный бюджет: к `write_ms` добавляется
        время, прошедшее с прошлого шага. Иначе тик агента в 20-30 мс
        не успевал бы писать звук в реальном времени. `budget_ms`
        задаёт бюджет явно и имеет приоритет.
        """
        if self._state not in (states.BUFFERING, states.PLAYING,
                               states.READY):
            return self.status()
        if budget_ms is None:
            if now_ms is None:
                budget = self.config.write_ms
            else:
                now_ms = _non_negative_int(now_ms, "now_ms")
                last = self._last_pump_ms
                elapsed = 0 if last is None or now_ms < last \
                    else now_ms - last
                budget = self.config.write_ms + elapsed
                if budget > self.config.max_write_ms:
                    budget = self.config.max_write_ms
                self._last_pump_ms = now_ms
        else:
            budget = _non_negative_int(budget_ms, "budget_ms")
            if now_ms is not None:
                self._last_pump_ms = _non_negative_int(now_ms, "now_ms")
        try:
            drained = False
            if self._state == states.PLAYING:
                self._drain(budget)
                drained = True
            elif self._state == states.READY and not self._hold:
                self._ensure_sink()
                self._state = states.PLAYING
                self._drain(budget)
                drained = True
            self._fill()
            if self._max_seconds_reached():
                return self.status()
            if self._state == states.BUFFERING and self._ready():
                if self._hold:
                    self._state = states.READY
                else:
                    self._ensure_sink()
                    self._state = states.PLAYING
            if (self._hold and self._finished
                    and self._state in (states.BUFFERING, states.READY)):
                self._finish()
                return self.status()
            if self._state == states.PLAYING and not drained:
                self._drain(budget)
        except Exception as exc:
            self._error = str(exc) or exc.__class__.__name__
            self._state = states.ERROR
            self._last_pump_ms = None
            self._hold = False
            self._close_sink(immediate=True)
            self._close_pipeline()
            if isinstance(exc, PlayerError):
                raise
            raise PlayerError(self._error)
        return self.status()

    def _fill(self):
        if self._finished or self._source is None:
            return
        target = self._target_bytes()
        for _ in range(self.config.fill_steps):
            if target and self._buffer.level_bytes >= target:
                break
            data = self._source.read(self.config.read_chunk)
            if not data:
                if getattr(self._source, "reconnecting", False):
                    # Источник восстанавливает соединение: это не конец.
                    self._reconnect = True
                    return
                if getattr(self._source, "waiting", False):
                    # HLS ждёт следующий сегмент: это тоже не конец.
                    return
                self._reconnect = False
                self._finished = True
                self._flush_decoder()
                break
            self._reconnect = False
            self._feed_metadata(data)
            self._decoder.feed(data)
            # Один кусок MP3 может дать много PCM: осушаем декодер
            # целиком, иначе его очередь растёт, а на конце потока
            # `_flush_decoder` не успевает её отдать.
            while True:
                pcm = self._decoder.read(self.config.decode_bytes)
                if not pcm:
                    break
                self._buffer.write(pcm)
                self._update_format()

    def _flush_decoder(self):
        flush = getattr(self._decoder, "flush", None)
        if callable(flush):
            try:
                flush()
            except TypeError:
                pass
        while True:
            pcm = self._decoder.read(self.config.decode_bytes)
            if not pcm:
                break
            self._buffer.write(pcm)
            self._update_format()

    def _ensure_sink(self):
        if self._sink is None:
            if self._sink_factory is None:
                raise PlayerError("приёмник не задан")
            self._sink = self._sink_factory(self.config)
        if not self._sink_open:
            self._sink.open(self._rate, self._channels)
            self._sink_open = True

    def _drain(self, budget_ms):
        frame = self._frame_bytes()
        level = self._buffer.level_bytes
        reserve = 0 if self._finished else self._reserve_bytes()
        available = level - reserve
        if available < 0:
            available = 0
        count = self._ms_bytes(budget_ms)
        if count < frame:
            count = frame
        if count > available:
            count = available
        count -= count % frame
        if count <= 0:
            self._dry()
            return
        self._dry_since = None
        pcm = self._buffer.read(count)
        if not pcm:
            self._dry()
            return
        self._sink.write(pcm)
        self._played_bytes += len(pcm)
        if self._finished and self._buffer.level_bytes == 0:
            self._finish()

    def _dry(self):
        """Буфер на резерве: не считаем underrun каждый шаг.

        Пока `pacat` доигрывает свой буфер, ждём данные. Underrun
        объявляем, только если пауза длиннее `latency_msec`.
        """
        if self._finished:
            self._finish()
            return
        now = self._clock()
        if self._dry_since is None:
            self._dry_since = now
            return
        limit = self.config.latency_msec
        if limit <= 0:
            limit = 100
        if now - self._dry_since >= limit:
            self._dry_since = None
            self._underrun()

    def _underrun(self):
        self._underruns += 1
        self._state = states.BUFFERING
        self._resume_ready = True
        self._dry_since = None

    def _finish(self):
        self._close_sink(immediate=False)
        self._close_pipeline()
        self._state = states.IDLE
        self._finished = True
        self._suspended = False
        self._last_pump_ms = None
        self._resume_ready = False
        self._dry_since = None
        self._hold = False

    def release(self):
        """Снять удержание вывода после `open(..., hold=True)`.

        Приёмник откроется на следующем `pump()`. Возвращает `True`,
        если поток действительно ждал `release()`.
        """
        if not self._hold:
            return False
        self._hold = False
        return True

    def _max_seconds_reached(self):
        limit = self.config.max_seconds
        if not limit or self._started_ms is None:
            return False
        if self._clock() - self._started_ms < limit * 1000:
            return False
        self.stop()
        self._finished = True
        return True

    # --- пауза, освобождение динамика и продолжение ----------------

    def pause(self):
        """Короткая пауза: приёмник остаётся открытым.

        Если приёмник не умеет локальную паузу (например, `pacat`),
        возвращается `False`: вызывающий должен использовать
        `suspend()`, иначе поток останется открытым и заблокирует TTS.
        """
        if self._state not in (states.PLAYING, states.BUFFERING):
            return False
        if self._sink is not None:
            pause = getattr(self._sink, "pause", None)
            if not callable(pause):
                return False
            try:
                if not pause():
                    return False
            except Exception:
                return False
        self._state = states.PAUSED
        self._paused_ms = self._clock()
        self._last_pump_ms = None
        return True

    def suspend(self, close_source=True):
        """Освободить динамик для TTS, сигнала или ASR.

        Приёмник останавливается сразу, без ожидания слива FIFO.
        Если `close_source=True`, источник и декодер закрываются; для
        продолжения нужны фабрики, которые создадут их заново.
        """
        if self._state not in (states.BUFFERING, states.PLAYING,
                               states.PAUSED):
            return False
        if (close_source
                and (self._source_factory is None
                     or self._decoder_factory is None)):
            raise PlayerError(
                "для suspend нужны фабрики источника и декодера")
        self._state = states.PAUSED
        self._suspended = True
        self._paused_ms = self._clock()
        self._close_sink(immediate=True)
        if close_source:
            self._close_pipeline()
            self._reconnect = True
        else:
            self._buffer.clear()
        self._last_pump_ms = None
        self._resume_ready = False
        self._dry_since = None
        return True

    def resume(self):
        """Продолжить после `pause()` или `suspend()`."""
        if self._state != states.PAUSED:
            return False
        if self._suspended:
            try:
                if self._source is None or self._decoder is None:
                    source, decoder = self._make_pipeline(self._url)
                    self._source = source
                    self._decoder = decoder
                    self._format = getattr(decoder, "format", None)
                    self._metadata_tracker = self._make_metadata_tracker(
                        self._format)
                    self._rate = 0
                    self._channels = 0
                    self._buffer.clear()
                    self._finished = False
                    self._error = None
                    self._resume_ready = False
                    self._dry_since = None
                self._state = states.BUFFERING
            except Exception as exc:
                self._error = str(exc) or exc.__class__.__name__
                self._state = states.ERROR
                self._close_sink(immediate=True)
                self._close_pipeline()
                if isinstance(exc, PlayerError):
                    raise
                raise PlayerError(self._error)
        else:
            paused = self._clock() - (self._paused_ms or self._clock())
            if paused > self.config.pause_limit_ms:
                # Долгая пауза: поток мог отвалиться, нужен новый сеанс.
                self._reconnect = True
                self._buffer.clear()
            else:
                resume = getattr(self._sink, "resume", None)
                if callable(resume):
                    try:
                        resume()
                    except Exception:
                        pass
            self._state = (states.PLAYING if self._ready()
                           else states.BUFFERING)
        self._suspended = False
        self._reconnect = False
        self._paused_ms = None
        self._last_pump_ms = None
        return True

    def paused(self):
        return self._state == states.PAUSED

    def suspended(self):
        return self._suspended

    def active(self):
        return states.active(self._state)

    # --- состояние --------------------------------------------------

    def status(self):
        metadata = self.metadata()
        return {
            "state": self._state,
            "url": self._url.text() if self._url is not None else None,
            "format": self._format,
            "rate": self._rate,
            "channels": self._channels,
            "buffered_bytes": self._buffer.level_bytes,
            "buffered_ms": self._buffer.level_ms(self._rate, self._channels),
            "played_bytes": self._played_bytes,
            "underruns": self._underruns,
            "finished": self._finished,
            "reconnect": self._reconnect,
            "suspended": self._suspended,
            "metadata": metadata,
            "title": metadata.get("title"),
            "station": metadata.get("station"),
            "bitrate": metadata.get("bitrate"),
            "error": self._error,
        }

    def __repr__(self):
        return "Player(state={!r}, url={!r})".format(
            self._state, self._url.text() if self._url else None)
