-- =============================================================================
-- 0065_assistant_checks.sql - a new version counts after its checks (#288)
-- =============================================================================
--   nettrades_assistant_version.counts
--                                whether this version was ever the one in use.
--                                A new one with checks isn't until all of them
--                                have passed (ADR-042, decision 5). Every
--                                version from before was in use.
--   nettrades_assistant_check    how the last run of each check went. The answer
--                                and what was wrong with it are encrypted. Only
--                                the owner sees them: the answer was made with
--                                the owner's rights.
--
-- src/core/assistants.py and assistant_checks.py do the work.
--
-- Expand only (ADR-041). A column with a constant default is added without
-- writing the table again.
-- =============================================================================

ALTER TABLE nettrades_assistant_version
    ADD COLUMN IF NOT EXISTS counts BOOLEAN NOT NULL DEFAULT true;

CREATE TABLE IF NOT EXISTS nettrades_assistant_check (
    assistant_id TEXT        NOT NULL,
    version      INTEGER     NOT NULL,
    number       INTEGER     NOT NULL CHECK (number >= 1),
    passed       BOOLEAN     NOT NULL,
    outcome      BYTEA       NOT NULL,
    checked_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (assistant_id, version, number),
    FOREIGN KEY (assistant_id, version)
        REFERENCES nettrades_assistant_version (assistant_id, version) ON DELETE CASCADE
);

ALTER TABLE nettrades_assistant_check ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_assistant_check FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_assistant_check;
CREATE POLICY application ON nettrades_assistant_check TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_assistant_check FROM nettrades_workspace_scope;

-- The rows of nettrades_assistant that count here are the ones that the person
-- has in this workspace (its own policy); of those, only their own.
DROP POLICY IF EXISTS person_scope ON nettrades_assistant_check;
CREATE POLICY person_scope ON nettrades_assistant_check TO nettrades_workspace_scope
    USING (EXISTS (SELECT 1 FROM nettrades_assistant a
                    WHERE a.assistant_id = nettrades_assistant_check.assistant_id
                      AND a.owner = current_setting('nettrades.principal_id', true)));
GRANT SELECT, INSERT, UPDATE ON nettrades_assistant_check TO nettrades_workspace_scope;
GRANT UPDATE (counts) ON nettrades_assistant_version TO nettrades_workspace_scope;
