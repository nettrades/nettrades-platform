-- =============================================================================
-- 0065_own_access.sql: business systems that are asked as each person (#844)
-- =============================================================================
--   nettrades_connection.asks_as  'one': with the credential of the connection,
--                                 as before; 'each': only with that of the
--                                 person who asks
--   nettrades_connection_access   who gave a credential of their own for which
--                                 connection. The credential is in the vault
--                                 under vault_name, a random name; never here
--
-- A row without its connection or its person is what is left to be forgotten:
-- the vault can't be changed within a transaction, so own_access.py removes
-- the credential there first, and the row after it.
--
-- Expand only (ADR-041): a column with a constant default, and a new table.
-- =============================================================================

ALTER TABLE nettrades_connection
    ADD COLUMN IF NOT EXISTS asks_as TEXT NOT NULL DEFAULT 'one';
-- NOT VALID: the rows that are there have the default, so nobody has to wait
-- while they are read.
ALTER TABLE nettrades_connection
    DROP CONSTRAINT IF EXISTS nettrades_connection_asks_as_check;
ALTER TABLE nettrades_connection
    ADD CONSTRAINT nettrades_connection_asks_as_check
    CHECK (asks_as IN ('one', 'each')) NOT VALID;

CREATE TABLE IF NOT EXISTS nettrades_connection_access (
    vault_name   TEXT        PRIMARY KEY CHECK (vault_name ~ '^own-[0-9a-f]{32}$'),
    connection   TEXT        REFERENCES nettrades_connection (name) ON DELETE SET NULL,
    principal_id TEXT        REFERENCES nettrades_principal (principal_id),
    endpoint     TEXT        NOT NULL,
    key_ends_on  DATE,
    connected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (principal_id, connection)
);
-- For the foreign key when a connection is removed, and for the daily reminder.
CREATE INDEX IF NOT EXISTS nettrades_connection_access_of
    ON nettrades_connection_access (connection);
CREATE INDEX IF NOT EXISTS nettrades_connection_access_ends
    ON nettrades_connection_access (key_ends_on) WHERE key_ends_on IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_connection_access_left
    ON nettrades_connection_access (vault_name)
    WHERE connection IS NULL OR principal_id IS NULL;

ALTER TABLE nettrades_connection_access ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_connection_access FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_connection_access;
CREATE POLICY application ON nettrades_connection_access
    TO nettrades_app, nettrades_migrate USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_connection_access FROM nettrades_workspace_scope;
