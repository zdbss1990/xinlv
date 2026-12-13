"""Provider ChatModels behind the existing project gateway contract."""
import json
import os
import time
from urllib.parse import urlparse
import openai
from langchain_openai import ChatOpenAI
from langchain_deepseek import ChatDeepSeek
from model_service import ModelServiceError, provider_options

def create_model(config,payload):
    provider=os.getenv("XINGLV_MODEL_PROVIDER","auto")
    if provider not in {"auto","deepseek","openai"}:
        raise ModelServiceError("MODEL_CONFIG_INVALID","模型供应商配置无效。")
    deepseek=provider=="deepseek" or (provider=="auto" and (urlparse(config["base_url"]).hostname=="api.deepseek.com" or config["model"].lower().startswith("deepseek")))
    cls=ChatDeepSeek if deepseek else ChatOpenAI
    kwargs={"model":config["model"],"api_key":config["api_key"],"base_url":config["base_url"],
            "max_tokens":payload.get("max_tokens"),"timeout":float(os.getenv("XINGLV_MODEL_TIMEOUT_SECONDS","60")),
            "max_retries":0,"cache":False,"stream_usage":False,"use_responses_api":False,
            "extra_body":provider_options(config),"http_socket_options":()}
    if payload.get("temperature") is not None:kwargs["temperature"]=payload["temperature"]
    model=cls(**kwargs)
    bindings={k:payload[k] for k in ("response_format","tools","tool_choice") if k in payload}
    return model.bind(**bindings) if bindings else model

def safe_error(exc):
    if isinstance(exc,ModelServiceError):return exc
    if isinstance(exc,openai.APITimeoutError):return ModelServiceError("MODEL_TIMEOUT","模型生成超时，请重试。")
    if isinstance(exc,openai.APIConnectionError):return ModelServiceError("MODEL_NETWORK_ERROR","模型连接中断，请重试。")
    if isinstance(exc,openai.APIStatusError):
        status=exc.status_code
        # Never return provider response bodies: they may contain private data.
        codes={
            400:("MODEL_BAD_REQUEST","模型请求格式错误，请检查请求参数与供应商兼容性。"),
            401:("MODEL_AUTH_FAILED","模型鉴权失败，请检查本机 API Key。"),
            402:("MODEL_INSUFFICIENT_BALANCE","模型 API 账户余额不足，请检查余额或调用额度。"),
            403:("MODEL_FORBIDDEN","模型服务拒绝访问，请检查 API Key 权限与模型授权。"),
            404:("MODEL_NOT_FOUND","模型或 API 地址不存在，请检查模型名称及服务地址。"),
            408:("MODEL_TIMEOUT","模型请求超时，请检查网络后重试。"),
            413:("MODEL_REQUEST_TOO_LARGE","模型请求体过大，请缩小选区后重试。"),
            422:("MODEL_INVALID_PARAMETERS","模型请求参数无效，请检查供应商支持的参数。"),
            429:("MODEL_RATE_LIMITED","模型请求频率或额度受限，请稍后重试。"),
        }
        code,message=codes.get(status,("MODEL_UNAVAILABLE","模型服务暂时不可用，请稍后重试。") if status>=500 else ("MODEL_REQUEST_REJECTED","模型请求被拒绝，请检查模型服务配置。"))
        return ModelServiceError(code, message, http_status=status)
    return ModelServiceError("MODEL_RESPONSE_INVALID","模型响应或适配配置无效。")

def text_content(message):
    content=message.content
    if isinstance(content,str):return content
    if isinstance(content,list):return "".join(x.get("text","") for x in content if isinstance(x,dict) and x.get("type")=="text")
    return ""

def as_service_result(message,config,started):
    metadata=message.response_metadata or {}
    extra=message.additional_kwargs or {}
    usage=metadata.get("token_usage") or {}
    if not usage and message.usage_metadata:
        u=message.usage_metadata
        usage={"prompt_tokens":u.get("input_tokens"),"completion_tokens":u.get("output_tokens"),"total_tokens":u.get("total_tokens")}
        details=u.get("output_token_details") or {}
        if "reasoning" in details:usage["completion_tokens_details"]={"reasoning_tokens":details["reasoning"]}
    calls=extra.get("tool_calls") or [{"id":c.get("id"),"type":"function","function":{"name":c["name"],"arguments":json.dumps(c["args"],ensure_ascii=False)}} for c in message.tool_calls]
    body={"role":"assistant","content":text_content(message)}
    if calls:body["tool_calls"]=calls
    if isinstance(extra.get("reasoning_content"),str):body["reasoning_content"]=extra["reasoning_content"]
    return {"message":body,"finish_reason":metadata.get("finish_reason"),"data":{"usage":usage},
            "latency_ms":int((time.monotonic()-started)*1000),"model":metadata.get("model_name") or config["model"]}

def invoke(config,payload):
    started=time.monotonic()
    try:
        response=create_model(config,payload).invoke(payload["messages"])
        return as_service_result(response,config,started)
    except (openai.OpenAIError,ValueError,TypeError,KeyError,ImportError,ModelServiceError) as exc:
        raise safe_error(exc) from None

async def stream(config,payload,on_delta):
    finish=None
    try:
        async for chunk in create_model(config,payload).astream(payload["messages"]):
            finish=chunk.response_metadata.get("finish_reason") or finish
            if text:=text_content(chunk):on_delta(text)
    except (openai.OpenAIError,ValueError,TypeError,KeyError,ImportError,ModelServiceError) as exc:
        raise safe_error(exc) from None
    if finish=="length":raise ModelServiceError("MODEL_OUTPUT_TRUNCATED","模型输出达到长度限制，请缩小请求范围后重试。")
    if finish!="stop":raise ModelServiceError("MODEL_STREAM_INCOMPLETE","模型输出未完整结束，请缩小请求范围后重试。")
