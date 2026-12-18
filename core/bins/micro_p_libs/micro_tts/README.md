# micro_tts: синтез речи для колонки

`micro_tts` принимает текст, синтезирует речь и отдаёт звук на
динамик. Что и когда говорить, решает вызывающий код, например
[`micro_agent`](../micro_agent/README.md).

Версия 0.4.1.

## Что умеет

- Синтезировать короткие фразы и длинный текст.
- Локальный Piper TTS через HTTP: `POST /synthesize` возвращает WAV,
  голос задаётся на сервере; адрес `PIPER_URL` в `/home/.env`.
- Edge TTS: русские голоса `ru-RU-DmitryNeural` и
  `ru-RU-SvetlanaNeural`.
- Yandex SpeechKit v1: голос `filipp` и другие, PCM 16 кГц без
  декодера, ключ `YANDEX_API` в `/home/.env`.
- Кэшировать MP3: повторные фразы звучат без сети.
- Играть звук по мере синтеза (потоковый вывод).
- Ставить паузу, продолжать и останавливать озвучку.
- Готовить фразу заранее и играть её позже.
- Менять движок, плеер и нормализатор без правки вызывающего кода.

## Связь с другими модулями

- [`micro_agent`](../micro_agent/README.md) вызывает `TTS` для
  ответов, подтверждений команд и названий радиостанций и треков.
  Перед озвучкой агент приостанавливает
  [`micro_player`](../micro_player/README.md) через `suspend`, а после
  ответа возвращает звук через `resume`.
- [`micro_hal`](../micro_hal/README.md) даёт вывод звука через
  `lib_speaker`, громкость и Pulse.
- [`micro_radio`](../micro_radio/README.md) готовит названия станций
  и треков, а `micro_tts` их озвучивает.
- [`micro_asr`](../micro_asr/README.md) использует тот же ключ
  `YANDEX_API` для распознавания речи.

## Что нужно на колонке

- MicroPython со `ssl`, `ffi` и `.frozen` в `MICROPYPATH`:

  ```sh
  MICROPYPATH=/home/microp:/usr/lib/micropython:.frozen
  ```

- [`micro_hal`](../micro_hal/README.md) для вывода звука;
- сеть и верное время (NTP) для новых фраз;
- каталог кеша `/home/microp/tts_cache` создаётся сам;
- для `yandexv1` нужен ключ `YANDEX_API=...` в `/home/.env`
  (права `600`, один ключ на распознавание и синтез);
- для `piper_http` нужен адрес `PIPER_URL=http://10.115.0.2:8763` в
  `/home/.env` и запущенный сервис Piper (`docker compose up -d --build`
  в каталоге `voice_tools/piper/`). Частота по умолчанию 22050 Гц, при
  другом голосе её можно задать через `PIPER_RATE`.

Пакет ставится в `/home/microp/micro_tts/`:

```text
/home/microp/micro_tts/          пакет
/home/microp/micro_tts/bins/     libc_mp3.so, libc_edge.so, edge_token
/home/microp/tts_cache/          кеш MP3
```

## Быстрый старт

```python
from micro_tts import TTS

tts = TTS(engine="edge", voice="ru-RU-DmitryNeural")
try:
    tts.say("Привет! Сейчас двенадцать часов тридцать четыре минуты.")
finally:
    tts.close()
```

`TTS` можно использовать как контекстный менеджер:

```python
with TTS(engine="edge") as tts:
    tts.say("Колонка готова")
```

## Основные вызовы

| Вызов | Что делает |
|---|---|
| `say(text, cache=False, wait=True)` | синтез и воспроизведение |
| `prepare(text, cache=False)` | только синтез, без звука |
| `play(job)` | сыграть подготовленное |
| `pause()` / `resume()` | пауза и продолжение |
| `stop()` | остановить звук и синтез |
| `status()` | снимок состояния |
| `playing()` | идёт ли воспроизведение |
| `take_error()` | забрать ошибку воспроизведения один раз |
| `cache_info()` / `clear_cache()` | кеш |

