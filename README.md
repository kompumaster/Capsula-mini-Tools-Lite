# Capsula-mini-Tools-Lite

Лёгкая редакция инструментов для VK Капсулы Мини (Amlogic A113X,
NAND 256 МиБ) на родной прошивке: чистый Python, `fw_io` и `fwpatch`.
Работает на Linux и Windows 10; на Windows 11 чтение
нестабильно, но возможно, на свой страх и риск.

Краткая инструкция «как запустить своего помощника вместо
VK-ассистента» - [STEPS.md](STEPS.md).

## Что умеет

- Снять бэкап: `system_a`, `system_b`, `data`, `boot_a`, `boot_b`, `misc`;
  исключая `tpl` и `bootloader` - через `store` недоступны.
- Собрать образы с патчами: `/home`, LAPI, ADB, SSH, VK-Voice,
  VK-Call, Selfcheck, MicroPython, MP Libs, Hostapd, Dnsmasq,
  заглушки телеметрии и автообновлений.
- Записать образ в раздел: патченый или исходный, с обратной сверкой.
- Преобразовать UBI-раздел в tar для просмотра/правки:
  «Сервис → Раздел → tar».
- Собрать раздел из tar обратно: «Сервис → tar → раздел».
- Перезагрузить колонку: «Сервис → Перезагрузить колонку»
  (`core/common/reboot.py`) - сначала SSH, при неудаче ADB.

## Драйвер

- Windows: WinUSB для загрузчика колонки - [driver/Install](driver/Install/README.md);
  удаление старого или лишнего драйвера - [driver/Remove](driver/Remove/README.md).

## Запуск

Linux:

```sh
./Capsula-Tools-Lite.sh
```

Windows:

```bat
Capsula-Tools-Lite.bat
```

## Ограничения

`tpl` и `bootloader` через `store` не читаются и не пишутся.

## Перезагрузка колонки

```sh
_venv/bin/python core/common/reboot.py
_venv/bin/python core/common/reboot.py --ip АДРЕС
```

IP по умолчанию ищется через `core/common/find_ip.py`. Сначала
пробуется SSH (`capsula`, пароль `mini` или `CAPSULA_SSH_PASSWORD`):
`sshpass`, иначе `SSH_ASKPASS`, иначе ключ. Затем ADB: клиент `adb`
или напрямую протокол ADB на `IP:5555`.

## Патчи

У колонки два системных раздела - `system_a` и `system_b`, загружается
только один. При бэкапе утилита читает окружение загрузчика и узнаёт,
какая система активна, пишет это в `status.txt` (`active_slot`), а
патчи применяет к активному слоту. В меню «Патчи» сверху видно, к
какому разделу пойдут изменения.

