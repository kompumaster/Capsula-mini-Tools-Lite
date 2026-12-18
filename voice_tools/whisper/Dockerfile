FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ARG WHISPER_MODEL=small

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_NO_CACHE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    HOME=/app \
    WHISPER_MODEL=${WHISPER_MODEL} \
    WHISPER_DEVICE=cpu \
    WHISPER_COMPUTE_TYPE=int8 \
    WHISPER_CPU_THREADS=8 \
    WHISPER_PORT=8764

WORKDIR /app
COPY server.py /app/server.py
COPY entrypoint.sh /entrypoint.sh

RUN uv pip install --system --no-cache \
        faster-whisper==1.2.1 \
        flask==3.1.3 \
        waitress==3.0.2 \
    && mkdir -p /models \
    && python3 -c "from faster_whisper import WhisperModel; WhisperModel('${WHISPER_MODEL}', device='cpu', compute_type='int8', download_root='/models')" \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
    && chmod 755 /entrypoint.sh \
    && chown -R app:app /models /app

USER app

EXPOSE 8764
ENTRYPOINT ["/entrypoint.sh"]
