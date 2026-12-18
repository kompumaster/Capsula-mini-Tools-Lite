# micro_asr: распознавание речи для колонки

`micro_asr` записывает звук с микрофона или берёт готовый файл или
буфер, отправляет аудио движку и возвращает текст. Когда именно
слушать, решает вызывающий код: например,
[`micro_agent`](../micro_agent/README.md).

Версия 0.2.3. Движки: `fake` (без сети), `yandexv1` (Yandex
SpeechKit, синхронный REST) и `whisper_http` (локальный сервер
faster-whisper по HTTP).

## Что умеет

- Записывать звук с микрофона через
  [`micro_hal`](../micro_hal/README.md).
- Останавливать запись по тишине (VAD) или строго по времени.
- Распознавать готовое аудио из памяти или файла: PCM, WAV, MP3.
- Распознавать речь через Yandex SpeechKit (`yandexv1`) или локальный
  Whisper через HTTP (`whisper_http`, адрес `WHISPER_URL`).
- Отменять запись по callback: например, кнопкой `circle` во время
  вопроса в [`micro_agent`](../micro_agent/README.md).
- Подключать свои движки распознавания через реестр.

## Связь с другими модулями

- [`micro_hal`](../micro_hal/README.md) даёт доступ к микрофону и
  Pulse.
- [`micro_agent`](../micro_agent/README.md) запускает запись после
  ключевой фразы, передаёт текст дальше в
  [`micro_llm`](../micro_llm/README.md) и использует `cancel` для
  отмены записи кнопкой `circle`.
- Внутренний формат - PCM `s16le`, моно, 16 кГц.

## Что нужно на колонке

- MicroPython;
- [`micro_hal`](../micro_hal/README.md) для микрофона;
- свободный микрофон: если его занимает `voice-agent`, запись не
  пойдёт;
- сеть и ключ Yandex SpeechKit в `/home/.env` (`YANDEX_API`) для
  движка `yandexv1`; для `whisper_http` - адрес
  `WHISPER_URL=http://10.115.0.2:8764` и запущенный сервис Whisper
  (`docker compose up -d --build` в каталоге `voice_tools/whisper/`);
- путь `/home/microp` и `.frozen` в `MICROPYPATH`:

  ```sh
  MICROPYPATH=/home/microp:/usr/lib/micropython:.frozen
  ```

Пакет ставится в `/home/microp/micro_asr/`, C-хелпер MP3 лежит в
`micro_asr/bins/libc_mp3.so`.

## Быстрый старт

```python
from micro_asr import ASR

asr = ASR(engine="fake", language="ru-RU")
try:
    print(asr.recognize_pcm(pcm))
finally:
    asr.close()
```

`ASR` можно использовать как контекстный менеджер:

```python
with ASR(engine="fake") as asr:
    print(asr.recognize_file("/home/microp/voice.wav"))
```

## Слушание с микрофона

```python
text = asr.listen(seconds=4.0)        # ровно 4 секунды
text = asr.listen(max_seconds=25.0)   # до тишины, но не дольше 25 с
text = asr.listen(silence=0.8,        # 0,8 с тишины - конец фразы
                  start_timeout=5.0,  # ждать речь не дольше 5 с
                  max_seconds=25.0,
                  min_speech=0.3)     # короче 0,3 с - не речь

pcm = asr.capture(until_silence=0.8, max_seconds=25.0)
```

Параметры записи:

| Параметр | Смысл |
|---|---|
| `seconds` | ровно столько секунд, VAD выключен |
| `silence` | сколько тишины считать концом фразы |
| `start_timeout` | сколько ждать начало речи |
| `max_seconds` | жёсткий предел записи |
| `min_speech` | минимальная длительность речи |
| `threshold_db` | порог речи, по умолчанию -45 dBFS |
| `cancel` | необязательная функция проверки отмены между окнами |

Если речи не было, возвращается пустая строка - это не ошибка.

### Отмена записи

Во время записи можно проверить условие отмены:

```python
text = asr.listen(max_seconds=25.0, cancel=lambda: False)
```

Функция `cancel` вызывается между окнами захвата. Если она вернула
`True`, поднимается исключение `AsrCancelled`: задача переходит в
состояние `stopped`, микрофон закрывается. Именно так
[`micro_agent`](../micro_agent/README.md) отменяет вопрос при
повторном нажатии `circle`.

