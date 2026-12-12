BEGIN IMMEDIATE;
CREATE TABLE upload_page_checkpoints (
    run_id TEXT NOT NULL REFERENCES artifacts(run_id) ON DELETE CASCADE,
    page INTEGER NOT NULL CHECK(page >= 0),
    total INTEGER NOT NULL CHECK(total BETWEEN 1 AND 200 AND page <= total),
    blocks TEXT NOT NULL,
    has_text INTEGER NOT NULL CHECK(has_text IN (0,1)),
    PRIMARY KEY(run_id,page)
);
PRAGMA user_version=10;
COMMIT;