| Патч | Что делает | Реализация |
|---|---|---|
| LAPI | локальный API, `:80` | `permanent/lapi` = `on` |
| ADB | ADB по USB и `:5555` | пересобранный `adbd`, без проверки ключа |
| SSH | SSH, `:2222` | `dropbearmulti` (dropbear + dropbearkey + scp + dbclient), `capsula` / `mini` |
| VK-Voice (`vkvoice`) | отключает автозапуск, файл остаётся | `S97voice-agent.sh` → `x_S97voice-agent.sh.bak` |
| VK-Call (`vkcall`) | отключает автозапуск, файл остаётся | `S97okcall.sh` → `x_S97okcall.sh.bak` |
| Selfcheck (`slfchk`) | отключает автозапуск S98, файл остаётся | `S98selfcheck.sh` → `x_S98selfcheck.sh.bak` |
| Подключить `/home` (`home`) | подключает `/data/permanent/home` как `/home` | `S05home.sh` → `/etc/init.d/S05home.sh` |
| Micropython (`mpython`) | бинарник и профиль окружения в overlay `data` | `data/overlay/upper/usr/bin/micropython`, `data/overlay/upper/etc/profile.d/10-micropython.sh` |
| MP Libs (`mplibs`) | Библиотеки Micropython для работы с колонкой | `permanent/home/microp/` (`micro_hal`, `micro_tts`, `micro_asr`, `micro_server`, `micro_ww`, `micro_ui`, `micro_agent`, `micro_llm`) |
| Настр. MP агента (`agentcfg`) | `example.env` без ключей, `system.txt` и `a_settings.ini` | `permanent/home/.env`, `permanent/home/system.txt`, `permanent/home/a_settings.ini` |
| Старт MP агента (`agentboot`) | init-скрипты агента | `etc/init.d/S98micro_ui.sh`, `S99micro_agent.sh` |
| Hostapd (`hostapd`) | кладёт `hostapd` в overlay `data` | `data/overlay/upper/usr/bin/hostapd` |
| Dnsmasq (`dnsmasq`) | кладёт `dnsmasq` с DHCP в overlay `data` | `data/overlay/upper/usr/bin/dnsmasq` |
| YSE пакеты (`yse`) | пакетный менеджер Entware и .yap | `yse` + статический `curl` в `/data/opt`, профиль, симлинк `/opt` |
| Телеметрияd | отключает телеметрию | `telemetryd` → `noop` |
| Обновление FW | отключает обновление прошивки | `fwupdater` → `noop1` |
| Обновление SW | отключает обновление ПО | `swupdate` → `noop` |
| Удалить VK-Voice (`vkkill`) | заменяет бинарь заглушкой | `voice-agent` → `noop` |

В меню «Патчи» номер или команда вводятся строкой и подтверждаются
Enter; пункт `10` доступен. В строке каждого патча выводится краткое
описание (`SUMMARY`).

Патчи применяются к образам из `backup/parts`, результат - в
`patched/parts`; оригиналы не меняются.

Патч `yse` ставит пакетный менеджер Entware и .yap: клиент, статический
curl (mbedTLS) и профиль PATH. После прошивки - `yse bootstrap`, затем
`yse install …`. Подробности - [README](core/bins/yse/README.md).

## Свой голосовой помощник (micro_agent)

Патчи `mplibs`, `agentcfg` и `agentboot` вместе дают готового
голосового помощника вместо VK-ассистента. Его ядро - `micro_agent`,
оркестратор сценария «часы → ключевая фраза → вопрос → ответ»:

- фраза-активация - `micro_ww`, локально, без сети: по умолчанию
  «Алиса», меняется в `/home/a_settings.ini` (`[ww] model`);
- распознавание вопроса - `micro_asr` (Yandex SpeechKit);
- умный ответ - `micro_llm`: движок `openai` по умолчанию, модель
  `perplexity/sonar` умеет искать погоду, курсы и т. п.;
- озвучка - `micro_tts` (голос `jane`);
- дисплей и кольцо - отдельный процесс `micro_ui`.

Пошаговая установка - [STEPS.md](STEPS.md). Устройство, команды и
настройки - [README агента](core/bins/micro_p_libs/micro_agent/README.md).

## MicroPython: библиотеки

`micro_hal` даёт доступ к оборудованию из MicroPython: `hal_*` - только
железо, `lib_*` - логика. Готовы:

- дисплей - sysfs + C-helper `libc_display.so` (анимация);
- кольцо - 15 эффектов, C-helper `libc_ring.so`;
- кнопки - клики, удержание, сочетания;
- датчик света - люксы;
- NTP - синхронизация времени;
- громкость - управление Pulse;
- микрофоны - C-helper `libc_mic.so` (захват и поток);
- позиционирование источника звука - ODAS;
- вывод звука - тон, мелодия, WAV, C-helper `libc_speaker.so`;
- Bluetooth - A2DP;
- Wi-Fi - скан и подключение с откатом.

API и примеры - в пакете [micro_hal](core/bins/micro_p_libs/micro_hal/)
(`hal_*`/`lib_*`, `examples/`), описание -
[README](core/bins/micro_p_libs/micro_hal/README.md).

`micropython` пересобран: куча GC 8 МБ по умолчанию (было 2 МБ);
`-X heapsize=N` переопределяет.

