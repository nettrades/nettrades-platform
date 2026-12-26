-- =============================================================================
-- 0032_people_page.sql - the administration of the people (#272)
-- =============================================================================
-- For src/core/routes/people.py: the list of people with their roles and their
-- last sign-in, closing an account and opening it again, and new first
-- passwords. The records say that a password was made, never which.
--
-- Expand only (ADR-041): indexes and a wider CHECK.
-- =============================================================================

ALTER TABLE nettrades_tenancy_change
    DROP CONSTRAINT IF EXISTS nettrades_tenancy_change_action_check;
ALTER TABLE nettrades_tenancy_change
    ADD CONSTRAINT nettrades_tenancy_change_action_check
    CHECK (action IN ('create_tenant', 'create_workspace', 'archive_workspace',
                      'create_principal', 'link_identity', 'grant_role', 'remove_role',
                      'add_member', 'remove_member', 'disable_principal',
                      'enable_principal', 'first_password',
                      'create_invitation', 'revoke_invitation', 'accept_invitation'))
    NOT VALID;
ALTER TABLE nettrades_tenancy_change
    VALIDATE CONSTRAINT nettrades_tenancy_change_action_check;

-- Who holds a role, without reading everybody.
CREATE INDEX IF NOT EXISTS nettrades_tenant_role_by_role
    ON nettrades_tenant_role (role, principal_id);
-- A person's last sign-in.
CREATE INDEX IF NOT EXISTS nettrades_signin_event_principal
    ON nettrades_signin_event (principal_id, occurred_at DESC)
    WHERE principal_id IS NOT NULL;
-- Open invitations, newest first.
CREATE INDEX IF NOT EXISTS nettrades_invitation_open_newest
    ON nettrades_invitation (created_at DESC, invitation_id DESC)
    WHERE accepted_at IS NULL AND revoked_at IS NULL;
