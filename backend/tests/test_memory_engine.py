import sqlite3
import unittest
import json
from pathlib import Path
from unittest.mock import patch
from context_engine import budget_messages
from chat import model_messages
from memory_engine import classify_preference, first_message_request
from profiles import change_field, read_fields

class MemoryTest(unittest.TestCase):
    def test_collection_order_and_clear(self):
        conn=sqlite3.connect(":memory:")
        conn.row_factory=sqlite3.Row
        # Minimal real migration prerequisites; schema for preferences/mutations from migration 008.
        root=Path(__file__).resolve().parents[1]
        conn.executescript("CREATE TABLE users(id TEXT PRIMARY KEY,profile_seq INTEGER); CREATE TABLE sessions(id TEXT PRIMARY KEY,owner_user_id TEXT); CREATE TABLE messages(id TEXT PRIMARY KEY,session_id TEXT,role TEXT,profile_intent_seq INTEGER,run_id TEXT); CREATE TABLE runs(id TEXT PRIMARY KEY,status TEXT); CREATE TABLE auth_settings(key TEXT PRIMARY KEY,value TEXT);")
        sql=(root/"008.sql").read_text()
        conn.executescript(sql[sql.index("CREATE TABLE user_preferences"):sql.index("ALTER TABLE sessions ADD COLUMN")])
        conn.executescript((root/"011.sql").read_text())
        conn.executescript((root/"012.sql").read_text())
        conn.execute("INSERT INTO users VALUES('a',10)")
        conn.execute("INSERT INTO sessions VALUES('s','a')")
        for i in range(1,5): conn.execute("INSERT INTO messages(id,session_id,role,profile_intent_seq) VALUES(?, 's','user',?)",(str(i),i))
        key="career.target_cities"
        change_field(conn,"a",key,"append",["杭州"],"2",message_id="2")
        change_field(conn,"a",key,"append",["上海"],"1",message_id="1")
        self.assertEqual(read_fields(conn,"a",[key])[key]["value"],["上海","杭州"])
        change_field(conn,"a",key,"clear",None,"4",message_id="4")
        self.assertEqual(change_field(conn,"a",key,"append",["北京"],"3",message_id="3")["status"],"stale")
        self.assertEqual(read_fields(conn,"a",[key])[key]["state"],"cleared")
        change_field(conn,"a",key,"set",["北京","上海"],"5")
        change_field(conn,"a",key,"remove",["北京"],"6")
        self.assertEqual(read_fields(conn,"a",[key])[key]["value"],["上海"])

    def test_classifier_requires_exact_quote_and_scope(self):
        text="以后默认使用英语面试"
        data={"operations":[{"key":"interview.language","operation":"set","value":"en","quote":text},{"key":"career.primary_role","operation":"set","value":"后端","quote":"并不存在的文字"}]}
        with patch("model_service.settings",return_value={"api_key":"test"}),patch("model_service.chat_completion",return_value={"message":{"content":json.dumps(data)}}):
            self.assertEqual(classify_preference(text),[("interview.language","set","en")])
        self.assertTrue(first_message_request("我第一轮说了什么？"))

    def test_complete_turn_budget(self):
        history=[{"role":"user","content":"甲"*300},{"role":"assistant","content":"乙"*300},{"role":"user","content":"近"},{"role":"assistant","content":"答"}]
        with patch.dict("os.environ",{"XINGLV_MODEL_INPUT_BYTES":"800"}):
            messages=model_messages(history,"本轮",None)
        self.assertEqual([m["role"] for m in messages],["system","user","assistant","user"])
        self.assertEqual(messages[1]["content"],"近")
