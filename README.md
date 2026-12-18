# Capsula-mini-Tools-Lite

Лёгкая версия инструментов для VK Капсулы Мини (Amlogic A113X) на
родной прошивке. Работает на Linux и Windows 10; на Windows 11 чтение
может быть нестабильным.

<img src="img/logo.jpg" alt="Capsula-mini-Tools-Lite" width="512" height="512">

С помощью программы можно:

- снять копию прошивки колонки;
- собрать образы с патчами;
- записать готовые образы обратно на колонку;
- поставить своего голосового помощника вместо VK-ассистента;
- включить SSH, ADB по USB и сети, MicroPython, радио и плеер.

Пошаговая инструкция для обычного пользователя -
[STEPS.md](STEPS.md).

Если колонка не может подключиться к Wi-Fi или после сброса нет
сохранённых сетей - [Что если колонка не может подключиться к Wi-Fi](NOWIFI.md).

## Что можно сделать

- **Снять бэкап.** Сохранить разделы `system_a`, `system_b`, `data`,
  `boot_a`, `boot_b`, `misc`. Разделы `tpl` и `bootloader` через
  `store` недоступны.
- **Собрать патченые образы.** Включить нужные патчи в меню и получить
  готовые образы в `patched/parts`. Оригиналы в `backup/parts` не
  меняются.
- **Записать образ.** Записать на колонку патченый или исходный образ
  с обратной проверкой.
- **Посмотреть и отредактировать раздел.** Преобразовать UBI-раздел в
  tar и собрать обратно: «Сервис → Раздел → tar» и
  «Сервис → tar → раздел».
- **Перезагрузить колонку.** «Сервис → Перезагрузить колонку»: сначала
  пробует SSH, затем ADB.

## Быстрый старт

1. На Windows установите драйвер WinUSB - см. раздел «Драйвер».
2. Подключите колонку к компьютеру кабелем Type-C.
3. Запустите программу - см. раздел «Запуск».
4. Снимите бэкап, выберите патчи, соберите и запишите образы.

Подробная пошаговая инструкция - [STEPS.md](STEPS.md).

## Меню программы

- **Бэкап.** Снять копию разделов, посмотреть статус бэкапа, открыть
  папку с файлами.
- **Патчи.** Выбрать нужные изменения и собрать образы.
- **Прошивка.** Записать образы из `patched/parts` на колонку.
- **Сервис.** Найти IP колонки, перезагрузить её, преобразовать
  раздел в tar и обратно.

## Драйвер

- Windows: WinUSB для загрузчика колонки -
  [driver/Install](driver/Install/README.md). Удаление старого или
  лишнего драйвера - [driver/Remove](driver/Remove/README.md).
- Linux: драйвер не нужен; при проблемах с доступом запускайте через
  `sudo`.

## Запуск

Linux:

```sh
./Capsula-Tools-Lite.sh
```

Windows:

```bat
Capsula-Tools-Lite.bat
```

IP колонки по умолчанию ищется через `core/common/find_ip.py`. Для
перезагрузки сначала пробуется SSH (`capsula`, пароль `mini` или
`CAPSULA_SSH_PASSWORD`), затем ADB: клиент `adb` или напрямую протокол
ADB на `IP:5555`.

## Патчи

У колонки два системных раздела - `system_a` и `system_b`, загружается
только один. При бэкапе программа читает окружение загрузчика, узнаёт,
какой раздел активен, и записывает это в `status.txt` (`active_slot`).
Патчи применяются к активному системному разделу; в меню «Патчи» он
показан сверху.

