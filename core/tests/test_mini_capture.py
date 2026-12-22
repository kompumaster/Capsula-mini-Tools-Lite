import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))

from micro_agent.agent import Agent, ButtonRouter
from micro_agent.core import events as ev
from micro_agent.modules.speech import Speech
from micro_asr.engines.yandexv1 import YandexV1Engine
from micro_asr.errors import AsrCancelled, AsrError


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.agent = Agent()
        self.agent.router = ButtonRouter()
        self.agent.state.state = "wake"
        self.buttons = Mock()
        self.agent.services["buttons"] = self.buttons

    def test_cancel_does_not_poll_media(self):
        self.buttons.poll.side_effect = [[], [], [("circle", "click")]]
        with patch.object(self.agent, "_button_context") as context:
            self.assertEqual(self.agent._poll_buttons(), [])
            self.assertFalse(self.agent._poll_capture_cancel())
            self.assertTrue(self.agent._poll_capture_cancel())
            context.assert_not_called()

    def test_mute_during_recording(self):
        ww, asr = Mock(), Mock()
        speech = Speech(ww=ww, asr=asr).open()
        self.agent.services["speech"] = speech
        self.buttons.poll.return_value = [("mic", "click")]
        modes = []
        self.agent.on("ui", lambda data: modes.append(data["mode"]))

        def listen(cancel, **options):
            self.assertEqual(modes, ["asr"])
            self.assertTrue(cancel())
            raise AsrCancelled("cancel")

        asr.listen.side_effect = listen
        with patch.object(self.agent, "_source_mute") as mute:
            self.agent._start_asr(speech)
            mute.assert_called_once_with(True)
            ww.start.assert_not_called()
            self.assertEqual([e.kind for e in self.agent.pending], [ev.CANCEL])
            self.agent._set_muted(False)
            ww.start.assert_called_once_with()

    def test_silence_and_errors(self):
        engine = YandexV1Engine()
        self.assertEqual(engine._result(200, b'{"result":" "}'), "")
        self.assertEqual(engine._result(200, b'{"result":"ok"}'), "ok")
        for status, body in [(200, b'{}'), (200, b'{"result":null}'),
                             (200, b'?'), (403, b'{}')]:
            with self.assertRaises(AsrError):
                engine._result(status, body)
