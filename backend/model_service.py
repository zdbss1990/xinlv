"""Single LangChain model service; provider communication is handled by ChatModels.

Credentials are read only from backend/.env or process environment. They are never
returned to clients and request headers or prompt contents are never logged.
"""
import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse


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


class ModelServiceError(Exception):
    def __init__(self, code, message, *, http_status=None):
        super().__init__(message)
        self.code = code
        self.safe_message = message
        self.http_status = http_status


def settings():
    # An unset or blank base URL uses the provider default; a missing API key
    # is then reported consistently as MODEL_UNCONFIGURED by _post().
    base = os.getenv("XINGLV_MODEL_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/") or DEFAULT_BASE_URL
    model = os.getenv("XINGLV_MODEL_NAME", DEFAULT_MODEL).strip()
    key = os.getenv("XINGLV_MODEL_API_KEY", "").strip()
    parsed = urlparse(base)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc or parsed.username or parsed.password:
        raise ModelServiceError("MODEL_CONFIG_INVALID", "模型地址配置无效。")
    if parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ModelServiceError("MODEL_CONFIG_INVALID", "模型服务必须使用 HTTPS。")
    if not model:
        raise ModelServiceError("MODEL_CONFIG_INVALID", "模型名称未配置。")
    return {"base_url": base, "model": model, "api_key": key}


def status():
    config={"base_url":DEFAULT_BASE_URL,"model":DEFAULT_MODEL}
    try:
        config = settings()
        configured = bool(config["api_key"])
        _load_adapter()
        return {
            "provider": "DeepSeek" if "deepseek" in config["base_url"] else "OpenAI-compatible",
            "base_url": config["base_url"],
            "model": config["model"],
            "configured": configured,
            "connected": False,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    except ModelServiceError as exc:
        return {
            "provider": "DeepSeek" if "deepseek" in config["base_url"] else "OpenAI-compatible",
            "base_url": config["base_url"],
            "model": config["model"],
            "configured": False,
            "connected": False,
            "safe_error_code": exc.code,
            "message": exc.safe_message,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def provider_options(config):
    """DeepSeek thinking control; compatible third-party endpoints opt in."""
    mode=os.getenv("XINGLV_MODEL_THINKING","auto").strip().lower()
    if mode not in {"auto","enabled","disabled","provider_default"}:
        raise ModelServiceError("MODEL_CONFIG_INVALID","模型思考模式配置无效。")
    if mode=="auto":
        mode="disabled" if urlparse(config["base_url"]).hostname=="api.deepseek.com" else "provider_default"
    return {"thinking":{"type":mode}} if mode in {"enabled","disabled"} else {}


def _load_adapter():
    try:
        import langchain_model_adapter
        return langchain_model_adapter
    except ImportError as exc:
        raise ModelServiceError("MODEL_DEPENDENCY_MISSING",
            "模型依赖未安装。请使用当前后端 Python 执行 pip install -r backend/requirements.txt 后重启。") from exc


def _post(payload):
    config=settings()
    if not config["api_key"]:
        raise ModelServiceError("MODEL_UNCONFIGURED","DeepSeek API Key 尚未配置。")
    return _load_adapter().invoke(config,payload)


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
        raise ModelServiceError("MODEL_OUTPUT_TRUNCATED","模型输出达到长度限制，未返回完整结果。")
    if tools is None:
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ModelServiceError("MODEL_RESPONSE_EMPTY", "模型没有返回有效文本。")
    return result


async def stream_chat_completion(messages, on_delta, *, max_tokens=4096, json_output=True, temperature=None):
    config = settings()
    if not config["api_key"]:
        raise ModelServiceError("MODEL_UNCONFIGURED", "DeepSeek API Key 尚未配置。")
    adapter=_load_adapter()
    try:
        async with asyncio.timeout(120):
            await adapter.stream(config,{"messages":messages,"max_tokens":max_tokens,
                **({"response_format":{"type":"json_object"}} if json_output else {}),
                **({"temperature":temperature} if temperature is not None else {})},on_delta)
    except TimeoutError as exc:
        raise ModelServiceError("MODEL_TIMEOUT","模型生成超时，请重试。") from exc


def test_connection():
    result = chat_completion(
        [{"role": "user", "content": "Reply with exactly: Xinglv DeepSeek connection OK"}],
        max_tokens=32,
    )
    content = result["message"].get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ModelServiceError("MODEL_RESPONSE_EMPTY", "模型连接成功但没有返回有效文本。")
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
        raise ModelServiceError("MODEL_TOOLS_UNSUPPORTED", "模型没有返回 Function Calling 工具调用。")
    for call in calls:
        function = call.get("function", {})
        if function.get("name") == "xinglv_connection_probe":
            try:
                args = json.loads(function.get("arguments", "{}"))
            except ValueError as exc:
                raise ModelServiceError("MODEL_TOOL_RESPONSE_INVALID", "模型工具参数不是有效 JSON。") from exc
            if args.get("ok") is True:
                return {
                    "success": True,
                    "provider": "DeepSeek",
                    "model": result["model"],
                    "latency_ms": result["latency_ms"],
                    "safe_error_code": None,
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                }
    raise ModelServiceError("MODEL_TOOLS_UNSUPPORTED", "模型工具调用与预期不匹配。")
