BEGIN IMMEDIATE;
ALTER TABLE rewrite_runs ADD COLUMN effective_mode TEXT NOT NULL DEFAULT 'auto';
ALTER TABLE rewrite_runs ADD COLUMN jd_requested INTEGER NOT NULL DEFAULT 0;
ALTER TABLE rewrite_runs ADD COLUMN jd_action TEXT;
UPDATE rewrite_runs SET jd_requested=1
WHERE EXISTS (SELECT 1 FROM events e WHERE e.run_id=rewrite_runs.run_id
              AND json_extract(e.payload,'$.reason')='JD_REQUIRED');
UPDATE rewrite_runs SET jd_action=CASE
  WHEN EXISTS (SELECT 1 FROM runs r WHERE r.id=rewrite_runs.run_id AND r.status='cancelled') THEN 'cancel'
  WHEN jd IS NOT NULL THEN 'supply_jd'
END WHERE jd_requested=1;
PRAGMA user_version=7;
COMMIT;
