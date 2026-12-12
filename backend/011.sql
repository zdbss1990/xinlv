BEGIN IMMEDIATE;
CREATE TABLE memory_events (
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  preference_key TEXT NOT NULL,
  event_seq INTEGER NOT NULL CHECK(event_seq > 0),
  operation TEXT NOT NULL CHECK(operation IN ('set','append','remove','clear')),
  value_json TEXT CHECK(value_json IS NULL OR json_valid(value_json)),
  source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
  PRIMARY KEY(user_id,preference_key,event_seq)
);
-- Existing effective state is a baseline, not fabricated historical mutations.
INSERT INTO memory_events SELECT user_id,preference_key,last_event_seq,
  CASE WHEN value_json IS NULL THEN 'clear' ELSE 'set' END,value_json,source_message_id FROM user_preferences;
PRAGMA user_version=11;
COMMIT;
