BEGIN IMMEDIATE;
CREATE TABLE rewrite_runs (
  run_id TEXT PRIMARY KEY REFERENCES runs(id),
  source_id TEXT NOT NULL REFERENCES artifacts(run_id),
  section_id TEXT NOT NULL,
  section_title TEXT NOT NULL,
  base_version INTEGER NOT NULL,
  section_hash TEXT NOT NULL,
  instruction TEXT NOT NULL,
  jd TEXT,
  parent_suggestion TEXT
);
CREATE TABLE rewrite_suggestions (
  id TEXT PRIMARY KEY REFERENCES rewrite_runs(run_id),
  message_id TEXT NOT NULL UNIQUE REFERENCES messages(id),
  before_text TEXT NOT NULL,
  proposed TEXT NOT NULL,
  state TEXT NOT NULL,
  applied_version INTEGER
);
CREATE TABLE rewrite_documents (
  source_id TEXT PRIMARY KEY REFERENCES artifacts(run_id),
  resume_id TEXT NOT NULL UNIQUE REFERENCES resume_library(id)
);
CREATE TABLE rewrite_versions (
  source_id TEXT NOT NULL REFERENCES rewrite_documents(source_id),
  version INTEGER NOT NULL,
  sections TEXT NOT NULL,
  PRIMARY KEY(source_id,version)
);
PRAGMA user_version=4;
COMMIT;
