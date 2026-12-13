import asyncio
import json
import os
import unittest
from unittest.mock import patch

import httpx

import model_gateway


class ModelGatewayTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{"XINGLV_MODEL_ADAPTER":"legacy"})
        env.start();self.addCleanup(env.stop)

    def test_default_profile_is_deepseek_but_not_connected_without_key(self):
        with patch.dict(os.environ, {}, clear=True):
            value = model_gateway.status()
        self.assertEqual(value["base_url"], "https://api.deepseek.com")
        self.assertEqual(value["model"], "deepseek-chat")
        self.assertFalse(value["configured"])
        self.assertFalse(value["connected"])

    def test_chat_adapter_calls_openai_compatible_endpoint(self):
        def fake_post(url, *, json, headers, timeout):
            request = httpx.Request("POST", url, headers=headers, json=json)
            self.assertEqual(request.url.path, "/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer test-secret")
            self.assertEqual(json["model"], "deepseek-chat")
            return httpx.Response(200, json={"model": "deepseek-chat", "choices": [{
                "finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}
            }]})
        with patch.dict(os.environ, {
            "XINGLV_MODEL_BASE_URL": "https://api.deepseek.com",
            "XINGLV_MODEL_NAME": "deepseek-chat",
            "XINGLV_MODEL_API_KEY": "test-secret",
        }), patch.object(model_gateway.httpx, "post", side_effect=fake_post):
            result = model_gateway.chat_completion([{"role": "user", "content": "hello"}])
        self.assertEqual(result["message"]["content"], "OK")
        self.assertNotIn("api_key", result)

    def test_function_calling_contract_is_sent_and_parsed(self):
        def fake_post(url, *, json, headers, timeout):
            self.assertEqual(json["tools"][0]["function"]["name"], "xinglv_connection_probe")
            return httpx.Response(200, json={"model": "deepseek-chat", "choices": [{
                "finish_reason": "tool_calls",
                "message": {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "call_1", "type": "function", "function": {
                        "name": "xinglv_connection_probe", "arguments": "{\"ok\":true}"
                    }
                }]}
            }]})
        with patch.dict(os.environ, {
            "XINGLV_MODEL_BASE_URL": "https://api.deepseek.com",
            "XINGLV_MODEL_NAME": "deepseek-chat",
            "XINGLV_MODEL_API_KEY": "test-secret",
        }), patch.object(model_gateway.httpx, "post", side_effect=fake_post):
            result = model_gateway.test_tool_calling()
        self.assertTrue(result["success"])

    def test_auth_error_is_safe(self):
        def fake_post(url, *, json, headers, timeout):
            return httpx.Response(401, json={"error": {"message": "sensitive upstream text"}})
        with patch.dict(os.environ, {
            "XINGLV_MODEL_BASE_URL": "https://api.deepseek.com",
            "XINGLV_MODEL_NAME": "deepseek-chat",
            "XINGLV_MODEL_API_KEY": "test-secret",
        }), patch.object(model_gateway.httpx, "post", side_effect=fake_post):
            with self.assertRaises(model_gateway.ModelGatewayError) as error:
                model_gateway.chat_completion([{"role": "user", "content": "hello"}])
        self.assertEqual(error.exception.code, "MODEL_AUTH_FAILED")
        self.assertNotIn("sensitive", str(error.exception))


class ModelStreamingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env=patch.dict(os.environ,{"XINGLV_MODEL_ADAPTER":"legacy"})
        env.start();self.addCleanup(env.stop)

    async def test_stream_request_and_deltas_before_completion(self):
        received = asyncio.Event()
        release = asyncio.Event()

        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b': heartbeat\r\n\r\ndata: {"choices":[{"delta":{"content":"first"}}]}\r\n\r\n'
                await release.wait()
                yield b'data: {"choices":[{"delta":{"content":" second"}}]}\n\n'
                yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'

        def upstream(request):
            self.assertEqual(request.url.path, "/chat/completions")
            self.assertTrue(json.loads(request.content)["stream"])
            return httpx.Response(200, stream=Stream())

        parts = []

        def delta(text):
            parts.append(text)
            received.set()

        client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        with patch.dict(os.environ, {"XINGLV_MODEL_API_KEY": "test-secret"}), \
                patch.object(model_gateway.httpx, "AsyncClient", return_value=client):
            task = asyncio.create_task(model_gateway.stream_chat_completion([], delta))
            try:
                await asyncio.wait_for(received.wait(), timeout=2)
                self.assertFalse(task.done())
                self.assertEqual(parts, ["first"])
            finally:
                release.set()
                await task
        self.assertEqual(parts, ["first", " second"])

    async def test_stream_failures(self):
        def timed_out(request):
            raise httpx.ReadTimeout("timeout")

        cases = [
            (lambda _: httpx.Response(401), "MODEL_AUTH_FAILED"),
            (lambda _: httpx.Response(200, content=b'data: {"choices":[]}\n\n'), "MODEL_STREAM_INCOMPLETE"),
            (timed_out, "MODEL_TIMEOUT"),
        ]
        for upstream, code in cases:
            client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
            with self.subTest(code=code), patch.dict(os.environ, {"XINGLV_MODEL_API_KEY": "test-secret"}), \
                    patch.object(model_gateway.httpx, "AsyncClient", return_value=client):
                with self.assertRaises(model_gateway.ModelGatewayError) as error:
                    await model_gateway.stream_chat_completion([], lambda _: None)
                self.assertEqual(error.exception.code, code)


if __name__ == "__main__":
    unittest.main()

class ModelHarnessTests(unittest.TestCase):
    def test_native_thinking_disabled_and_proxy_default(self):
        with patch.dict(os.environ,{"XINGLV_MODEL_THINKING":"auto"}):
            self.assertEqual(model_gateway.provider_options({"base_url":"https://api.deepseek.com"}),{"thinking":{"type":"disabled"}})
            self.assertEqual(model_gateway.provider_options({"base_url":"https://example.com"}),{})
    def test_length_is_not_empty_or_success(self):
        with patch.object(model_gateway,"_post",return_value={"finish_reason":"length","message":{"content":""}}):
            with self.assertRaises(model_gateway.ModelGatewayError) as error:
                model_gateway.chat_completion([],json_output=True)
        self.assertEqual(error.exception.code,"MODEL_OUTPUT_TRUNCATED")
