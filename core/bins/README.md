# bins: бинарники Lite

| Файл | Что | Размер | SHA-256 |
|---|---|---:|---|
| `dropbearmulti` | SSH: `dropbear`, `dropbearkey`, `scp`, `dbclient` в одном файле | 331 264 | `c4cbdd18…` |
| `adbd` | ADB: USB (functionfs) и TCP порт 5555, glibc 2.33 + libstdc++ 10 | 1 775 400 | `36fe4681…1a16` |
| `micropython/micropython` | MicroPython, AArch64/glibc 2.33, куча GC 8 МБ | 921 072 | `d674c703…8f258` |
| `net/hostapd` | hostapd 2.9 для AP, nl80211 | 595 424 | `f32ec902…` |
| `net/dnsmasq` | dnsmasq 2.90 с DHCP | 338 176 | `4a4286a5…` |
| `S05home.sh` | подключить `/data/permanent/home` как `/home` | 979 | `aac7e2b1…` |
| `id.sh` | минимальный `/usr/bin/id` для стокового `/etc/profile` (в BusyBox нет `id`) | 258 | `898f1640…66a4` |
| `S97micro_player.sh` | запуск `micro_player` (плеер и радио) | 6 558 | `eea3d660…` |
| `S98micro_ui.sh` | запуск `micro_ui` (дисплей и кольцо) | 6 491 | `6ec70d4b…` |
| `S99micro_agent.sh` | запуск `micro_agent` | 6 535 | `9e632169…` |
| `config/example.env` | шаблон ключей для `/home/.env`: вписать ключи | 214 | см. `config/` |
| `config/system.txt` | системный промпт для `/home/system.txt` | 656 | см. `config/` |
| `config/a_settings.ini` | настройки агента для `/home/a_settings.ini` | 1 246 | см. `config/` |
| `config/radio.txt` | список m3u-источников для `/home/radio.txt` | 351 | см. `config/` |
| `micropython_env.sh` | `/etc/profile.d/10-micropython.sh`: `MICROPYPATH` с `.frozen`, `TMPDIR` | 793 | `951c6ee9…` |
| `yse/yse` | клиент пакетного менеджера Entware и .yap | 19 248 | `5ddffe9e…` |
| `yse/curl` | статический musl curl (mbedTLS) для HTTPS-загрузок `.yap` | 1 626 008 | `4f7ce832…` |
| `yse/yse_profile.sh` | профиль PATH для `/opt/bin` и `/data/opt/bin` | 276 | `2afb266d…` |
| `micro_p_libs/micro_hal/` | HAL: py + examples + `bins/` с `.so` | 555K | см. `SHA256SUMS` |
| `micro_p_libs/micro_tts/` | TTS: пакет, `bins/edge_token`, `bins/libc_*.so` | 374K | см. `SHA256SUMS` |
| `micro_p_libs/micro_asr/` | ASR: пакет и `bins/libc_mp3.so` | 156K | см. `SHA256SUMS` |
| `micro_p_libs/micro_server/` | веб-портал: страница `:8080`, `/api/status` | 41K | см. `SHA256SUMS` |
| `micro_p_libs/micro_ww/` | ключевое слово: пакет, `bins/`, `models/` (9 моделей) | 985K | см. `SHA256SUMS` |
| `micro_p_libs/micro_ui/` | дисплей и кольцо: пакет, `bins/libc_spectrum.so` | 230K | см. `SHA256SUMS` |
| `micro_p_libs/micro_agent/` | оркестратор: пакет, `modules/`, радио-клиент | 206K | см. `SHA256SUMS` |
| `micro_p_libs/micro_llm/` | LLM-клиент: движки OpenAI/DeepSeek/OpenCode/fake, `net/` | 74K | см. `SHA256SUMS` |
| `micro_p_libs/micro_radio/` | радио: каталог и выбор станций | 80K | см. `SHA256SUMS` |
| `micro_p_libs/micro_player/` | плеер: пакет, `bins/` (5 `.so`), `metadata/` | 1041K | см. `SHA256SUMS` |

Дефолтная куча GC у `micropython` - 8 МБ: в исходнике правится
`ports/unix/main.c` (`long heap_size = 8 * 1024 * 1024;`), запуск с
`-X heapsize=...` по-прежнему переопределяет. На AArch64 прежний
дефолт был 2 МБ.

## Ссылки

- Dropbear: https://github.com/mkj/dropbear
- adbd: https://android.googlesource.com/platform/packages/modules/adb/
- MicroPython: https://github.com/micropython/micropython
- UbiTar: https://github.com/kompumaster/UbiTar
- mtd-utils-tar: https://github.com/kompumaster/mtd-utils-tar
