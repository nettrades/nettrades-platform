-- =============================================================================
-- 0062_invitation_link.sql: an invitation that is used with a link (#638, ADR-034)
-- =============================================================================
-- Somebody who signs in with the organisation's own accounts gets a personal
-- link instead of a first password. The link names the invitation, so the
-- e-mail address of that sign-in decides nothing.
--
--   link_hash  the SHA-256 of the secret in the link; the secret is nowhere.
--              NULL: the invitation is found by the verified address, as before
--
-- Expand only (ADR-041): a column, an index and a wider CHECK.
-- =============================================================================

ALTER TABLE nettrades_invitation
    ADD COLUMN IF NOT EXISTS link_hash TEXT CHECK (link_hash ~ '^[0-9a-f]{64}$');

CREATE UNIQUE INDEX IF NOT EXISTS nettrades_invitation_link_hash
    ON nettrades_invitation (link_hash)
    WHERE link_hash IS NOT NULL;

ALTER TABLE nettrades_tenancy_change
    DROP CONSTRAINT IF EXISTS nettrades_tenancy_change_action_check;
ALTER TABLE nettrades_tenancy_change
    ADD CONSTRAINT nettrades_tenancy_change_action_check
    CHECK (action IN ('create_tenant', 'create_workspace', 'archive_workspace',
                      'rename_workspace', 'restore_workspace', 'workspace_memory',
                      'create_principal', 'link_identity', 'grant_role', 'remove_role',
                      'add_member', 'remove_member', 'disable_principal',
                      'enable_principal', 'first_password',
                      'create_invitation', 'revoke_invitation', 'accept_invitation',
                      'invitation_link', 'erase_person', 'person_erased'))
    NOT VALID;
ALTER TABLE nettrades_tenancy_change
    VALIDATE CONSTRAINT nettrades_tenancy_change_action_check;
