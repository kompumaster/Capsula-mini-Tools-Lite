import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))

from micro_agent.agent import build_tts_options
from micro_agent.settings import Settings
from micro_tts.engine.registry import get_engine
from micro_tts.engines.yandexv3 import decode_pcm
from micro_tts.errors import TtsError
from micro_agent.modules.tts import Tts, _AnswerParts
from micro_tts.player.fake import FakePlayer


class AnswerTests(unittest.TestCase):
    def make_agent(self, transport):
        agent = Tts(engine="yandexv1", retry_delay=0, options={
            "api_key": "test", "transport": transport,
        }).open()
        self.addCleanup(agent.close)
        player = FakePlayer()
        agent._tts.config.player = player
        return agent, player

    def test_sentences(self):
        parts = _AnswerParts()
        self.assertEqual(parts.prepare("Раз. Два.", 240), ["Раз. Два."])
        text = "Слово " * 120
        chunks = parts.prepare(text, 240)
        self.assertTrue(all(0 < len(part) <= 240 for part in chunks))
        self.assertEqual(" ".join(chunks), text.strip())

    def test_long_answer_cleanup(self):
        transport = Mock()
        transport.post.return_value = (200, {}, bytes(128))
        agent, player = self.make_agent(transport)
        with tempfile.TemporaryDirectory() as folder, \
                patch("micro_tts.tts.TEMP_DIR", folder), \
                patch("micro_tts.tts.TEMP_LIMIT", 100):
            agent.say("слово " * 120)
            self.assertGreater(transport.post.call_count, 1)
            self.assertEqual(player.starts, 1)
            self.assertFalse(agent._tts.release_finished())
            self.assertTrue(Path(player.last_path).is_file())
            player.finish()
            agent.poll(0)
            self.assertEqual(list(Path(folder).iterdir()), [])
            self.assertFalse(agent._tts._jobs)

    def test_reduce_request_after_allocation_failure(self):
        transport = Mock()
        transport.post.side_effect = [MemoryError("memory allocation failed"),
                                      (200, {}, bytes(128))]
        agent, player = self.make_agent(transport)
        agent.say("Привет.")
        self.assertEqual(agent.chunk_chars, 120)
        self.assertEqual(player.starts, 1)
        agent.stop()
        self.assertFalse(agent._tts._jobs)


class SpeechKitV3Tests(unittest.TestCase):
    def test_request_and_multiple_records(self):
        default = Settings.from_text("")
        self.assertEqual(default.get("tts", "engine"), "yandexv1")
        self.assertNotIn("pitch_shift", build_tts_options(default))
        settings = Settings.from_text("[tts]\nengine=yandexv3\npitch_shift=50")
        options = build_tts_options(settings)
        transport = Mock()
        transport.post.return_value = (200, {}, (
            b'{"result":{"audioChunk":{"data":"AQI="}}}\n'
            b'{"result":{"audioChunk":{"data":"AwQ="}}}'))
        engine = get_engine("yandexv3")
        engine.open(voice="ermil", transport=transport, api_key="test", **options)
        self.assertEqual(engine.synthesize("Привет"), bytes([1, 2, 3, 4]))
        args, kwargs = transport.post.call_args
        self.assertEqual(args[1], "/tts/v3/utteranceSynthesis")
        self.assertTrue(kwargs["secure"])
        body = json.loads(args[2])
        self.assertIn({"pitchShift": "50"}, body["hints"])
        self.assertEqual(body["outputAudioSpec"]["rawAudio"]["sampleRateHertz"], "16000")
        tag = engine.cache_tag()
        engine.open(voice="ermil", api_key="test", pitch_shift=0)
        self.assertNotEqual(tag, engine.cache_tag())
        with self.assertRaises(TtsError):
            engine.open(api_key="test", pitch_shift=1001)

    def test_reject_incomplete_audio(self):
        good = b'{"result":{"audioChunk":{"data":"AQI="}}}\n'
        for data in (b"", b"?", good + b'{"error":{"code":3}}',
                     b'{"result":{"audioChunk":{"data":"AQ=="}}}'):
            with self.assertRaises(TtsError):
                decode_pcm(data)
