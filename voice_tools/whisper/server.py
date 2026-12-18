"""Локальный HTTP-сервер faster-whisper для колонки.

POST /recognize: тело - raw PCM s16le моно или WAV; query rate, language.
Ответ: {"text": "..."}.
"""

import io
import os
import wave

import numpy as np
from flask import Flask, jsonify, request
from waitress import serve

from faster_whisper import WhisperModel

MODEL_NAME = os.getenv("WHISPER_MODEL", "small")
DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
THREADS = int(os.getenv("WHISPER_CPU_THREADS", "8"))
PORT = int(os.getenv("WHISPER_PORT", "8764"))
DEFAULT_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "ru")

MODEL = WhisperModel(
    MODEL_NAME,
    device=DEVICE,
    compute_type=COMPUTE_TYPE,
    cpu_threads=THREADS,
    download_root="/models",
    local_files_only=True,
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024


def _lang(value):
    value = (value or DEFAULT_LANGUAGE).strip()
    if not value:
        return None
    lower = value.lower()
    if lower in ("auto", "detect"):
        return None
    if lower.startswith("ru"):
        return "ru"
    return lower.split("-", 1)[0]


def _resample(samples, rate):
    if rate == 16000:
        return samples
    if rate <= 0:
        raise ValueError("rate must be positive")
    count = int(round(len(samples) * 16000.0 / rate))
    if count <= 0:
        return samples[:0]
    old = np.arange(len(samples), dtype=np.float32)
    new = np.linspace(0, len(samples) - 1, count, dtype=np.float32)
    return np.interp(new, old, samples).astype(np.float32)


def _decode(raw, rate):
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        with wave.open(io.BytesIO(raw), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            pcm = wav.readframes(wav.getnframes())
        if width != 2:
            raise ValueError("only 16-bit WAV supported")
    else:
        channels = 1
        pcm = raw
    if len(pcm) < 2:
        raise ValueError("empty audio")
    if len(pcm) % 2:
        pcm = pcm[:-1]
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples[:len(samples) - len(samples) % channels]
        samples = samples.reshape(-1, channels).mean(axis=1)
    return _resample(samples.astype(np.float32), int(rate))


@app.get("/health")
def health():
    return jsonify({
        "status": "healthy",
        "model": MODEL_NAME,
        "device": DEVICE,
        "compute_type": COMPUTE_TYPE,
    })


@app.post("/recognize")
def recognize():
    raw = request.get_data(cache=False)
    if not raw:
        return jsonify({"error": "empty audio"}), 400
    try:
        rate = int(request.args.get("rate", "16000"))
        language = _lang(request.args.get("language")
                         or request.args.get("lang"))
        audio = _decode(raw, rate)
        if len(audio) < 1600:
            return jsonify({"text": ""})
        segments, info = MODEL.transcribe(
            audio,
            language=language,
            beam_size=1,
            best_of=1,
            temperature=0.0,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        text = " ".join(
            segment.text.strip()
            for segment in segments
            if segment.text and segment.text.strip()
        ).strip()
        return jsonify({
            "text": text,
            "language": info.language,
            "duration": round(float(info.duration), 3),
        })
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


if __name__ == "__main__":
    print("WHISPER READY", MODEL_NAME, DEVICE, COMPUTE_TYPE,
          "port", PORT, flush=True)
    serve(app, host="0.0.0.0", port=PORT, threads=1)
