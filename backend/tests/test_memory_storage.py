import json
import sqlite3
import unittest
from pathlib import Path
from memory.cache import LRUCache
from memory.conversation import page
from memory.summary import plan
from memory.snapshot import maybe_snapshot
from context.orchestrator import conversation_context

class StorageTest(unittest.TestCase):
    def setUp(self):
        self.conn=sqlite3.connect(":memory:")
        self.conn.row_factory=sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript("""CREATE TABLE users(id TEXT PRIMARY KEY);
         CREATE TABLE sessions(id TEXT PRIMARY KEY,owner_user_id TEXT);
         CREATE TABLE messages(id TEXT PRIMARY KEY,session_id TEXT,run_id TEXT,role TEXT,body TEXT,profile_intent_seq INTEGER);
         CREATE TABLE runs(id TEXT PRIMARY KEY,status TEXT,name TEXT,reason TEXT);
         CREATE TABLE memory_events(user_id TEXT,preference_key TEXT,event_seq INTEGER,operation TEXT,value_json TEXT,source_message_id TEXT);
         INSERT INTO users VALUES('u'); INSERT INTO sessions VALUES('s','u'),('other','u');""")
        self.conn.executescript((Path(__file__).resolve().parents[1]/"012.sql").read_text())

    def turn(self,i,status="succeeded",session="s"):
        run=f"{session}-{i}"
        self.conn.execute("INSERT INTO runs VALUES(?,?,'general_qa','MODEL_REPLIED')",(run,status))
        self.conn.execute("INSERT INTO messages(id,session_id,run_id,role,body,profile_intent_seq) VALUES(?,?,?,'user',?,?)",(run,session,run,"问题"*60,i))
        if status=="succeeded":
            self.conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,'assistant',?)",(run+"a",session,run,"回答"*60))

    def test_lru_ttl_copy_and_invalidation(self):
        now=[0]
        cache=LRUCache(2,10,lambda:now[0])
        v=cache.get("a",lambda:[1]);v.append(2)
        cache.get("b",lambda:[2]);self.assertEqual(cache.get("a",lambda:[]),[1])
        cache.get("c",lambda:[3]);self.assertNotIn("b",cache.items)
        now[0]=11;self.assertEqual(cache.get("a",lambda:[4]),[4])
        cache.invalidate(lambda k:k=="a");self.assertNotIn("a",cache.items)

    def test_cursor_complete_archive_and_session_isolation(self):
        for i in range(1,11): self.turn(i)
        self.turn(1,session="other")
        seen=[]; cursor=None
        while True:
            result=page(self.conn,"s",cursor,7)
            seen+= [x["id"] for x in result["items"]]
            cursor=result["next_before"]
            if cursor is None:break
        self.assertEqual(len(set(seen)),20);self.assertEqual(len(seen),20)
        self.assertFalse(any(x.startswith("other") for x in seen))

    def test_summary_prefix_and_context_excludes_covered(self):
        for i in range(1,31):self.turn(i)
        batch=plan(self.conn,"s",recent_bytes=1000,trigger_bytes=100,trigger_turns=2)
        self.assertIsNotNone(batch);self.assertGreater(batch["through"],0)
        self.assertLess(batch["through"],60)
        self.conn.execute("INSERT INTO conversation_summaries VALUES('s',?,1,'旧主题',0)",(batch["through"],))
        rows,summary=conversation_context(self.conn,"s",61)
        self.assertEqual(summary,"旧主题")
        self.assertTrue(all(r["sequence_no"]>batch["through"] for r in rows))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM messages").fetchone()[0],60)

    def test_snapshot_blocks_pending_and_keeps_events(self):
        self.turn(1,"paused")
        for i in range(1,4):
            self.conn.execute("INSERT INTO memory_events VALUES('u','career.target_cities',?,'append','[]',NULL)",(i,))
        self.assertFalse(maybe_snapshot(self.conn,"u","career.target_cities",3,["上海"],None,threshold=3))
        self.conn.execute("UPDATE runs SET status='failed'")
        self.assertTrue(maybe_snapshot(self.conn,"u","career.target_cities",3,["上海"],None,threshold=3))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM memory_events").fetchone()[0],3)
        self.assertEqual(self.conn.execute("SELECT through_seq FROM memory_snapshots").fetchone()[0],3)
