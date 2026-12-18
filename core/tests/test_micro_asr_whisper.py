#!/usr/bin/env python3
"""Тесты `micro_asr`: движок Whisper HTTP."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bins" / "micro_p_libs"))

from micro_asr import AsrError, available_engines  # noqa: E402
from micro_asr.engines.whisper_http import (  # noqa: E402
    WhisperHttpEngine, parse_url)


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.posts = []

    def post(self, host, path, body, headers=None, timeout=None,
             secure=True, port=None):
        self.posts.append((host, path, body, headers, port, secure))
        return self.response


class WhisperTest(unittest.TestCase):
    def test_parse_url(self):
        self.assertEqual(
            parse_url("http://10.115.0.2:8764"),
            ("10.115.0.2", 8764, "/recognize", False))

    def test_recognize(self):
        pcm = b"\x01\x00" * 16000
        body = json.dumps({"text": "включи свет"}).encode("utf-8")
        transport = FakeTransport((200, {}, body))
        engine = WhisperHttpEngine()
        engine.open(language="ru-RU", sample_rate=16000,
                    url="http://127.0.0.1:8764", transport=transport)
        self.assertEqual(engine.recognize(pcm), "включи свет")
        host, path, sent, headers, port, secure = transport.posts[0]
        self.assertEqual((host, port, secure), ("127.0.0.1", 8764, False))
        self.assertEqual(
            path, "/recognize?rate=16000&language=ru-RU")
        self.assertEqual(sent, pcm)
        self.assertEqual(headers["Content-Type"],
                         "application/octet-stream")

    def test_error(self):
        engine = WhisperHttpEngine()
        engine.open(
            url="http://127.0.0.1:8764",
            transport=FakeTransport(
                (400, {}, b'{"error":"bad audio"}')))
        with self.assertRaises(AsrError) as ctx:
            engine.recognize(b"\x00\x00" * 100)
        self.assertIn("Whisper: 400", str(ctx.exception))

    def test_empty_text(self):
        engine = WhisperHttpEngine()
        engine.open(
            url="http://127.0.0.1:8764",
            transport=FakeTransport((200, {}, b'{"text":""}')))
        self.assertEqual(engine.recognize(b"\x00\x00" * 100), "")

    def test_registry(self):
        self.assertIn("whisper_http", available_engines())


if __name__ == "__main__":
    unittest.main(verbosity=2)
