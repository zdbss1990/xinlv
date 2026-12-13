"""Single server-side OpenAI-compatible model gateway.

Credentials are read only from backend/.env or process environment. They are never
returned to clients and request headers or prompt contents are never logged.
"""
import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


def _load_local_env():
    path = Path(__file__).with_name(".env")
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if value and value[0:1] in {"'", '"'} and value[-1:] == value[0]:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


_load_local_env()


class ModelGatewayError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.safe_message = message


def settings():
    # An unset or blank base URL uses the provider default; a missing API key
    # is then reported consistently as MODEL_UNCONFIGURED by _post().
    base = os.getenv("XINGLV_MODEL_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/") or DEFAULT_BASE_URL
    model = os.getenv("XINGLV_MODEL_NAME", DEFAULT_MODEL).strip()
    key = os.getenv("XINGLV_MODEL_API_KEY", "").strip()
    parsed = urlparse(base)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc or parsed.username or parsed.password:
        raise ModelGatewayError("MODEL_CONFIG_INVALID", "模型地址配置无效。")
    if parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ModelGatewayError("MODEL_CONFIG_INVALID", "模型服务必须使用 HTTPS。")
    if not model:
        raise ModelGatewayError("MODEL_CONFIG_INVALID", "模型名称未配置。")
    return {"base_url": base, "model": model, "api_key": key}


