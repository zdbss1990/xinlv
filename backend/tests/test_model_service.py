import asyncio
import json
import os
import unittest
from unittest.mock import patch
import model_service

class ModelServiceTests(unittest.TestCase):
    def test_default_profile(self):
        with patch.dict(os.environ,{},clear=True):
            value=model_service.status()
        self.assertEqual(value["model"],"deepseek-chat")
        self.assertFalse(value["configured"])
    def test_missing_adapter_returns_safe_error(self):
        with patch.dict(os.environ,{"XINGLV_MODEL_API_KEY":"test-private"}),patch.dict("sys.modules",{"langchain_model_adapter":None}):
            value=model_service.status()
            self.assertEqual(value["safe_error_code"],"MODEL_DEPENDENCY_MISSING")
            with self.assertRaises(model_service.ModelServiceError) as error:
                model_service.chat_completion([{"role":"user","content":"test"}])
            self.assertEqual(error.exception.code,"MODEL_DEPENDENCY_MISSING")
            self.assertNotIn("test-private",str(error.exception))
    def test_connection_probe(self):
        with patch.object(model_service,"_post",return_value={"message":{"content":"OK"},"finish_reason":"stop","model":"deepseek-chat","latency_ms":1}):
            self.assertTrue(model_service.test_connection()["success"])
    def test_tool_probe(self):
        with patch.object(model_service,"_post",return_value={"message":{"content":"","tool_calls":[{"function":{"name":"xinglv_connection_probe","arguments":"{\"ok\":true}"}}]},"finish_reason":"tool_calls","model":"deepseek-chat","latency_ms":1}):
            self.assertTrue(model_service.test_tool_calling()["success"])
    def test_native_thinking_disabled_and_proxy_default(self):
        with patch.dict(os.environ,{"XINGLV_MODEL_THINKING":"auto"}):
            self.assertEqual(model_service.provider_options({"base_url":"https://api.deepseek.com"}),{"thinking":{"type":"disabled"}})
            self.assertEqual(model_service.provider_options({"base_url":"https://example.com"}),{})
    def test_length_is_not_empty_or_success(self):
        with patch.object(model_service,"_post",return_value={"finish_reason":"length","message":{"content":""}}):
            with self.assertRaises(model_service.ModelServiceError) as error:
                model_service.chat_completion([],json_output=True)
        self.assertEqual(error.exception.code,"MODEL_OUTPUT_TRUNCATED")
    def test_missing_adapter_stream(self):
        with patch.dict(os.environ,{"XINGLV_MODEL_API_KEY":"test-private"}),patch.dict("sys.modules",{"langchain_model_adapter":None}):
            with self.assertRaises(model_service.ModelServiceError) as error:
                asyncio.run(model_service.stream_chat_completion([],lambda _:None))
            self.assertEqual(error.exception.code,"MODEL_DEPENDENCY_MISSING")
    def test_missing_adapter_model_test_http_is_not_500(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from models import router
        from access import current_user
        application=FastAPI()
        application.include_router(router)
        application.dependency_overrides[current_user]=lambda: None
        with patch.dict(os.environ,{"XINGLV_MODEL_API_KEY":"test-private"}),patch.dict("sys.modules",{"langchain_model_adapter":None}),TestClient(application) as client:
            reply=client.post("/api/models/test")
            self.assertEqual(reply.status_code,200)
            self.assertFalse(reply.json()["success"])
            self.assertEqual(reply.json()["safe_error_code"],"MODEL_DEPENDENCY_MISSING")
