-- =============================================================================
-- 0082_support_file.sql - the support file, made from the page "Diagnosis" (#893)
-- =============================================================================
--   nettrades_support_file   one row: the order for the program of the server,
--                            and the file that it brought last
--     asked_*     who ordered one, when, and whether with the faults in the
--                 logs. Empty: nobody waits for one
--     failed      the server came for the last order and couldn't make the file
--     text, made_* the file, when it was made and who ordered it
--
-- Who ordered or deleted one is in nettrades_diagnosis_change. The file is
-- deleted after the days of the setting support.keep_days
-- (src/core/support_files.py).
--
-- Expand only (ADR-041): one new table.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_support_file (
    one        BOOLEAN     PRIMARY KEY DEFAULT true CHECK (one),
    asked_id   TEXT,
    asked_logs BOOLEAN     NOT NULL DEFAULT false,
    asked_by   TEXT,
    asked_at   TIMESTAMPTZ,
    failed     BOOLEAN     NOT NULL DEFAULT false,
    text       TEXT,
    made_by    TEXT,
    made_at    TIMESTAMPTZ,
    CHECK (num_nulls(asked_id, asked_by, asked_at) IN (0, 3)),
    CHECK (num_nulls(text, made_by, made_at) IN (0, 3))
);
INSERT INTO nettrades_support_file DEFAULT VALUES ON CONFLICT DO NOTHING;

ALTER TABLE nettrades_support_file ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_support_file FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_support_file;
CREATE POLICY application ON nettrades_support_file
    TO nettrades_app, nettrades_migrate USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_support_file FROM nettrades_workspace_scope;
