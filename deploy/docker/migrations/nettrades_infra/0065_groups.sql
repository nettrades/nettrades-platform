-- =============================================================================
-- 0065_groups.sql: groups for departments (#842, ADR-034)
-- =============================================================================
--   nettrades_group             a department or another group of people
--   nettrades_group_member      who is in it
--   nettrades_group_workspace   which workspaces it opens
--   nettrades_workspace_access  a view: who is in a workspace, by themselves or
--                               through a group. Whatever asks "may they?" reads
--                               this one. Who was put into a workspace directly
--                               stays in nettrades_workspace_membership
--
-- Rights add up: a group opens, and takes nothing away. A group makes somebody
-- a member of a workspace and never its administrator, and gives no role of the
-- organisation. Every change is in nettrades_tenancy_change.
--
-- Expand only (ADR-041): new tables, a view and a wider CHECK.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_group (
    group_id   TEXT PRIMARY KEY,
    tenant_id  TEXT NOT NULL REFERENCES nettrades_tenant (tenant_id),
    name       TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_group_name
    ON nettrades_group (lower(name) COLLATE "C");

CREATE TABLE IF NOT EXISTS nettrades_group_member (
    principal_id TEXT NOT NULL REFERENCES nettrades_principal (principal_id),
    group_id     TEXT NOT NULL REFERENCES nettrades_group (group_id) ON DELETE CASCADE,
    added_by     TEXT NOT NULL,
    added_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- The question of every request: which groups is this person in?
    PRIMARY KEY (principal_id, group_id)
);
CREATE INDEX IF NOT EXISTS nettrades_group_member_group
    ON nettrades_group_member (group_id, principal_id);

CREATE TABLE IF NOT EXISTS nettrades_group_workspace (
    group_id     TEXT NOT NULL REFERENCES nettrades_group (group_id) ON DELETE CASCADE,
    workspace_id TEXT NOT NULL REFERENCES nettrades_workspace (workspace_id),
    opened_by    TEXT NOT NULL,
    opened_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, workspace_id)
);
CREATE INDEX IF NOT EXISTS nettrades_group_workspace_workspace
    ON nettrades_group_workspace (workspace_id, group_id);

-- One row for each person and workspace. 'admin' sorts before 'member', so an
-- administrator who is in a group too stays one.
CREATE OR REPLACE VIEW nettrades_workspace_access WITH (security_invoker = true) AS
    SELECT workspace_id, principal_id, min(role) AS role
      FROM (SELECT workspace_id, principal_id, role
              FROM nettrades_workspace_membership
            UNION ALL
            SELECT w.workspace_id, m.principal_id, 'member'
              FROM nettrades_group_member m
              JOIN nettrades_group_workspace w USING (group_id)) every_way
     GROUP BY workspace_id, principal_id;

-- Limited to one workspace (Row-Level Security, 0007), a transaction sees that
-- workspace's groups only, and only who is in one of them. It changes nothing.
GRANT SELECT ON nettrades_group_member, nettrades_group_workspace, nettrades_workspace_access
    TO nettrades_workspace_scope;
ALTER TABLE nettrades_group_member ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_group_member FORCE ROW LEVEL SECURITY;
ALTER TABLE nettrades_group_workspace ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_group_workspace FORCE ROW LEVEL SECURITY;
-- The application reads and changes all of them.
DROP POLICY IF EXISTS application ON nettrades_group_member;
CREATE POLICY application ON nettrades_group_member
    TO nettrades_app, nettrades_migrate USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS application ON nettrades_group_workspace;
CREATE POLICY application ON nettrades_group_workspace
    TO nettrades_app, nettrades_migrate USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS workspace_scope ON nettrades_group_workspace;
CREATE POLICY workspace_scope ON nettrades_group_workspace
    FOR SELECT TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true));
DROP POLICY IF EXISTS workspace_scope ON nettrades_group_member;
CREATE POLICY workspace_scope ON nettrades_group_member
    FOR SELECT TO nettrades_workspace_scope
    USING (group_id IN (SELECT group_id FROM nettrades_group_workspace));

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
                      'invitation_link', 'erase_person', 'person_erased',
                      'create_group', 'rename_group', 'delete_group',
                      'join_group', 'leave_group', 'group_opens', 'group_closes'))
    NOT VALID;
ALTER TABLE nettrades_tenancy_change
    VALIDATE CONSTRAINT nettrades_tenancy_change_action_check;
