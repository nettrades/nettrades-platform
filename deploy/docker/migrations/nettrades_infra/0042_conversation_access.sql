-- =============================================================================
-- 0042_conversation_access.sql - reading other people's conversations (#622)
-- =============================================================================
--   nettrades_conversation_access  the right of one person to read the
--                                  conversations of some people or workspaces,
--                                  for a reason and until a time. It is never
--                                  changed, only ended sooner.
--
-- src/core/conversation_access.py makes and reads it, and says what it means.
-- Who gave, ended or used one is in nettrades_conversation_change (0040).
--
-- Expand only (ADR-041): a new table.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_conversation_access (
    access_id    TEXT        PRIMARY KEY CHECK (access_id ~ '^acs_[0-9A-HJKMNP-TV-Z]{26}$'),
    reader       TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    reason       TEXT        NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 2000),
    people       TEXT[]      NOT NULL DEFAULT '{}',
    workspaces   TEXT[]      NOT NULL DEFAULT '{}',
    first_day    DATE,
    last_day     DATE,
    -- Whether the reader may also take a copy.
    may_download BOOLEAN     NOT NULL DEFAULT false,
    given_by     TEXT        NOT NULL,
    given_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ends_at      TIMESTAMPTZ NOT NULL,
    ended_by     TEXT,
    CHECK (last_day >= first_day),
    CHECK (people <> '{}' OR workspaces <> '{}'),
    CHECK (ends_at <= given_at + interval '91 days')
);
CREATE INDEX IF NOT EXISTS nettrades_conversation_access_reader
    ON nettrades_conversation_access (reader, ends_at);

ALTER TABLE nettrades_conversation_access ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_conversation_access FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_conversation_access;
CREATE POLICY application ON nettrades_conversation_access TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_conversation_access FROM nettrades_workspace_scope;
