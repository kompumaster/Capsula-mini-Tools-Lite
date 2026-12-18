FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ARG PIPER_VOICE=ru_RU-irina-medium

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_NO_CACHE=1 \
    HOME=/app \
    PIPER_VOICE=${PIPER_VOICE} \
    PIPER_DATA_DIR=/data \
    PIPER_PORT=8763

WORKDIR /app
COPY entrypoint.sh /entrypoint.sh

RUN uv pip install --system --no-cache 'piper-tts[http]==1.9.2' \
    && mkdir -p /data \
    && python3 -m piper_tts.download_voices --data-dir /data "$PIPER_VOICE" \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
    && chmod 755 /entrypoint.sh \
    && chown -R app:app /data /app

USER app

EXPOSE 8763
ENTRYPOINT ["/entrypoint.sh"]
