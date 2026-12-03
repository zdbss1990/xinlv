BEGIN IMMEDIATE;
ALTER TABLE rewrite_runs ADD COLUMN shortcut_ids TEXT NOT NULL DEFAULT '[]';
ALTER TABLE rewrite_runs ADD COLUMN prompt_template_version INTEGER NOT NULL DEFAULT 1;
PRAGMA user_version=5;
COMMIT;
