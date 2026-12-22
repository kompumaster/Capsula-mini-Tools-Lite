import sys
import unittest
from pathlib import Path

LIBS = Path(__file__).resolve().parents[1] / "bins" / "micro_p_libs"
sys.path.insert(0, str(LIBS))

from micro_agent.commands import parse


class CommandTests(unittest.TestCase):
    def test_explicit_requests(self):
        for phrase, name in [
            ("Включи блютус", "bluetooth.on"), ("BT off", "bluetooth.off"),
            ("Громче!", "volume.up"), ("Убавь звук", "volume.down"),
            ("Покажи, пожалуйста, дату", "date"), ("Какое сегодня число?", "date"),
            ("Включи автояркость", "auto.on"), ("Выключи автояркость", "auto.off"),
            ("Подмигни", "face"), ("Улыбнись, пожалуйста", "face"),
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(parse(phrase).name, name)
        self.assertEqual(parse("Покажи сонный смайлик").face, "flat")
        self.assertEqual(parse("Покажи большой смайлик на экране").face, "big")

    def test_questions_and_negations(self):
        for phrase in [
            "Составь список продуктов", "Что такое персональный компьютер?",
            "Что происходит вокруг нас?", "Почему человеку нужен сон?",
            "Какой сегодня прогноз?", "Вычисли число пи", "На улице минус пять",
            "Не делай громче", "Плюс один", "Как подключить блютуз к магнитоле?",
            "Не включи автояркость", "Напомни выключить Bluetooth",
        ]:
            with self.subTest(phrase=phrase):
                self.assertIsNone(parse(phrase))
