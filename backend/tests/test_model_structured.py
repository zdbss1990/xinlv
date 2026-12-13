import unittest
from pydantic import BaseModel
from model_structured import parse_complete, typed_call
from unittest.mock import Mock

class Result(BaseModel):
    text: str

class StructuredHarnessTests(unittest.TestCase):
    def test_complete_only(self):
        self.assertEqual(parse_complete('{"text":"ok"}',Result).text,"ok")
        with self.assertRaises(ValueError):parse_complete('{"text":"partial"',Result)
    def test_bounded_retry_on_invalid_schema(self):
        completion=Mock(side_effect=[{"message":{"content":"{}"}},{"message":{"content":"{\"text\":\"ok\"}"}}])
        result=typed_call([{"role":"system","content":"JSON"}],Result,completion=completion,max_tokens=8192,temperature=.2)
        self.assertEqual(result.text,"ok")
        self.assertEqual(completion.call_count,2)
