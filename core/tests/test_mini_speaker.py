import sys
import unittest
from pathlib import Path
from unittest.mock import call, patch

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))

from micro_hal import hal_speaker as sp


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        for name, value in [("_PAUSED", False), ("_ACTIVE_SINK", "master"),
                            ("_STOPPED_PID", None)]:
            guard = patch.object(sp, name, value)
            guard.start()
            self.addCleanup(guard.stop)

    def test_stop_releases_paused_sink(self):
        with patch.object(sp, "_read_pid", return_value=42), \
                patch.object(sp, "_is_player", return_value=True), \
                patch.object(sp, "_alive", side_effect=[True, True, False, False]), \
                patch.object(sp, "_forget_pid"), patch.object(sp, "_remove_status"), \
                patch.object(sp.hal_common, "run") as run, \
                patch.object(sp, "_suspend_sink", return_value=True) as suspend:
            self.assertTrue(sp.pause())
            self.assertTrue(sp.stop())
            run.assert_called_once_with("kill 42")
            self.assertEqual(suspend.call_args_list,
                             [call("master", True), call("master", False)])
            self.assertFalse(sp._PAUSED)

    def test_exit_and_release_retry(self):
        with patch.object(sp, "_read_pid", return_value=None), \
                patch.object(sp, "_scan", return_value=None), \
                patch.object(sp, "_suspend_sink", side_effect=[False, False, True]) as suspend:
            sp.running()
            suspend.assert_not_called()
            sp._PAUSED = True
            self.assertIsNone(sp.running())
            with self.assertRaises(sp.HalError):
                sp._set_sink("next")
            self.assertEqual(sp._ACTIVE_SINK, "master")
            sp._set_sink("next")
            self.assertFalse(sp._PAUSED)
            self.assertEqual(suspend.call_args_list, [call("master", False)] * 3)
