import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))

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