Кеш и поток:

```python
tts.say("Bluetooth включён", cache=True)   # записать и сыграть
tts.prepare("Нет сети", cache=True)        # только записать в кеш
tts.say(long_text, stream=True)            # играть по мере синтеза

tts.pause()
tts.resume()
tts.stop()
```

Отложенный вывод:

```python
job = tts.prepare("Батарея заряжена")
# ... позже
tts.play(job)
```

## Кеш

- Включается запросом: `cache=True`, по умолчанию выключен.
- Хранит MP3 от Edge без перекодирования.
- Лимиты: 16 МБ, 256 записей, текст до 300 символов.
- Старые записи вытесняются по LRU.
- `prepare(..., cache=True)` записывает фразу без звука; потом она
  звучит офлайн.
- Ошибка кеша не мешает синтезу.

## Движки

- `piper_http` - локальный Piper через HTTP, WAV → PCM `s16le` моно,
  адрес `PIPER_URL`, скорость через `length_scale`;
- `edge` - сетевой Edge TTS, MP3 24 кГц, русские голоса;
- `yandexv1` - Yandex SpeechKit v1, REST, PCM 16 кГц, голос `filipp`
  и другие; в [`micro_agent`](../micro_agent/README.md) используется
  по умолчанию с голосом `jane`;
- `fake` - тишина для проверок, работает без сети и по умолчанию.

Пример Piper HTTP:

```python
tts = TTS(engine="piper_http",
          options={"url": "http://10.115.0.2:8763"})
tts.say("Привет!")
```

```python
from micro_tts import register_engine

register_engine("mytts", MyEngine)
tts = TTS(engine="mytts")
```

## Настройки `TTS`

| Параметр | Назначение |
|---|---|
| `engine` | имя движка или объект |
| `voice` | голос движка |
| `rate`, `pitch` | темп и высота, 0,5…2,0 |
| `volume` | 0…100; сохраняется, применяет вызывающий код |
| `sink` | sink Pulse, по умолчанию `master` |
| `chunk_chars` | предел символов в чанке при `split=True`, по умолчанию 200 |
| `split` | `False` - один запрос (по умолчанию); `True` - деление по предложениям |
| `player` | свой плеер или `None` (через `micro_hal`) |
| `normalizer` | своя подготовка текста или `None` |
| `cache`, `cache_dir` | кеш по умолчанию и его каталог |
| `options` | параметры конкретного движка |

## Ограничения

- новые фразы требуют сети и верного времени; при ошибке 403
  проверьте NTP;
- Edge иногда закрывает соединение: библиотека делает 2 повтора по
  0,5 с;
- по умолчанию текст уходит одним запросом; если он длиннее лимита
  движка - аварийное деление по байтам;
- если `paplay`/`pacat` упал после старта, задача переходит в
  `playback error`, а `take_error()` отдаёт причину; `stop()` ошибкой
  не считается;
- пауза действует на весь sink, а не на одну фразу;
- громкость библиотека не меняет и `voice-agent` не останавливает -
  это делает вызывающий код;
- позиция внутри фразы недоступна: статус показывает состояние, а не
  время.

## Технические подробности

Пакет состоит из модулей:

```text
micro_tts/
  __init__.py      публичные имена и версия
  tts.py           объект TTS и сценарии
  job.py           задача и состояния
  audio.py         PCM и WAV
  config.py        проверка настроек
  errors.py        TtsError
  text/            нормализация и разбиение текста
  engine/          интерфейс движка и реестр
  engines/         edge, fake, MP3, Yandex
  net/             WebSocket/TLS
  player/          интерфейс плеера и адаптер micro_hal
  cache/           MP3/WAV-кеш, LRU
  bins/            C-библиотеки и edge_token
  examples/        примеры запуска
```

`examples/say_fake.py` запускается без сети и платы.
