BEGIN IMMEDIATE;
CREATE TABLE resume_library (
  id TEXT PRIMARY KEY,
  active_version INTEGER NOT NULL,
  deleted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE resume_versions (
  resume_id TEXT NOT NULL REFERENCES resume_library(id),
  version INTEGER NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY(resume_id,version)
);
CREATE TABLE resume_chunks (
  resume_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  ordinal INTEGER NOT NULL,
  anchor INTEGER NOT NULL,
  content TEXT NOT NULL,
  PRIMARY KEY(resume_id,version,ordinal),
  FOREIGN KEY(resume_id,version) REFERENCES resume_versions(resume_id,version)
);
CREATE VIRTUAL TABLE resume_search USING fts5(resume_id UNINDEXED, content, tokenize='trigram');
PRAGMA user_version=3;
COMMIT;
