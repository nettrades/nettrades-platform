-- =============================================================================
-- 0043_erasure.sql - deleting what the platform knows about a person (#622)
-- =============================================================================
--   nettrades_erasure  a person whose data an administrator had deleted. It is
--                      finished when nothing is left that a rule or a hold
--                      keeps. The row itself has no name, only the ID.
--
-- src/core/identity/erasure.py makes and reads it.
--
-- Expand only (ADR-041): a new table and a wider CHECK.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_erasure (
    principal_id TEXT        PRIMARY KEY REFERENCES nettrades_principal (principal_id),
    -- The day the person asked: the time to answer runs from it.
    received_on  DATE        NOT NULL,
    started_by   TEXT        NOT NULL,
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- How many of each kind are gone.
    deleted      JSONB       NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(deleted) = 'object'),
    finished_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS nettrades_erasure_open
    ON nettrades_erasure (started_at) WHERE finished_at IS NULL;

ALTER TABLE nettrades_erasure ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_erasure FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_erasure;
CREATE POLICY application ON nettrades_erasure TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_erasure FROM nettrades_workspace_scope;

ALTER TABLE nettrades_tenancy_change
    DROP CONSTRAINT IF EXISTS nettrades_tenancy_change_action_check;
ALTER TABLE nettrades_tenancy_change
    ADD CONSTRAINT nettrades_tenancy_change_action_check
    CHECK (action IN ('create_tenant', 'create_workspace', 'archive_workspace',
                      'rename_workspace', 'restore_workspace',
                      'create_principal', 'link_identity', 'grant_role', 'remove_role',
                      'add_member', 'remove_member', 'disable_principal',
                      'enable_principal', 'first_password',
                      'create_invitation', 'revoke_invitation', 'accept_invitation',
                      'erase_person', 'person_erased'))
    NOT VALID;
ALTER TABLE nettrades_tenancy_change
    VALIDATE CONSTRAINT nettrades_tenancy_change_action_check;