| Патч | Что делает | Что меняет |
|---|---|---|
| LAPI | локальный API на `:80` | `permanent/lapi` = `on` |
| ADB | ADB по USB и сети `:5555`, без ключа | `usr/bin/adbd` |
| SSH | SSH на `:2222`, вход `capsula` / `mini` | `dropbearmulti`, `S90dropbear`, `/usr/bin/id` |
| VK-Voice (`vkvoice`) | отключает автозапуск VK-Voice, файл остаётся | `S97voice-agent.sh` → `x_S97voice-agent.sh.bak` |
| VK-Call (`vkcall`) | отключает автозапуск VK-Call, файл остаётся | `S97okcall.sh` → `x_S97okcall.sh.bak` |
| Selfcheck (`slfchk`) | отключает автозапуск Selfcheck, файл остаётся | `S98selfcheck.sh` → `x_S98selfcheck.sh.bak` |
| Подключить `/home` (`home`) | подключает `/data/permanent/home` как `/home` | `S05home.sh` |
| Micropython (`mpython`) | ставит MicroPython и профиль окружения | `usr/bin/micropython`, профиль `10-micropython.sh` |
| MP Libs (`mplibs`) | ставит 10 библиотек MicroPython для колонки | `/home/microp/` |
| Настр. MP агента (`agentcfg`) | кладёт [шаблоны настроек](core/bins/config/README.md): `.env`, `system.txt`, `a_settings.ini`, `radio.txt` | `/home/` (только если файлов нет) |
| Старт MP агента (`agentboot`) | автозапуск плеера, дисплея и агента | `S97micro_player.sh`, `S98micro_ui.sh`, `S99micro_agent.sh` |
| Hostapd (`hostapd`) | кладёт `hostapd` для точки доступа | `data/overlay/upper/usr/bin/hostapd` |
| Dnsmasq (`dnsmasq`) | кладёт `dnsmasq` с DHCP для точки доступа | `data/overlay/upper/usr/bin/dnsmasq` |
| YSE пакеты (`yse`) | ставит пакетный менеджер Entware и `.yap` | `/data/opt`, клиент `yse`, `curl`, профиль PATH |
| Телеметрияd | отключает телеметрию | `telemetryd` → `noop` |
| Обновление FW | отключает обновление прошивки | `fwupdater` → `noop1` |
| Обновление SW | отключает обновление ПО | `swupdate` → `noop` |
| Удалить VK-Voice (`vkkill`) | заменяет бинарь VK-Voice заглушкой | `voice-agent` → `noop` |

В меню «Патчи» номер или команда вводятся строкой и подтверждаются
Enter; пункт `10` доступен. В строке каждого пункта показано краткое
описание.

Патч `yse` ставит пакетный менеджер Entware и `.yap`: клиент,
статический `curl` (mbedTLS) и профиль PATH. После прошивки:
`yse bootstrap`, затем `yse install …`. Подробности -
[README](core/bins/yse/README.md).

## Свой голосовой помощник

Патчи `mplibs`, `agentcfg` и `agentboot` вместе дают готового
голосового помощника вместо VK-ассистента. Его основа - `micro_agent`:
он слушает ключевое слово, задаёт вопрос, получает ответ и озвучивает
его.

Что умеет помощник:

- **Говорить.** Фраза-активация по умолчанию - «Алиса» (локально, без
  сети; меняется в `/home/a_settings.ini`, `[ww] model`). Распознавание
  речи - `micro_asr` (локальный Whisper HTTP или Yandex SpeechKit).
  Ответ - `micro_llm`: по умолчанию движок `openai`, модель
  `perplexity/sonar` умеет искать погоду, курсы и другие актуальные
  данные. Озвучка - `micro_tts` (локальный Piper через Docker Compose,
  Edge TTS или Yandex).
- **Включать радио.** Скажите «Алиса, включи радио» (последняя
  станция), «включи любое радио» или «включи следующую» (случайная
  станция). Спросить можно «какое радио играет», «какой трек играет»;
  команда «исключи станцию» убирает текущую станцию из выбора и
  включает следующую. Список источников - `/home/radio.txt`. Файлы
  настроек и их шаблоны описаны в
  [config/README.md](core/bins/config/README.md).
- **Показывать на дисплее и кольце.** Часы, дата `ДД.ММ`, смайлы,
  громкость, спектр музыки на кольце - отдельный процесс `micro_ui`.
- **Реагировать на кнопки.** Громкость, `circle` - слушать или
  отменить запись вопроса, двойной `circle` - включить последнюю
  станцию или выключить радио, `play` - пауза TTS или радио и AVRCP,
  `mic` - глобальный mute, `circle + vol+` - следующая станция или
  следующий трек AVRCP, `circle + vol-` - предыдущий трек AVRCP.
