"""Синтетический звук. Никаких устройств, ключей и обращений к сети."""

import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))

from micro_agent.agent import build_speech
from micro_agent.modules.speech import Speech
from micro_agent.settings import Settings
from micro_asr import ASR
from micro_asr.athena import AthenaMic, Endpoint
from micro_asr.errors import AsrCancelled, AsrError


def packet(seq, bit, sample=1):
    return struct.pack("<I", (seq << 1) | bit) + struct.pack("<h", sample) * 256


class Pipe(AthenaMic):
    def __init__(self, packets, stale=()):
        super().__init__()
        self.stale = list(stale)
        self.packets = iter(packets)
        self.starts = 0
        self.pclose = Mock()
        self.wait = Mock()
        self.wait.poll = self.poll

    def _start(self):
        self.starts += 1
        self.pipe = self.fd = 3
        self.clock = lambda: 0
        self.diff = lambda a, b: a - b

    def poll(self, timeout):
        return [(3, 1)] if timeout or self.stale else []

    def recv(self, fd, buf, size):
        data = self.stale.pop(0) if self.stale else next(self.packets)
        buf[:len(data)] = data
        return len(data)


class TimingTests(unittest.TestCase):
    def test_sliding_window_and_pause_restart(self):
        ep = Endpoint(1.5, 5, 25, 0.13)
        for flag in [1] * 16 + [0] * 25 + [1] * 8 + [0] * 8 + [1] * 8:
            ep.update(flag)
        self.assertFalse(ep.speech)
        ep.update(1)
        self.assertTrue(ep.speech)
        for flag in [0] * 93 + [1] + [0] * 93:
            ep.update(flag)
            self.assertFalse(ep.finished)
        ep.update(0)
        self.assertTrue(ep.finished)
        self.assertEqual(ep.ms - ep.last, 1504)

    def test_timeout_and_limit(self):
        for bit, expected in ((0, 5008), (1, 25008)):
            ep = Endpoint(1.5, 5, 25, 0.13)
            for _ in range(expected // 16):
                self.assertFalse(ep.finished)
                ep.update(bit)
            self.assertTrue(ep.finished)
            self.assertEqual(ep.speech, bool(bit))

    def test_longer_min_speech(self):
        ep = Endpoint(1, 5, 25, 0.48)
        for _ in range(29):
            ep.update(1)
        self.assertFalse(ep.speech)
        ep.update(1)
        self.assertTrue(ep.speech)


class SourceTests(unittest.TestCase):
    def test_switch_and_flush(self):
        mic = Pipe([packet(2, 0), packet(3, 1), packet(6, 1, 5)])
        self.assertEqual(mic.open().read(), b"\x01\x00" * 512)
        mic.close()
        mic.stale = [packet(4, 1, 42), packet(5, 1, 42)]
        mic.open()
        self.assertEqual(mic._packet(True), (b"\x05\x00" * 256, 1))
        self.assertEqual(mic.starts, 1)
        mic.shutdown()
        mic.shutdown()
        mic.pclose.assert_called_once_with(3)

    def test_wrap(self):
        mic = Pipe([packet(2**31 - 1, 1), packet(0, 0)]).open()
        mic._packet(True)
        self.assertEqual(mic._packet(True)[1], 0)

    def test_timeout_and_hangup_even_with_queued_audio(self):
        for events in ([], [(3, 1 | 16)]):
            mic = Pipe([]).open()
            mic.wait.poll = Mock(return_value=events)
            with self.assertRaises(AsrError):
                mic._packet(True)
            mic.pclose.assert_called_once()

    def test_invalid_format(self):
        for rate, channels in [(48000, 1), (16000, 2)]:
            with self.assertRaises(AsrError):
                Pipe([]).open(rate, channels)

    def test_mute_and_resume(self):
        speech = Speech(mic_source="athena", ww=Mock(), asr=Mock()).open()
        mic = speech._athena = Pipe([]).open()
        speech.pause()
        mic.pclose.assert_called_once()
        self.assertIsNone(speech.wait_keyword())
        with self.assertRaises(AsrCancelled):
            speech.capture()
        speech._asr.listen.assert_not_called()
        speech.resume()
        speech._ww.start.assert_called_once()
        mic.open()
        speech.close()
        self.assertEqual(mic.pclose.call_count, 2)


class SpeechKitTests(unittest.TestCase):
    def setUp(self):
        self.transport = Mock()
        self.transport.post.return_value = (200, {}, b'{"result":"ok"}')
        self.options = dict(transport=self.transport, api_key="unit-test")

    def test_ini_preserves_sources(self):
        ini = (LIBS.parent / "config/a_settings.ini").read_text(encoding="utf-8")
        for source in ("mics", "speex", "athena"):
            settings = Settings.from_text(ini.replace(
                "mic_source=mics", "mic_source=" + source))
            speech = build_speech(settings).open()
            self.assertEqual(speech.asr_engine, "yandexv1")
            if source == "athena":
                self.assertIsInstance(speech._ww._mic, AthenaMic)
                self.assertIs(speech._ww._mic, speech._asr._mic)
            else:
                self.assertIsNone(speech._athena)
                self.assertEqual(speech._ww._mic().source, source)
                self.assertEqual(speech._asr._mic().source, source)
            speech.close()

    def test_athena_sends_only_question_pcm(self):
        # Тихая речь ниже порога dBFS, громкий фон без флага VAD.
        frames = [packet(i, int(i < 17), 1 if i < 17 else 10000)
                  for i in range(17 + 94)]
        mic = Pipe(frames, stale=[packet(9, 1, 999)])
        speech = Speech(mic_source="athena", ww=Mock(), asr_silence=1.5)
        speech._athena = mic
        speech.open()
        speech._asr.config.engine_options.update(self.options)
        with patch("micro_asr.asr.SpeechDetector", side_effect=AssertionError):
            self.assertEqual(speech.capture(), "ok")
        self.transport.post.assert_called_once()
        _, path, data = self.transport.post.call_args.args
        self.assertIn("format=lpcm", path)
        self.assertIn("sampleRateHertz=16000", path)
        self.assertEqual(data, b"".join(frame[4:] for frame in frames))
        speech.close()

    def test_original_db_detector_and_speechkit(self):
        class Original:
            def open(self, **kwargs):
                self.frames = iter([b"\x00\x20" * 320] * 10 + [bytes(640)] * 5)

            def read(self, size):
                return next(self.frames, b"")

            def close(self):
                pass

        asr = ASR(engine="yandexv1", engine_options=self.options, mic=Original)
        self.assertEqual(asr.listen(until_silence=0.1, min_speech=0.13,
                                    threshold_db=-55), "ok")
        self.transport.post.assert_called_once()

    def test_silence_cancel_gap_and_truncation_never_sent(self):
        def listen(frames, cancel=None):
            asr = ASR(engine="yandexv1", engine_options=self.options,
                      mic=Pipe(frames))
            return asr.listen(min_speech=0.13, cancel=cancel)

        self.assertEqual(listen(packet(i, 0, 10000) for i in range(313)), "")
        speech = [packet(i, 1) for i in range(17)]
        with self.assertRaises(AsrCancelled):
            listen(speech, Mock(side_effect=[False] * 17 + [True]))
        for bad in [packet(18, 1), b"short"]:
            with self.assertRaises(AsrError):
                listen(speech + [bad])
        self.transport.post.assert_not_called()
