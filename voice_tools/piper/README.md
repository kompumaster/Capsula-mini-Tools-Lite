# piper

Локальный TTS-сервис Piper в Docker Compose. Пакеты ставятся через `uv`,
контейнер работает под непривилегированным пользователем `app` (UID 10001).
Голос скачивается внутрь образа при сборке контейнера, в git и на хост не попадает.

```sh
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8763/health
```

Голос задаётся в `.env` (`PIPER_VOICE`, по умолчанию `ru_RU-irina-medium`),
порт — `PIPER_PORT` (снаружи `8763`, внутри контейнера `8763`).
После смены `PIPER_VOICE` нужна пересборка: `docker compose up -d --build`.

Синтез:

```sh
curl -X POST -H 'Content-Type: application/json' \
  -d '{"text":"Привет, это проверка."}' \
  -o test.wav http://127.0.0.1:8763/synthesize
```

Подключение колонки: в `/home/.env` задать
`PIPER_URL=http://10.115.0.2:8763`, в `/home/a_settings.ini` указать
`[tts] engine=piper_http` и перезапустить
`/etc/init.d/S99micro_agent.sh`. Движок `piper_http` входит в
`micro_tts`; подробности — в
[micro_tts/README.md](../../core/bins/micro_p_libs/micro_tts/README.md).

Логи и перезапуск:

```sh
docker compose logs -f piper
docker compose restart piper
docker compose down
```