- **Работать с Bluetooth и Wi-Fi.** A2DP-звук приостанавливается на
  время ответа и возвращается после; при потере сети есть watchdog и
  точка доступа.
- **Сообщать об ошибках.** При сбое ASR/TTS/LLM колонка показывает
  `9 9`, красное кольцо и играет двойной низкий сигнал. Движок LLM
  переключается в `[llm] engine` (`openai`, `deepseek`, `opencode`).

Пошаговая установка - [STEPS.md](STEPS.md). Устройство, команды и
настройки - [README агента](core/bins/micro_p_libs/micro_agent/README.md).

## Локальные Piper и Whisper (Docker Compose)

Чтобы не зависеть от облачных ключей, TTS и ASR можно поднять локально
на компьютере в Docker Compose. Оба образа собираются через `uv`,
работают под непривилегированным пользователем `app` (UID 10001), а
модели скачиваются внутрь образа при сборке и не попадают в git.

- **Piper TTS** (`voice_tools/piper/`): `docker compose up -d --build`,
  сервис `piper` на `10.115.0.2:8763`, `POST /synthesize`. Описание -
  [voice_tools/piper/README.md](voice_tools/piper/README.md).
- **Whisper ASR** (`voice_tools/whisper/`): `docker compose up -d --build`
  в каталоге `voice_tools/whisper`, сервис `whisper` на
  `10.115.0.2:8764`, `POST /recognize`. Описание -
  [voice_tools/whisper/README.md](voice_tools/whisper/README.md).

На колонке для них задаются `PIPER_URL` и `WHISPER_URL` в `/home/.env`,
а в `/home/a_settings.ini` — `[tts] engine=piper_http` и
`[asr] engine=whisper_http`. Движки входят в `micro_tts` и `micro_asr`
(`micro_tts` 0.4.1, `micro_asr` 0.2.3).

## Где что лежит на колонке

Основные файлы перечислены ниже; шаблоны и подробное описание -
в [core/bins/config/README.md](core/bins/config/README.md).

- `/home/.env` - ключи `YANDEX_API`, `OAI_LLM_API`, `OAI_LLM_URL`,
  `OAI_LLM_MODEL`; для локального Piper - `PIPER_URL`; для локального
  Whisper - `WHISPER_URL`; для движка `opencode` - `OPENCODE_URL`,
  `OPENCODE_PASSWORD`, `OPENCODE_MODEL`, при необходимости
  `OPENCODE_PROVIDER`, `OPENCODE_USER`, `OPENCODE_AGENT`,
  `OPENCODE_ALLOW`.
- `/home/a_settings.ini` - настройки помощника: фраза-активация, ASR,
  TTS, яркость, кнопки, радио и плеер.
- `/home/system.txt` - системный промпт для LLM.
- `/home/radio.txt` - список m3u-источников радио.
- `/home/radio_state.json` - последняя станция.
- `/home/radio_unavailable.json` - станции, которые не запустились.
- `/home/radio_excluded.json` - исключённые пользователем станции.
- `/home/microp/` - библиотеки MicroPython.
- `/home/microp/logs/` - логи агента, дисплея и плеера.

## MicroPython: библиотеки

Патч `mplibs` кладёт десять пакетов в `/home/microp`. Они разделены
по назначению:

- **Железо:** `micro_hal` - дисплей, кольцо, кнопки, датчик света,
  NTP, громкость, микрофоны, ODAS, динамик, Bluetooth, Wi-Fi.
  Описание - [README](core/bins/micro_p_libs/micro_hal/README.md).
- **Речь:**
  - `micro_ww` - локальное ключевое слово, без сети;
  - `micro_asr` - распознавание речи (локальный Whisper HTTP или
    Yandex SpeechKit), отмена записи;
  - `micro_tts` - синтез речи (локальный Piper HTTP, Edge TTS или
    Yandex);
  - `micro_llm` - ответы через DeepSeek, OpenAI-совместимый сервис,
    удалённый OpenCode или локальный `fake`.
- **Радио и музыка:**
  - `micro_radio` - каталог станций из m3u, поиск, исключение,
    последняя станция;
  - `micro_player` - отдельный процесс плеера `127.0.0.1:8767`:
    потоки по URL, MP3/AAC/OGG/Opus/FLAC/WAV, HLS, метаданные трека.
