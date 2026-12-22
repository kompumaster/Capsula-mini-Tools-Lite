import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))


class PortalTests(unittest.TestCase):
    def test_runner_and_standalone(self):
        with patch.object(sys, "path", sys.path.copy()):
            sys.path.insert(0, str(LIBS / "micro_hal/examples"))
            from micro_agent.modules import ap_runner
        portal = ap_runner.ap_portal

        class EndOfTest(Exception):
            pass

        for entry in (ap_runner.main, portal.main):
            server = Mock()
            server.accept.side_effect = EndOfTest
            with self.subTest(entry=entry), patch.object(portal, "SERVER", None), \
                    patch.object(portal, "_open_server", return_value=server) as bind, \
                    patch.object(portal, "hal_common") as hal, patch.object(portal, "_pid_alive"), \
                    patch.object(portal, "_has_address", return_value=True), \
                    patch.object(portal, "stop_ap"), patch.object(portal, "lib_wifi"):
                hal.run.return_value = 0
                with self.assertRaises(EndOfTest):
                    entry()
                bind.assert_called_once_with()
                server.accept.assert_called_once_with()
                server.close.assert_called_once_with()
                self.assertIsNone(portal.SERVER)
