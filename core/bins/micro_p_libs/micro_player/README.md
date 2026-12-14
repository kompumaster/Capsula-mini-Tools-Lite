# micro_player: плеер для колонки

`micro_player` - отдельный процесс воспроизведения звука на VK
Капсуле Мини. Он открывает поток по URL, декодирует его в PCM и
отдаёт в динамик. Для плеера нет разницы между радио, файлом и
плейлистом: всё это разные источники.

Версия 0.17.1.

## Что умеет

- Играет MP3, AAC/HE-AAC, OGG Vorbis, Ogg Opus, FLAC (native и Ogg),
  WAV и HLS (AAC/MP3, MPEG-TS).
- Работает с файлами, памятью, HTTP/HTTPS и списками m3u/PLS.
- Читает метаданные трека: ICY `title`/`station`/`bitrate`, ID3v2,
  Vorbis comments, FLAC, Ogg, WAV и HLS `EXT-X-DATERANGE`.
- Открывает поток неблокирующе: медленная сеть не замораживает
  помощника и дисплей.
- Умеет готовить поток заранее, ставить на паузу, освобождать
  динамик для озвучки и возвращать звук обратно.
- Переподключается к живому потоку при обрыве с постепенным
  увеличением паузы.
- Работает как библиотека и как UDP-сервис `127.0.0.1:8767`.

## Связь с другими модулями

- [`micro_radio`](../micro_radio/README.md) выбирает станцию, а
  `micro_player` воспроизводит её поток.
- [`micro_agent`](../micro_agent/README.md) управляет плеером через
  `PlayerClient`: запускает поток, ставит `prepare`/`release`,
  приостанавливает звук на время ответа и возвращает его после.
- [`micro_tts`](../micro_tts/README.md) получает динамик на время
  озвучки: перед TTS агент отправляет `suspend`, после ответа -
  `resume`.
- [`micro_ui`](../micro_ui/README.md) показывает режим музыки и спектр
  на кольце.
- [`micro_hal`](../micro_hal/README.md) даёт вывод звука через
  `lib_speaker` (`SpeakerSink`, `pacat`).

## Запуск и файлы

Автозапуск ставит патч `agentboot`:

```text
/etc/init.d/S97micro_player.sh
/rom/etc/init.d/S97micro_player.sh
```

Плеер запускается как отдельный сервис `service.py` с кучей 32 МБ.
Скрипт работает в режиме supervisor: при падении перезапускает сервис
и процесс ротации логов. PID-файл - `/tmp/micro_player.pid`, логи -
в `/home/microp/logs/`.

Проверить и перезапустить сервис можно вручную:

```sh
/etc/init.d/S97micro_player.sh status
/etc/init.d/S97micro_player.sh restart
```

## Сервис и команды

Плеер слушает UDP `127.0.0.1:8767`. Агент общается с ним простыми
текстовыми командами:

| Команда | Что делает |
|---|---|
| `play <url>` | открывает и запускает поток |
| `prepare <url>` | готовит поток и держит в состоянии `ready`, не открывая динамик |
| `release` | запускает подготовленный поток |
| `suspend [ms]` | освобождает динамик для TTS или подтверждения |
| `resume` | возвращает звук после `suspend` |
| `stop` | останавливает поток и закрывает источник |
| `status`, `ping` | возвращают состояние сервиса |

В статусе передаются состояние, громкость/формат, метаданные трека,
категория ошибки и служебные поля. Название трека передаётся как
`title` в UTF-8 с percent-encoding.

## Что пока не сделано

- нет fMP4 и AES-128 в HLS;
- реальный обрыв Wi-Fi на плате ещё не проверялся;
- нет выбора станций по вкусу (профиль или эмбеддинги).

## Настройки

`PlayerConfig` задаёт буфер, задержки, таймауты и профиль. Есть
профили:

- `auto` - выбрать профиль по типу источника;
- `file` - локальный файл: буфер 2 с, старт 0.5 с;
- `stream` - интернет-поток: буфер 4 с, старт 2.5 с;
- `hls` - HLS: буфер 4 с, старт 2.5 с, задержка 1.5 с.

Основные параметры: `buffer_ms`, `start_ms`, `resume_ms`,
`latency_msec`, `timeout_ms`, `open_timeout_ms`, `read_timeout_ms`,
`reconnect_ms`, `reconnect_max`, `sink` (`master` по умолчанию). Явно
заданные значения не перезаписываются профилем.

## Технические подробности

### Конвейер

```text
источник -> декодер -> PCM-буфер -> приёмник звука
```

`Player` управляет циклом:

```text
open() -> pump(now_ms) -> pause()/suspend() -> resume() -> stop()
```

`open(..., hold=True)` переводит поток в `ready` и не открывает
приёмник; `release()` переводит его в `playing`. `suspend()`
освобождает динамик для TTS и сигнала, `resume()` пересоздаёт
источник при необходимости. Для FLAC после `suspend` поток всегда
открывается заново; для остальных форматов короткая пауза может
остаться на старом источнике, но при фактической паузе дольше
порога `reopen` поток также переоткрывается.

Буфер хранит PCM с целевым уровнем, порогом старта и защитой от
переполнения. `pump()` подстраивается под шаг цикла агента 20-30 мс.
HTTP/HTTPS и HLS читаются без блокировки: вместо ожидания сети плеер
показывает состояние `waiting`, а накопленный PCM продолжает отдавать
в динамик.

### Форматы и декодеры

| Формат | Библиотека |
|---|---|
| MP3, моно/стерео, любая частота | `libc_player.so` (minimp3) |
| AAC-LC, HE-AAC v1/v2 | `libc_aac.so` (FAAD2, ADTS) |
| OGG Vorbis | `libc_ogg.so` (stb_vorbis, push-API) |
| Ogg Opus | `libc_opus.so` (libopus, свой Ogg-парсер) |
| FLAC native/Ogg | `libc_flac.so` (miniflac, push-API) |
| WAV PCM 16 бит | встроенный декодер |

Формат определяется по `Content-Type` и сигнатуре потока. MP3 по
URL, ICY-заголовки и `title`/`station`/`bitrate` даёт `HttpSource`.
Живой FLAC-поток `sectorradio` проверен на плате.

### Ошибки

`PlayerError.kind` различает категории: `network`, `timeout`, `http`,
`format`, `decoder`, `closed`, `player`. Сервис передаёт категорию в
статусе как `error_kind`.

### Состав пакета

```text
micro_player/
  player.py          координатор и цикл pump
  service.py         UDP-сервис PlayerService/PlayerServer
  log.py             ротация логов
  config.py          PlayerConfig и профили
  errors.py          PlayerError и категории ошибок
  url.py             разбор и склейка URL
  state.py           состояния плеера
  buffer.py          кольцевой PCM-буфер
  source/            base, memory, file, http, hls
  net/               HTTP GET, chunked, ICY
  metadata/          ID3v2, Vorbis/FLAC/Ogg/Opus, HLS timed ID3, WAV
  decode/            base, fake, wav, mp3, aac, ogg, opus, flac
  sink/              base, fake, speaker
  playlist/          m3u, master и media HLS
  resolver.py        MediaOpener: m3u, PLS, HLS; open_media
  demux/             определение формата
  bins/              libc_player.so, libc_aac.so, libc_ogg.so,
                     libc_opus.so, libc_flac.so
  examples/          play_file.py
```

`MediaOpener` открывает m3u, PLS, HLS и первый MP3/AAC/WAV
кооперативно, без блокировки цикла; общий дедлайн открытия -
`open_timeout_ms=8000`. `resolver.open_media` - синхронная обёртка для
простых сценариев.