- **Экран и кольцо:** `micro_ui` - отдельный процесс дисплея и кольца
  `127.0.0.1:8766`: часы, смайлы, дата, спектр музыки.
- **Агент:** `micro_agent` - связывает всё вместе: ключевое слово,
  вопрос, ответ, радио, кнопки, настройки.
- **Портал:** `micro_server` - веб-страница состояния и JSON
  `/api/status` на `:8080`.

`micro_tts`, `micro_asr`, `micro_ww`, `micro_ui`, `micro_radio`,
`micro_player`, `micro_agent`, `micro_llm` и `micro_server` имеют
свои README в папках пакетов.

`micropython` пересобран: куча GC 8 МБ по умолчанию (было 2 МБ),
`-X heapsize=N` переопределяет.

Шаблоны настроек лежат в [core/bins/config/](core/bins/config/README.md):

- `example.env` - шаблон `/home/.env` без ключей;
- `system.txt` - шаблон `/home/system.txt`;
- `a_settings.ini` - шаблон `/home/a_settings.ini`;
- `radio.txt` - шаблон `/home/radio.txt`.

Патч `agentcfg` кладёт их в `/home` только если файлов ещё нет, поэтому
существующие ключи и настройки не перезаписываются.

## Технические подробности

- Разделы читаются и собираются через UBI-образы; сборка образов и
  tar работает на Windows - для этого используется
  [kompumaster/UbiTar](https://github.com/kompumaster/UbiTar).
- `system` и `data` пересобираются с zlib вместо стокового lzo - так
  образы меньше.
- `adbd` пересобран под AArch64 (glibc 2.33 + libstdc++ 10): слушает
  USB functionfs и TCP `:5555` одновременно, без проверки ключа.
- `dropbearmulti` содержит `dropbear`, `dropbearkey`, `scp` и
  `dbclient` в одном файле; вход `capsula` / `mini` без настройки
  учётной записи.
- `tpl` и `bootloader` через `store` не читаются и не пишутся.
- Свои патчи можно добавлять по описанию в
  [core/fwpatch/patches/README.md](core/fwpatch/patches/README.md):
  новые модули подхватываются автоматически и появляются в меню и
  статусах.

## Протестировано на

Проверка голосового помощника, OpenCode и локальных TTS/ASR выполнялась на
следующем железе.

- **Колонка VK Капсула Мини**: Amlogic A113X (4 ядра ARM Cortex-A53,
  AArch64), около 240 МБ RAM, Linux 4.9.113, MicroPython. На ней
  работают `micro_agent`, `micro_ui`, `micro_player`, а также движки
  `opencode`, `whisper_http` и `piper_http`.
- **Компьютер**: AMD Ryzen 7 3800X (8 ядер / 16 потоков), 64 ГБ RAM,
  NVIDIA GeForce RTX 3070 8 ГБ, Linux x86_64, Docker Compose.

На компьютере запускались:

- **Strata** с локальной моделью `qwen4-35b-a3b-ud-iq4_xs`
  (Qwen4-35B-A3B, UD-IQ4_XS) на `127.0.0.1:8080`; через сервер
  OpenCode (`qwen4-35b-a3b-ud-iq4_xs`) модель использовалась в
  `micro_agent`;
- **Whisper ASR** (`faster-whisper` `small`, `int8`, CPU) в
  Docker Compose — `voice_tools/whisper/`, порт `8764`; с колонки
  фразы распознаются примерно за 1–1.5 с;
- **Piper TTS** (`piper-tts` 1.9.2, голос `ru_RU-irina-medium`, CPU)
  в Docker Compose — `voice_tools/piper/`, порт `8763`; синтез
  короткой фразы занимает доли секунды.

Оба контейнера собираются через `uv`, работают под непривилегированным
пользователем `app` (UID 10001), модели скачиваются при сборке образов.

## Требования

- Python 3.9 или новее.
- Linux: `libusb-1.0`; остальное ставится из `requirements.txt`.
- Windows 10 (на Windows 11 чтение нестабильно).

## Лицензия

GPL-2.0, см. [LICENSE](LICENSE).
