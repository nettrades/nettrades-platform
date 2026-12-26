-- =============================================================================
-- 0033_workspaces_page.sql - the administration of the workspaces (#272)
-- =============================================================================
-- For src/core/workspaces.py: renaming a workspace, bringing an archived one
-- back, and the list by name.
--
-- Expand only (ADR-041): an index and a wider CHECK.
-- =============================================================================

ALTER TABLE nettrades_tenancy_change
    DROP CONSTRAINT IF EXISTS nettrades_tenancy_change_action_check;
ALTER TABLE nettrades_tenancy_change
    ADD CONSTRAINT nettrades_tenancy_change_action_check
    CHECK (action IN ('create_tenant', 'create_workspace', 'archive_workspace',
                      'rename_workspace', 'restore_workspace',
                      'create_principal', 'link_identity', 'grant_role', 'remove_role',
                      'add_member', 'remove_member', 'disable_principal',
                      'enable_principal', 'first_password',
                      'create_invitation', 'revoke_invitation', 'accept_invitation'))
    NOT VALID;
ALTER TABLE nettrades_tenancy_change
    VALIDATE CONSTRAINT nettrades_tenancy_change_action_check;

CREATE INDEX IF NOT EXISTS nettrades_workspace_by_name
    ON nettrades_workspace (lower(name) COLLATE "C", workspace_id);
