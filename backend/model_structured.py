"""Typed LangChain output parsing over existing authenticated model transport.
Never repair a truncated JSON into a successful business result.
"""
import json
from typing import TypeVar
from pydantic import BaseModel
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import RunnableLambda
from model_service import ModelServiceError

T=TypeVar("T",bound=BaseModel)

def parse_complete(content: str, schema: type[T]) -> T:
    # LangChain's parser tolerates partial JSON by design; a terminal
    # business result must be a complete document before schema parsing.
    value=content.strip()
    if value.startswith("```json") and value.endswith("```"):
        value=value[7:-3].strip()
    json.loads(value)
    return PydanticOutputParser(pydantic_object=schema).invoke(value)

def typed_call(messages, schema: type[T], *, completion, max_tokens, temperature, stage="structured"):
    parser=PydanticOutputParser(pydantic_object=schema)
    messages=[{**m} for m in messages]
    messages[0]["content"]+="\n"+parser.get_format_instructions()
    from context_engine import budget_messages
    # Include schema instructions in the measured input.
    messages=budget_messages(messages,stage=stage,output_tokens=max_tokens)
    def invoke(_):
        response=completion(messages,max_tokens=max_tokens,temperature=temperature,json_output=True)
        if response.get("finish_reason")=="length":
            raise ModelServiceError("MODEL_OUTPUT_TRUNCATED","未完整输出结构化结果。")
        return parse_complete(response["message"]["content"],schema)
    # Retry parsing failures once, never auth, network or truncated responses
    # with identical parameters. Caller retains its existing stage policy.
    return RunnableLambda(invoke).with_retry(retry_if_exception_type=(json.JSONDecodeError,OutputParserException),stop_after_attempt=2,wait_exponential_jitter=False).invoke(None)