```python
from micro_asr import AsrCancelled

try:
    text = asr.listen(max_seconds=25.0, cancel=should_stop)
except AsrCancelled:
    text = ""
```

## Файлы и память

```python
text = asr.recognize_pcm(pcm)                       # bytes, s16le моно
text = asr.recognize_file("/home/microp/voice.wav")
text = asr.recognize_file("/home/microp/voice.pcm")
text = asr.recognize_file("/home/microp/voice.mp3")
```

Файлы других частот приводятся к 16 кГц, стерео сводится в моно.

## Основные вызовы

| Вызов | Что делает |
|---|---|
| `recognize_pcm(pcm)` | распознать буфер |
| `recognize_file(path)` | распознать файл |
| `listen(...)` | записать с микрофона и распознать |
| `capture(...)` | только запись, без распознавания |
| `submit(source)` / `pump()` | кооперативный режим |
| `status()` | снимок состояния |
| `stop()` | отменить запись и распознавание |
| `close()` | закрыть движок и освободить ресурсы |

## Движки и настройки

| Движок | Что делает |
|---|---|
| `fake` | возвращает детерминированный текст, работает без сети |
| `yandexv1` | Yandex SpeechKit, синхронный REST; ключ `YANDEX_API`; лимиты 30 с и 1 МБ, без частичных результатов |
| `whisper_http` | локальный faster-whisper через HTTP, PCM `s16le` моно; адрес `WHISPER_URL`, лимиты 30 с и 4 МБ |

```python
asr = ASR(engine="yandexv1")
text = asr.recognize_file("/home/microp/voice.mp3")

asr = ASR(engine="whisper_http")
text = asr.recognize_file("/home/microp/voice.wav")
```

Свой движок подключается через реестр:

```python
from micro_asr import register_engine

register_engine("myservice", MyEngine)
asr = ASR(engine="myservice")
```

Настройки `ASR`:

| Параметр | Назначение |
|---|---|
| `engine` | имя движка или объект |
| `language` | язык распознавания, по умолчанию `ru-RU` |
| `sample_rate` | частота для движка, по умолчанию 16 000 |
| `engine_options` | параметры конкретного движка |

## Ограничения

- VAD работает с фиксированным порогом -45 dBFS; в шумном помещении
  или при тихом голосе подберите `threshold_db`;
- микрофон один: во время записи его не должен занимать другой процесс;
- аудио нигде не сохраняется; временные файлы удаляются в `stop()` и
  `close()`;
- по умолчанию запись ограничена 25 секундами (движок принимает до
  30 секунд и 1 МБ; 25 секунд при 16 кГц - около 800 КБ);
- звук отправляется в облако Yandex; библиотека его не хранит;
- частичных результатов (текст по мере речи) пока нет.

## Технические подробности

### Примеры запуска

В пакете `examples/`:

- `recognize_fake.py` - буфер в памяти, движок `fake`;
- `recognize_file.py FILE` - файл PCM/WAV/MP3, движок `fake`;
- `listen_fake.py` - микрофон и VAD, движок `fake`;
- `recognize_cloud.py FILE` - файл через `yandexv1`;
- `listen_cloud.py` - микрофон через `yandexv1`.

На колонке:

```sh
/usr/bin/micropython /home/microp/micro_asr/examples/recognize_fake.py
/usr/bin/micropython /home/microp/micro_asr/examples/recognize_file.py /home/microp/voice.mp3
/usr/bin/micropython /home/microp/micro_asr/examples/listen_fake.py

/usr/bin/micropython /home/microp/micro_asr/examples/recognize_cloud.py /home/microp/voice.mp3
/usr/bin/micropython /home/microp/micro_asr/examples/listen_cloud.py
```

`fake` возвращает текст `распознано`, но проходит весь путь
«аудио → движок → текст». Примеры с `cloud` обращаются к Yandex и
требуют ключ.

### Состав пакета

```text
micro_asr/
  __init__.py      публичные имена и версия
  asr.py           объект ASR и сценарии
  job.py           задача и состояния
  audio.py         PCM/WAV, проверки, ресемплинг
  vad.py           детектор речи и тишины
  config.py        настройки
  errors.py        AsrError и AsrCancelled
  mp3.py           MP3-декодер (ffi/ctypes)
  sources/         память, файл, микрофон
  engines/         интерфейс движка, реестр, fake, yandexv1
  net/             HTTP/TLS для облачного движка
  bins/            C-хелперы, включая libc_mp3.so
  examples/        примеры запуска
```