def status():
    try:
        config = settings()
        configured = bool(config["api_key"])
        return {
            "provider": "DeepSeek" if "deepseek" in config["base_url"] else "OpenAI-compatible",
            "base_url": config["base_url"],
            "model": config["model"],
            "configured": configured,
            "connected": False,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    except ModelGatewayError as exc:
        return {
            "provider": "DeepSeek",
            "base_url": DEFAULT_BASE_URL,
            "model": DEFAULT_MODEL,
            "configured": False,
            "connected": False,
            "safe_error_code": exc.code,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def _check_response(response):
    if response.status_code in {401, 403}:
        raise ModelGatewayError("MODEL_AUTH_FAILED", "模型鉴权失败，请检查本机 API Key。")
    if response.status_code == 429:
        raise ModelGatewayError("MODEL_RATE_LIMITED", "模型请求受限或额度不足，请稍后重试。")
    if response.status_code >= 500:
        raise ModelGatewayError("MODEL_UNAVAILABLE", "模型服务暂时不可用，请稍后重试。")
    if response.status_code >= 400:
        raise ModelGatewayError("MODEL_REQUEST_REJECTED", "模型请求被拒绝，请检查模型名称和请求参数。")


def provider_options(config):
    """DeepSeek thinking control; compatible third-party endpoints opt in."""
    mode=os.getenv("XINGLV_MODEL_THINKING","auto").strip().lower()
    if mode not in {"auto","enabled","disabled","provider_default"}:
        raise ModelGatewayError("MODEL_CONFIG_INVALID","模型思考模式配置无效。")
    if mode=="auto":
        mode="disabled" if urlparse(config["base_url"]).hostname=="api.deepseek.com" else "provider_default"
    return {"thinking":{"type":mode}} if mode in {"enabled","disabled"} else {}


def adapter_name():
    mode=os.getenv("XINGLV_MODEL_ADAPTER","langchain").strip().lower()
    if mode not in {"langchain","legacy"}:
        raise ModelGatewayError("MODEL_CONFIG_INVALID","模型适配器配置无效。")
    return mode


def _post(payload):
    if adapter_name()=="legacy":return _legacy_post(payload)
    config=settings()
    if not config["api_key"]:
        raise ModelGatewayError("MODEL_UNCONFIGURED","DeepSeek API Key 尚未配置。")
    from langchain_model_adapter import invoke
    return invoke(config,payload)


def _legacy_post(payload):
    config = settings()
    if not config["api_key"]:
        raise ModelGatewayError("MODEL_UNCONFIGURED", "DeepSeek API Key 尚未配置，请在 backend/.env 中设置。")
    started = time.monotonic()
    try:
        response = httpx.post(
            config["base_url"] + "/chat/completions",
            json={"model": config["model"], **provider_options(config), **payload},
            headers={"Authorization": "Bearer " + config["api_key"], "Content-Type": "application/json"},
            timeout=httpx.Timeout(float(os.getenv("XINGLV_MODEL_TIMEOUT_SECONDS","60")), connect=8.0),
        )
        _check_response(response)
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("choices"), list) or not data["choices"]:
            raise ModelGatewayError("MODEL_RESPONSE_INVALID", "模型返回结构无效。")
        choice = data["choices"][0]
        if not isinstance(choice, dict) or not isinstance(choice.get("message"), dict):
            raise ModelGatewayError("MODEL_RESPONSE_INVALID", "模型返回消息结构无效。")
        return {
            "data": data,
            "message": choice["message"],
            "finish_reason": choice.get("finish_reason"),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "model": data.get("model", config["model"]),
        }
    except ModelGatewayError:
        raise
    except httpx.TimeoutException as exc:
        raise ModelGatewayError("MODEL_TIMEOUT", "连接模型服务超时，请检查网络后重试。") from exc
    except httpx.RequestError as exc:
        raise ModelGatewayError("MODEL_NETWORK_ERROR", "无法连接模型服务，请检查网络和 DNS。") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise ModelGatewayError("MODEL_RESPONSE_INVALID", "模型返回内容无法解析。") from exc


def chat_completion(messages, *, max_tokens=512, tools=None, tool_choice=None, temperature=None, json_output=False):
    payload = {"messages": messages, "max_tokens": max_tokens}
    if temperature is not None: payload["temperature"] = temperature
    if json_output: payload["response_format"] = {"type":"json_object"}
    if tools is not None:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice or "auto"
    result = _post(payload)
    message = result["message"]
    if result.get("finish_reason")=="length":
        raise ModelGatewayError("MODEL_OUTPUT_TRUNCATED","模型输出达到长度限制，未返回完整结果。")
    if tools is None:
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ModelGatewayError("MODEL_RESPONSE_EMPTY", "模型没有返回有效文本。")
    return result


async def stream_chat_completion(messages, on_delta, *, max_tokens=4096, json_output=True, temperature=None):
    config = settings()
    if not config["api_key"]:
        raise ModelGatewayError("MODEL_UNCONFIGURED", "DeepSeek API Key 尚未配置。")
    if adapter_name()=="langchain":
        from langchain_model_adapter import stream
        try:
            async with asyncio.timeout(120):
                await stream(config,{"messages":messages,"max_tokens":max_tokens,
                    **({"response_format":{"type":"json_object"}} if json_output else {}),
                    **({"temperature":temperature} if temperature is not None else {})},on_delta)
        except TimeoutError as exc:
            raise ModelGatewayError("MODEL_TIMEOUT","模型生成超时，请重试。") from exc
        return
    finish = None
    response_format = {"type": "json_object"} if json_output else {"type": "text"}
    try:
        async with asyncio.timeout(120), httpx.AsyncClient(timeout=httpx.Timeout(35, connect=8)) as client:
            async with client.stream(
                "POST", config["base_url"] + "/chat/completions",
                headers={"Authorization": "Bearer " + config["api_key"], "Accept": "text/event-stream"},
                json={"model": config["model"], **provider_options(config), "messages": messages, "max_tokens": max_tokens,
                      "response_format": response_format, "stream": True, **({"temperature": temperature} if temperature is not None else {})},
            ) as response:
                _check_response(response)
                data = []
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        data.append(line[5:].lstrip(" "))
                    if line or not data:
                        continue
                    payload = "\n".join(data)
                    data.clear()
                    if payload == "[DONE]":
                        if finish == "stop":
                            return
                        break
                    chunk = json.loads(payload)
                    if chunk.get("error"):
                        raise ModelGatewayError("MODEL_UNAVAILABLE", "模型生成失败，请重试。")
                    for choice in chunk["choices"]:
                        if choice.get("index", 0) != 0:
                            continue
                        finish = choice.get("finish_reason") or finish
                        delta = choice["delta"].get("content")
                        if isinstance(delta, str) and delta:
                            on_delta(delta)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise ModelGatewayError("MODEL_TIMEOUT", "模型生成超时，请重试。") from exc
    except httpx.RequestError as exc:
        raise ModelGatewayError("MODEL_NETWORK_ERROR", "模型连接中断，请重试。") from exc
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ModelGatewayError("MODEL_RESPONSE_INVALID", "模型流式响应无法解析。") from exc
    if finish == "length":
        raise ModelGatewayError("MODEL_OUTPUT_TRUNCATED", "模型输出达到长度限制，请缩小请求范围后重试。")
    raise ModelGatewayError("MODEL_STREAM_INCOMPLETE", "模型输出未完整结束，请缩小请求范围后重试。")


def test_connection():
    result = chat_completion(
        [{"role": "user", "content": "Reply with exactly: Xinglv DeepSeek connection OK"}],
        max_tokens=32,
    )
    content = result["message"].get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ModelGatewayError("MODEL_RESPONSE_EMPTY", "模型连接成功但没有返回有效文本。")
    return {
        "success": True,
        "provider": "DeepSeek",
        "model": result["model"],
        "latency_ms": result["latency_ms"],
        "safe_error_code": None,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def test_tool_calling():
    tool = [{
        "type": "function",
        "function": {
            "name": "xinglv_connection_probe",
            "description": "Return a fixed confirmation that the model can call a tool.",
            "parameters": {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False},
        },
    }]
    result = chat_completion(
        [{"role": "user", "content": "Call xinglv_connection_probe with ok set to true."}],
        max_tokens=64,
        tools=tool,
        tool_choice={"type": "function", "function": {"name": "xinglv_connection_probe"}},
    )
    calls = result["message"].get("tool_calls")
    if result["finish_reason"] != "tool_calls" or not isinstance(calls, list) or not calls:
        raise ModelGatewayError("MODEL_TOOLS_UNSUPPORTED", "模型没有返回 Function Calling 工具调用。")
    for call in calls:
        function = call.get("function", {})
        if function.get("name") == "xinglv_connection_probe":
            try:
                args = json.loads(function.get("arguments", "{}"))
            except ValueError as exc:
                raise ModelGatewayError("MODEL_TOOL_RESPONSE_INVALID", "模型工具参数不是有效 JSON。") from exc
            if args.get("ok") is True:
                return {
                    "success": True,
                    "provider": "DeepSeek",
                    "model": result["model"],
                    "latency_ms": result["latency_ms"],
                    "safe_error_code": None,
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                }
    raise ModelGatewayError("MODEL_TOOLS_UNSUPPORTED", "模型工具调用与预期不匹配。")
