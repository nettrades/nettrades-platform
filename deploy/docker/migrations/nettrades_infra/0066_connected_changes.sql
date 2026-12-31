-- =============================================================================
-- 0066_connected_changes.sql: changes in business systems that a person
--                             approves, one by one (#293, ADR-049)
-- =============================================================================
--   nettrades_connected_change  a change that a model proposed to a person: in
--                               which system, and what became of it. What
--                               exactly was proposed, with the values before
--                               and after as the person saw them, is encrypted.
--
--   waiting -> refused                 the person said no
--           -> (until is over)         nobody answered, which is a no
--           -> doing -> done
--                    -> failed         nothing was changed
--                    -> unknown        it was sent and no answer came back
--
-- Only one request can take a row from waiting to doing, so a change is made
-- once at most. src/core/connected_changes.py does the work. Who approved
-- which change is in nettrades_connection_change as well, which stays.
--
-- Expand only (ADR-041): a new table.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_connected_change (
    change_id    TEXT        PRIMARY KEY
                             CHECK (change_id ~ '^chg_[0-9A-HJKMNP-TV-Z]{26}$'),
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    -- Its name; the connection can be gone by now.
    connection   TEXT        NOT NULL,
    capability   TEXT        NOT NULL,
    key_id       TEXT        NOT NULL REFERENCES nettrades_file_key (key_id),
    sealed       BYTEA       NOT NULL,
    state        TEXT        NOT NULL DEFAULT 'waiting'
                             CHECK (state IN ('waiting', 'refused', 'doing', 'done',
                                              'failed', 'unknown')),
    -- Why it failed, in words for the person.
    said         TEXT        NOT NULL DEFAULT '',
    -- The ID of the record in that system.
    record       TEXT,
    asked_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    until        TIMESTAMPTZ NOT NULL,
    decided_at   TIMESTAMPTZ,
    ended_at     TIMESTAMPTZ
);
-- A person's own, the newest first.
CREATE INDEX IF NOT EXISTS nettrades_connected_change_of
    ON nettrades_connected_change (principal_id, change_id DESC);
-- How many of a person are waiting, at each new one.
CREATE INDEX IF NOT EXISTS nettrades_connected_change_waiting
    ON nettrades_connected_change (principal_id, until) WHERE state = 'waiting';
-- What a stopped server left, and what is old enough to go.
CREATE INDEX IF NOT EXISTS nettrades_connected_change_doing
    ON nettrades_connected_change (decided_at) WHERE state = 'doing';
CREATE INDEX IF NOT EXISTS nettrades_connected_change_old
    ON nettrades_connected_change (asked_at);

ALTER TABLE nettrades_connected_change ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_connected_change FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_connected_change;
CREATE POLICY application ON nettrades_connected_change
    TO nettrades_app, nettrades_migrate USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_connected_change FROM nettrades_workspace_scope;
-- A person sees and decides only what was proposed to them.
DROP POLICY IF EXISTS person_scope ON nettrades_connected_change;
CREATE POLICY person_scope ON nettrades_connected_change TO nettrades_workspace_scope
    USING (principal_id = current_setting('nettrades.principal_id', true))
    WITH CHECK (principal_id = current_setting('nettrades.principal_id', true));
GRANT SELECT, INSERT, UPDATE ON nettrades_connected_change
    TO nettrades_workspace_scope;