[micro_tts](core/bins/micro_p_libs/micro_tts/) - синтез речи (Edge TTS):
пакет, `bins/edge_token`, `bins/libc_edge.so` и `bins/libc_mp3.so`.
Описание - [README](core/bins/micro_p_libs/micro_tts/README.md).

[micro_asr](core/bins/micro_p_libs/micro_asr/) - распознавание речи:
Yandex SpeechKit v1, VAD (остановка по тишине), MP3-кодирование;
источники - файл, микрофон, память (PCM/WAV/MP3). Ключ Yandex - в
`/home/.env` (`YANDEX_API`). Описание -
[README](core/bins/micro_p_libs/micro_asr/README.md).

[micro_server](core/bins/micro_p_libs/micro_server/) - веб-портал:
страница состояния на `:8080`, JSON `/api/status`. Описание -
[README](core/bins/micro_p_libs/micro_server/README.md).

[micro_ww](core/bins/micro_p_libs/micro_ww/) - локальный детектор
microWakeWord (TFLite Micro, без сети): пакет, `bins/libc_ww.so`,
`models/` с девятью моделями (`hey_jarvis`, `jarvis`, `алиса`,
`домовой`, `кузя`, `окей_валера`, `стив`, `умка`, `эй_железяка`).
Смена - ключом `[ww] model`. Описание -
[README](core/bins/micro_p_libs/micro_ww/README.md).

[micro_ui](core/bins/micro_p_libs/micro_ui/) - отдельный процесс
дисплея и кольца, команды по UDP `127.0.0.1:8766`. Описание -
[README](core/bins/micro_p_libs/micro_ui/README.md).

[micro_agent](core/bins/micro_p_libs/micro_agent/) - оркестратор:
сценарий «WW → ASR → LLM → TTS», диалог, кнопки, mute, настройки в
`/home/a_settings.ini`. Описание -
[README](core/bins/micro_p_libs/micro_agent/README.md).

[micro_llm](core/bins/micro_p_libs/micro_llm/) - клиент LLM:
движки `deepseek` (REST DeepSeek), `openai` (любой
OpenAI-совместимый сервис по `OAI_LLM_URL`) и `fake`; сессия с
контекстом, SSE. Описание -
[README](core/bins/micro_p_libs/micro_llm/README.md).

Патч `mplibs` кладёт все восемь пакетов в `/home/microp`; профиль
`10-micropython.sh` (патч `mpython`) добавляет `.frozen` в
`MICROPYPATH`, без чего нет `ssl` и Edge TTS не работает.

Патч `agentcfg` кладёт в `/home` шаблон `example.env` без ключей под
именем `.env`, а также `system.txt` и `a_settings.ini`; существующие
файлы не перезаписываются. Чтобы заработали LLM и облачные TTS/ASR,
впишите ключи в `/home/.env` после установки.
Патч `agentboot` ставит `S98micro_ui.sh` и `S99micro_agent.sh` в
`/rom/etc/init.d` (`system_b`), чтобы UI и агент стартовали сами.

## Свои патчи

`core/fwpatch/patches/README.md` - структура модуля, шаблон и
регистрация. Новые модули подхватываются автоматически: появляются в
меню и статусах.

## Что сделано

- UBI разбирается в tar: сохраняются имена, права, uid/gid и симлинки,
  поэтому сборка работает и на Windows -
  [kompumaster/UbiTar](https://github.com/kompumaster/UbiTar).
- `adbd` пересобран (AArch64, glibc 2.33 + libstdc++ 10): USB
  functionfs и TCP `:5555` одновременно, без проверки ключа.
- `dropbearmulti` - `dropbear` + `dropbearkey` + `scp` + `dbclient`
  в одном файле, вход `capsula` / `mini` без настройки учётной записи.
- `system` и `data` пересобираются с zlib вместо стокового lzo -
  образы меньше.

## Требования

- Python 3.9 или новее.
- Linux: `libusb-1.0`; остальное ставится из `requirements.txt`.

## Лицензия

GPL-2.0, см. `LICENSE`.

