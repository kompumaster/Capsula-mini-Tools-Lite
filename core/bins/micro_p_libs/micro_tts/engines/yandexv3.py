"""Синтез речи через Yandex SpeechKit REST v3, PCM s16le моно."""
import binascii
import gc
import json

from micro_tts.engines.yandexv1 import HOST, YandexV1Engine, _integer, _text
from micro_tts.errors import TtsError

PATH = "/tts/v3/utteranceSynthesis"


def decode_pcm(payload):
    """Собрать все фрагменты PCM. При ошибке не возвращать часть ответа."""
    pcm = bytearray()
    start = 0
    while start < len(payload):
        end = payload.find(b"\n", start)
        if end < 0:
            end = len(payload)
        line = payload[start:end].strip()
        start = end + 1
        if not line:
            continue
        try:
            record = json.loads(line.decode("utf-8"))
            if "error" in record:
                raise TtsError("SpeechKit v3: ошибка {}".format(
                    record["error"].get("code", "?")))
            chunk = record["result"].get("audioChunk", {}).get("data")
            if chunk:
                if not isinstance(chunk, str) or len(chunk) % 4:
                    raise TtsError("SpeechKit v3: неверный base64")
                audio = binascii.a2b_base64(chunk)
                if not audio:
                    raise TtsError("SpeechKit v3: пустой фрагмент")
                pcm.extend(audio)
                del audio
            del record, line, chunk
        except (ValueError, KeyError, TypeError, AttributeError):
            raise TtsError("SpeechKit v3: неверный ответ")
    if not pcm or len(pcm) % 2:
        raise TtsError("SpeechKit v3: неполный PCM")
    return bytes(pcm)


class YandexV3Engine(YandexV1Engine):
    name = "yandexv3"
    version = "3"

    def open(self, voice=None, rate=1.0, pitch=1.0, **options):
        self.pitch_shift = _integer(options.get("pitch_shift", 0),
                                    "pitch_shift", -1000, 1000)
        return super().open(voice, rate, pitch, **options)

    def cache_tag(self):
        return super().cache_tag() + ":hz:" + str(self.pitch_shift)

    def _request(self, text):
        return {
            "text": text,
            "hints": [{"voice": self.voice}, {"role": self.emotion or "neutral"},
                      {"speed": self.speed}, {"pitchShift": str(self.pitch_shift)}],
            "outputAudioSpec": {"rawAudio": {
                "audioEncoding": "LINEAR16_PCM",
                "sampleRateHertz": str(self.sample_rate)}}
        }

    def synthesize(self, text):
        self._require_opened()
        text = _text(text, "text")
        body = json.dumps(self._request(text)).encode("utf-8")
        headers = {"Authorization": "Api-Key " + self._api_key,
                   "Content-Type": "application/json"}
        if self.folder_id:
            headers["x-folder-id"] = self.folder_id
        # Повторы и разбиение длинных ответов выполняет агент.
        gc.collect()
        status, _, payload = self._transport.post(
            HOST, PATH, body, headers=headers, timeout=self.timeout, secure=True)
        self.calls += 1
        if status != 200:
            raise TtsError("SpeechKit v3: HTTP {}".format(status))
        gc.collect()
        return decode_pcm(payload)
