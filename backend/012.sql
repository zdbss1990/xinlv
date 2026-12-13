BEGIN IMMEDIATE;
ALTER TABLE messages ADD COLUMN sequence_no INTEGER;
ALTER TABLE messages ADD COLUMN created_at INTEGER;
UPDATE messages SET sequence_no=rowid;
CREATE UNIQUE INDEX messages_session_sequence ON messages(session_id,sequence_no);
CREATE INDEX messages_run_sequence ON messages(run_id,sequence_no);
CREATE TRIGGER messages_assign_sequence AFTER INSERT ON messages
WHEN NEW.sequence_no IS NULL
BEGIN
  UPDATE messages SET sequence_no=COALESCE((SELECT MAX(sequence_no) FROM messages WHERE session_id=NEW.session_id),0)+1,
    created_at=unixepoch() WHERE id=NEW.id;
END;
CREATE TABLE conversation_summaries (
 session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
 through_seq INTEGER NOT NULL CHECK(through_seq>0),
 revision INTEGER NOT NULL CHECK(revision>0),
 body TEXT NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX memory_events_latest_reset ON memory_events(user_id,preference_key,event_seq) WHERE operation IN ('set','clear');
CREATE TABLE memory_snapshots (
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 preference_key TEXT NOT NULL,
 through_seq INTEGER NOT NULL CHECK(through_seq>0),
 value_json TEXT CHECK(value_json IS NULL OR json_valid(value_json)),
 source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
 PRIMARY KEY(user_id,preference_key)
);
PRAGMA user_version=12;
COMMIT;
