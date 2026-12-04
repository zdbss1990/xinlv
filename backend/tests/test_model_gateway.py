import os
import unittest
from unittest.mock import patch

import httpx

import model_gateway


class ModelGatewayTests(unittest.TestCase):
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

    def test_stream_chat_completion_sends_stream_and_yields_real_deltas(self):
        class FakeStream:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def iter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"第一"}}]}'
                yield 'data: {"choices":[{"delta":{"content":"段内容"}}]}'
                yield 'data: [DONE]'
        def fake_stream(method, url, *, json, headers, timeout):
            self.assertEqual(method, "POST")
            self.assertTrue(json["stream"])
            self.assertEqual(url, "https://api.deepseek.com/chat/completions")
            return FakeStream()
        with patch.dict(os.environ, {
            "XINGLV_MODEL_BASE_URL": "https://api.deepseek.com",
            "XINGLV_MODEL_NAME": "deepseek-chat",
            "XINGLV_MODEL_API_KEY": "test-secret",
        }), patch.object(model_gateway.httpx, "stream", side_effect=fake_stream):
            self.assertEqual(list(model_gateway.stream_chat_completion([{"role": "user", "content": "hello"}])),
                             ["第一", "段内容"])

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


if __name__ == "__main__":
    unittest.main()
