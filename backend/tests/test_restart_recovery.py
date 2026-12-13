import os
import json
import tempfile
import unittest
from unittest.mock import patch
from account_fixtures import TestClient
import app

class RestartRecoveryTest(unittest.TestCase):
    def test_existing_checkpoint_recovers_current_generation_and_restarts_twice(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(app,"DATABASE",os.path.join(directory,"restart.sqlite")):
            with TestClient(app.app):
                with app.db() as conn:
                    conn.execute("INSERT INTO sessions(id,created,owner_user_id) VALUES('s',0,'fixture-user')")
                    for generation in (1,3):
                        run=f"r{generation}"
                        conn.execute("INSERT INTO runs(id,session_id,trace_id,name,status,generation,reason) VALUES(?,?,?,'resume_section_rewrite','running',?,'MODEL_REQUESTED')",(run,"s",run,generation))
                        conn.execute("INSERT INTO checkpoints VALUES(?,?,'generate_candidate')",(run,generation))
            for _ in range(2):
                with TestClient(app.app):
                    with app.db() as conn:
                        for generation in (1,3):
                            run=f"r{generation}"
                            self.assertEqual(tuple(conn.execute("SELECT status,generation,reason FROM runs WHERE id=?",(run,)).fetchone()),("failed",generation,"WORKER_RESTART"))
                            self.assertEqual(conn.execute("SELECT node FROM checkpoints WHERE run_id=? AND generation=?",(run,generation)).fetchone()[0],"failed")
                            self.assertEqual(conn.execute("SELECT COUNT(*) FROM checkpoints WHERE run_id=?",(run,)).fetchone()[0],1)
                            self.assertEqual(conn.execute("SELECT COUNT(*) FROM messages WHERE run_id=?",(run,)).fetchone()[0],1)
                            event=json.loads(conn.execute("SELECT payload FROM events WHERE run_id=?",(run,)).fetchone()[0])
                            self.assertEqual(event["generation"],generation)
