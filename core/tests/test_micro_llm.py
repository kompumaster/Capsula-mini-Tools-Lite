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


SESSION = (200, {}, b'{"data":{"id":"ses_1"}}')
PROMPT = (200, {}, b'{"data":{"id":"msg_1"}}')
WAIT = (204, {}, b"")
MESSAGE = (200, {}, (
    b'{"data":[{"type":"assistant","content":['
    b'{"type":"reasoning","text":"thinking"},'
    b'{"type":"text","text":"ok"}]}]}'))


class FakeTransport:
    def __init__(self, post_results=None, get_results=None):
        self.post_results = list(post_results or [])
        self.get_results = list(get_results or [])
        self.delete_result = (204, {}, b"")
        self.posts = []
        self.gets = []
        self.deletes = []

    def _next(self, results, name):
        if not results:
            raise AssertionError("неожиданный {}".format(name))
        return results.pop(0)

    def get(self, host, path, headers=None, timeout=None, secure=True,
            port=None):
        self.gets.append((host, path, headers, port, secure))
        return self._next(self.get_results, "GET")

    def post(self, host, path, body, headers=None, timeout=None,
             secure=True, port=None):
        self.posts.append((host, path, body, headers, port, secure))
        return self._next(self.post_results, "POST")

    def delete(self, host, path, headers=None, timeout=None,
               secure=True, port=None):
        self.deletes.append((host, path, headers, port, secure))
        return self.delete_result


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

    def test_complete_via_session(self):
        transport = FakeTransport(
            post_results=[SESSION, PROMPT, WAIT],
            get_results=[MESSAGE])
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
        self.assertEqual(path, "/api/session")
        self.assertEqual(headers["Authorization"],
                         _basic_auth("opencode", "secret"))
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["model"],
                         {"id": "qwen4-35b-a3b-ud-iq4_xs",
                          "providerID": "strata"})
        self.assertEqual(payload["title"], "micro_agent")

        self.assertEqual(transport.posts[1][1],
                         "/api/session/ses_1/prompt")
        prompt = json.loads(transport.posts[1][2].decode("utf-8"))
        self.assertIn("Отвечай кратко.", prompt["text"])
        self.assertIn("Пользователь: Столица Франции?", prompt["text"])
        self.assertEqual(transport.posts[2][1],
                         "/api/experimental/session/ses_1/wait")
        self.assertIn("/api/session/ses_1/message",
                      transport.gets[0][1])
        self.assertEqual(transport.deletes[0][1], "/api/session/ses_1")

    def test_allowlist_permissions(self):
        transport = FakeTransport(
            post_results=[SESSION, PROMPT, WAIT],
            get_results=[MESSAGE])
        engine = self.engine(
            transport, allow="home-assistant_*, telegram_*")
        self.assertEqual(engine.complete([{"role": "user", "content": "x"}]),
                         "ok")
        payload = json.loads(transport.posts[0][2].decode("utf-8"))
        self.assertEqual(payload["permissions"], [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "home-assistant_*", "resource": "*",
             "effect": "allow"},
            {"action": "telegram_*", "resource": "*", "effect": "allow"},
        ])

    def test_model_provider_resolved_via_get(self):
        models = (200, {}, json.dumps({"data": [
            {"id": "qwen4-35b-a3b-ud-iq4_xs", "providerID": "strata"},
        ]}).encode("utf-8"))
        transport = FakeTransport(
            post_results=[SESSION, PROMPT, WAIT],
            get_results=[models, MESSAGE])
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
        transport = FakeTransport(
            post_results=[(401, {}, body)])
        engine = self.engine(transport)
        text = engine.complete([{"role": "user", "content": "x"}])
        self.assertIn("401", text)
        self.assertEqual(engine.last_error, text)
        self.assertEqual(transport.deletes, [])

    def test_session_deleted_on_error(self):
        transport = FakeTransport(
            post_results=[SESSION, (400, {}, b'{"message":"bad"}')])
        engine = self.engine(transport)
        text = engine.complete([{"role": "user", "content": "x"}])
        self.assertIn("400", text)
        self.assertEqual(transport.deletes[0][1], "/api/session/ses_1")

    def test_stream_single_piece(self):
        transport = FakeTransport(
            post_results=[SESSION, PROMPT, WAIT],
            get_results=[MESSAGE])
        engine = self.engine(transport)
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
