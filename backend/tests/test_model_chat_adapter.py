import json
import os
import unittest
from unittest.mock import patch
import httpx
from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI
import model_service
from langchain_model_adapter import create_model

ENV={"XINGLV_MODEL_PROVIDER":"deepseek","XINGLV_MODEL_API_KEY":"fixture","XINGLV_MODEL_BASE_URL":"https://api.deepseek.com","XINGLV_MODEL_NAME":"deepseek-chat"}
def with_transport(transport):
    def factory(**kwargs):
        kwargs.update(http_client=httpx.Client(transport=transport),http_async_client=httpx.AsyncClient(transport=transport))
        return ChatDeepSeek(**kwargs)
    return factory

class ChatAdapterTest(unittest.TestCase):
    def test_real_chatmodel_payload_and_metadata(self):
        def handler(req):
            payload=json.loads(req.content)
            self.assertEqual(payload["thinking"],{"type":"disabled"})
            self.assertEqual(payload["max_tokens"],8192)
            self.assertEqual(payload["response_format"],{"type":"json_object"})
            return httpx.Response(200,json={"id":"reply","object":"chat.completion","created":0,"model":"deepseek-chat","choices":[{"index":0,"message":{"role":"assistant","content":"{\"text\":\"ok\"}"},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":4,"total_tokens":14}})
        with patch.dict(os.environ,ENV),patch("langchain_model_adapter.ChatDeepSeek",side_effect=with_transport(httpx.MockTransport(handler))):
            out=model_service.chat_completion([{"role":"user","content":"JSON"}],max_tokens=8192,json_output=True)
        self.assertEqual(out["finish_reason"],"stop");self.assertEqual(out["data"]["usage"]["total_tokens"],14)
    def test_http_error_classification_does_not_expose_response_body(self):
        for status,code in [(400,"MODEL_BAD_REQUEST"),(402,"MODEL_INSUFFICIENT_BALANCE"),(403,"MODEL_FORBIDDEN"),(404,"MODEL_NOT_FOUND"),(422,"MODEL_INVALID_PARAMETERS"),(429,"MODEL_RATE_LIMITED"),(503,"MODEL_UNAVAILABLE")]:
            with self.subTest(status=status),patch.dict(os.environ,ENV),patch("langchain_model_adapter.ChatDeepSeek",side_effect=with_transport(httpx.MockTransport(lambda r:httpx.Response(status,json={"error":{"message":"private-provider-response","code":"fixture"}})))):
                with self.assertRaises(model_service.ModelServiceError) as error:
                    model_service.chat_completion([{"role":"user","content":"test"}])
                self.assertEqual(error.exception.code,code)
                self.assertEqual(error.exception.http_status,status)
                self.assertNotIn("private-provider-response",str(error.exception))

    def test_compatible_provider_class(self):
        with patch.dict(os.environ,{"XINGLV_MODEL_PROVIDER":"openai"}),patch("langchain_model_adapter.ChatOpenAI") as model:
            create_model({"base_url":"https://example.com","model":"other","api_key":"fixture"},{"max_tokens":100})
        model.assert_called_once()

class ChatAdapterStreamTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_chatmodel_sse(self):
        lines=[{"id":"x","object":"chat.completion.chunk","created":0,"model":"deepseek-chat","choices":[{"index":0,"delta":{"role":"assistant","content":"a"},"finish_reason":None}]},{"id":"x","object":"chat.completion.chunk","created":0,"model":"deepseek-chat","choices":[{"index":0,"delta":{"content":"b"},"finish_reason":"stop"}]}]
        raw="".join("data: "+json.dumps(x)+"\n\n" for x in lines)+"data: [DONE]\n\n"
        parts=[]
        with patch.dict(os.environ,ENV),patch("langchain_model_adapter.ChatDeepSeek",side_effect=with_transport(httpx.MockTransport(lambda r:httpx.Response(200,headers={"content-type":"text/event-stream"},content=raw)))):
            await model_service.stream_chat_completion([{"role":"user","content":"test"}],parts.append)
        self.assertEqual("".join(parts),"ab")
