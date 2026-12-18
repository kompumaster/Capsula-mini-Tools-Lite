# whisper

Локальный ASR-сервис faster-whisper в Docker Compose. Пакеты ставятся
через `uv`, контейнер работает под непривилегированным пользователем
`app` (UID 10001). Модель скачивается внутрь образа при сборке
контейнера, в git и на хост не попадает.

```sh
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8764/health
```

Модель задаётся в `.env` (`WHISPER_MODEL`, по умолчанию `small`; можно
`medium`), число потоков CPU — `WHISPER_CPU_THREADS` (8), порт —
`WHISPER_PORT` (снаружи `8764`). После смены модели нужна пересборка:
`docker compose up -d --build`.

Распознавание: тело запроса — raw PCM `s16le` моно (16 кГц) или WAV.

```sh
curl -X POST --data-binary @voice.pcm \
  'http://127.0.0.1:8764/recognize?rate=16000&language=ru-RU'
```

Ответ: `{"text": "...", "language": "ru", "duration": 2.5}`.

Подключение колонки: в `/home/.env` задать
`WHISPER_URL=http://10.115.0.2:8764`, в `/home/a_settings.ini`
указать `[asr] engine=whisper_http` и перезапустить
`/etc/init.d/S99micro_agent.sh`. Движок `whisper_http` входит в
`micro_asr`; подробности — в
[micro_asr/README.md](../../core/bins/micro_p_libs/micro_asr/README.md).

Логи и перезапуск:

```sh
docker compose logs -f whisper
docker compose restart whisper
docker compose down
```
