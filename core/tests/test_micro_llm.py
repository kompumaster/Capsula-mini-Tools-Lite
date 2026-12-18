#!/usr/bin/env python3
"""Тесты `micro_llm`: движок OpenCode и переключение движков."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bins" / "micro_p_libs"))

from micro_llm import LlmClient, available_engines  # noqa: E402
from micro_llm.engines.opencode import (  # noqa: E402
    OpenCodeEngine, _basic_auth, parse_url)


class FakeTransport:
    def __init__(self, response=None, get_response=None):
        self.response = response or (200, {}, b'{"data":{"text":"ok"}}')
        self.get_response = get_response
        self.posts = []
        self.gets = []

    def get(self, host, path, headers=None, timeout=None, secure=True,
            port=None):
        self.gets.append((host, path, headers, port, secure))
        if self.get_response is None:
            raise AssertionError("GET не ожидался")
        return self.get_response

    def post(self, host, path, body, headers=None, timeout=None,
             secure=True, port=None):
        self.posts.append((host, path, body, headers, port, secure))
        return self.response


class OpenCodeTest(unittest.TestCase):
    def engine(self, transport, **options):
        engine = OpenCodeEngine()
        options.setdefault("url", "http://10.115.0.2:49374")
        options.setdefault("password", "secret")
        options.setdefault("model", "strata/qwen4-35b-a3b-ud-iq4_xs")
        options.setdefault("transport", transport)
        engine.open(**options)
        return engine

    def test_parse_url(self):
        self.assertEqual(
            parse_url("http://10.115.0.2:49374"),
            ("10.115.0.2", 49374, "", False))
        self.assertEqual(
            parse_url("https://host/prefix/"),
            ("host", 443, "/prefix", True))

    def test_complete(self):
        transport = FakeTransport()
        engine = self.engine(transport)
        answer = engine.complete([
            {"role": "system", "content": "Отвечай кратко."},
            {"role": "user", "content": "Столица Франции?"},
        ])
        self.assertEqual(answer, "ok")
        self.assertIsNone(engine.last_error)
        self.assertEqual(engine.calls, 1)
        host, path, body, headers, port, secure = transport.posts[0]
        self.assertEqual((host, port, secure), ("10.115.0.2", 49374, False))
        self.assertEqual(path, "/api/experimental/generate/text")
        self.assertEqual(headers["Authorization"],
                         _basic_auth("opencode", "secret"))
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["model"],
                         {"id": "qwen4-35b-a3b-ud-iq4_xs",
                          "providerID": "strata"})
        self.assertIn("Отвечай кратко.", payload["prompt"])
        self.assertIn("Пользователь: Столица Франции?", payload["prompt"])

    def test_model_provider_resolved_via_get(self):
        models = json.dumps({"data": [
            {"id": "qwen4-35b-a3b-ud-iq4_xs", "providerID": "strata"},
        ]}).encode("utf-8")
        transport = FakeTransport(get_response=(200, {}, models))
        engine = self.engine(transport, model="qwen4-35b-a3b-ud-iq4_xs")
        self.assertEqual(engine.complete([{"role": "user", "content": "x"}]),
                         "ok")
        self.assertEqual(transport.gets[0][1], "/api/model")
        payload = json.loads(transport.posts[0][2].decode("utf-8"))
        self.assertEqual(payload["model"],
                         {"id": "qwen4-35b-a3b-ud-iq4_xs",
                          "providerID": "strata"})

    def test_auth_error(self):
        body = b'{"message":"Authentication required"}'
        engine = self.engine(FakeTransport(response=(401, {}, body)))
        text = engine.complete([{"role": "user", "content": "x"}])
        self.assertIn("401", text)
        self.assertEqual(engine.last_error, text)

    def test_stream_single_piece(self):
        engine = self.engine(FakeTransport())
        self.assertEqual(
            list(engine.stream([{"role": "user", "content": "x"}])), ["ok"])

    def test_registry_and_switch(self):
        self.assertIn("opencode", available_engines())
        client = LlmClient(engine="fake", system="Система")
        client.open()
        self.assertEqual(client.ask("раз"), "эхо: раз")
        client.switch_engine("fake", prefix="новое: ")
        self.assertEqual(client.info()["turns"], 1)
        self.assertEqual(client.ask("два"), "новое: два")
        self.assertEqual(client.info()["turns"], 2)
        client.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
