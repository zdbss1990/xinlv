BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS message_files (
  message_id TEXT PRIMARY KEY REFERENCES messages(id),
  source_id TEXT NOT NULL REFERENCES artifacts(run_id),
  filename TEXT NOT NULL
);
INSERT OR IGNORE INTO message_files(message_id, source_id, filename)
SELECT m.id, a.run_id, source.name
FROM messages m
JOIN nodes n ON n.run_id=m.run_id
JOIN artifacts a ON a.run_id=json_extract(CASE WHEN json_valid(n.input_ref) THEN n.input_ref ELSE '{}' END, '$.attachment_id')
JOIN runs source ON source.id=a.run_id AND source.session_id=m.session_id
WHERE m.role='user' AND json_valid(n.input_ref);
PRAGMA user_version=6;
COMMIT;
