import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))

from micro_agent.errors import AgentError
from micro_agent.settings import Settings


class SettingsTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "settings.ini"
            settings = Settings.from_text("[extra]\nname=кухня\n")
            settings.save(target.as_posix())
            settings.set("extra", "name", "комната")
            settings.save(target.as_posix())
            self.assertEqual(Settings.load(target).get("extra", "name"), "комната")

    def test_short_write_keeps_previous_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "settings.ini"
            target.write_bytes(b"old")
            settings = Settings.from_text("")
            writer = mock_open()
            writer.return_value.write.return_value = 1
            with patch("builtins.open", writer), self.assertRaises(AgentError):
                settings.save(target.as_posix())
            self.assertEqual(target.read_bytes(), b"old")
