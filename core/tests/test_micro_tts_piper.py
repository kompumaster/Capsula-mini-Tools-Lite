#!/usr/bin/env python3
"""Тесты `micro_tts`: движок Piper HTTP."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bins" / "micro_p_libs"))

from micro_tts import available_engines  # noqa: E402
from micro_tts.engines.piper_http import (  # noqa: E402
    PiperHttpEngine, parse_url, parse_wav)


def make_wav(pcm, rate=22050):
    if len(pcm) % 2:
        pcm += b"\x00"
    size = len(pcm)
    header = (
        b"RIFF" + (36 + size).to_bytes(4, "little") + b"WAVE"
        + b"fmt " + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little") + (1).to_bytes(2, "little")
        + rate.to_bytes(4, "little") + (rate * 2).to_bytes(4, "little")
        + (2).to_bytes(2, "little") + (16).to_bytes(2, "little")
        + b"data" + size.to_bytes(4, "little"))
    return header + pcm


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.posts = []

    def post(self, host, path, body, headers=None, timeout=None,
             secure=True, port=None):
        self.posts.append((host, path, body, headers, port, secure))
        return self.response


class PiperTest(unittest.TestCase):
    def test_parse_url(self):
        self.assertEqual(
            parse_url("http://10.115.0.2:8763"),
            ("10.115.0.2", 8763, "/synthesize", False))

    def test_parse_wav(self):
        pcm, rate = parse_wav(make_wav(b"\x01\x00\x02\x00"))
        self.assertEqual(pcm, b"\x01\x00\x02\x00")
        self.assertEqual(rate, 22050)

    def test_synthesize(self):
        pcm = b"\x10\x00" * 100
        transport = FakeTransport((200, {}, make_wav(pcm)))
        engine = PiperHttpEngine()
        engine.open(url="http://127.0.0.1:8763", transport=transport,
                    speed=1.0)
        self.assertEqual(engine.format().rate, 22050)
        self.assertEqual(engine.synthesize("Привет"), pcm)
        host, path, body, headers, port, secure = transport.posts[0]
        self.assertEqual((host, path, port, secure),
                         ("127.0.0.1", "/synthesize", 8763, False))
        self.assertEqual(json.loads(body.decode("utf-8")),
                         {"text": "Привет", "length_scale": 1.0})
        self.assertEqual(headers["Content-Type"], "application/json")

    def test_error(self):
        body = b'{"error":"bad text"}'
        engine = PiperHttpEngine()
        engine.open(url="http://127.0.0.1:8763",
                    transport=FakeTransport((400, {}, body)))
        with self.assertRaises(Exception) as ctx:
            engine.synthesize("x")
        self.assertIn("Piper: 400", str(ctx.exception))

    def test_registry(self):
        self.assertIn("piper_http", available_engines())


if __name__ == "__main__":
    unittest.main(verbosity=2)
