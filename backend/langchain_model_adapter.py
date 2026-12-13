"""Provider ChatModels behind the existing project gateway contract."""
import json
import os
import time
from urllib.parse import urlparse
import openai
from langchain_openai import ChatOpenAI
from langchain_deepseek import ChatDeepSeek
from model_gateway import ModelGatewayError, provider_options

def create_model(config,payload):
    provider=os.getenv("XINGLV_MODEL_PROVIDER","auto")
    if provider not in {"auto","deepseek","openai"}:
        raise ModelGatewayError("MODEL_CONFIG_INVALID","模型供应商配置无效。")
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
    if isinstance(exc,ModelGatewayError):return exc
    if isinstance(exc,openai.APITimeoutError):return ModelGatewayError("MODEL_TIMEOUT","模型生成超时，请重试。")
    if isinstance(exc,openai.APIConnectionError):return ModelGatewayError("MODEL_NETWORK_ERROR","模型连接中断，请重试。")
    if isinstance(exc,openai.APIStatusError):
        status=exc.status_code
        if status in (401,403):return ModelGatewayError("MODEL_AUTH_FAILED","模型鉴权失败，请检查本机 API Key。")
        if status==429:return ModelGatewayError("MODEL_RATE_LIMITED","模型请求受限或额度不足，请稍后重试。")
        if status>=500:return ModelGatewayError("MODEL_UNAVAILABLE","模型服务暂时不可用，请稍后重试。")
        return ModelGatewayError("MODEL_REQUEST_REJECTED","模型请求被拒绝，请检查模型名称和请求参数。")
    return ModelGatewayError("MODEL_RESPONSE_INVALID","模型响应或适配配置无效。")

def text_content(message):
    content=message.content
    if isinstance(content,str):return content
    if isinstance(content,list):return "".join(x.get("text","") for x in content if isinstance(x,dict) and x.get("type")=="text")
    return ""

def as_gateway_result(message,config,started):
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
        return as_gateway_result(response,config,started)
    except (openai.OpenAIError,ValueError,TypeError,KeyError,ImportError,ModelGatewayError) as exc:
        raise safe_error(exc) from None

async def stream(config,payload,on_delta):
    finish=None
    try:
        async for chunk in create_model(config,payload).astream(payload["messages"]):
            finish=chunk.response_metadata.get("finish_reason") or finish
            if text:=text_content(chunk):on_delta(text)
    except (openai.OpenAIError,ValueError,TypeError,KeyError,ImportError,ModelGatewayError) as exc:
        raise safe_error(exc) from None
    if finish=="length":raise ModelGatewayError("MODEL_OUTPUT_TRUNCATED","模型输出达到长度限制，请缩小请求范围后重试。")
    if finish!="stop":raise ModelGatewayError("MODEL_STREAM_INCOMPLETE","模型输出未完整结束，请缩小请求范围后重试。")
