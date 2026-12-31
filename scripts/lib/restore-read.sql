-- =============================================================================
-- FILE: scripts/lib/restore-read.sql
-- PURPOSE:
--   Before restore.sh replaces the database: what people decided since the
--   backup was made, and what has to count after the restore too (#622).
--   restore-write.sql puts it into the restored database. One line of JSON for
--   each row: {"kind": ..., "row": {...}}.
--
--   Needs the psql variable `since`, a time. Changes nothing. A table that the
--   database doesn't have is left out: an older version made it.
--
-- SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
-- =============================================================================
\set ON_ERROR_STOP on
\set QUIET on
SET client_min_messages = warning;
SET search_path = public, pg_temp;

CREATE FUNCTION pg_temp.decided(since TIMESTAMPTZ) RETURNS SETOF JSONB
    LANGUAGE plpgsql AS $$
DECLARE q RECORD;
BEGIN
    FOR q IN SELECT * FROM (VALUES
        -- Whose database it is: the restored one must belong to the same.
        ('tenant', 'nettrades_tenant',
         'SELECT to_jsonb(t) FROM nettrades_tenant t'),
        ('mode', 'nettrades_operational_mode',
         'SELECT to_jsonb(t) FROM nettrades_operational_mode t'),
        -- Keeping conversations.
        ('rules', 'nettrades_conversation_rules',
         'SELECT to_jsonb(t) FROM nettrades_conversation_rules t WHERE changed_at >= $1 ORDER BY version'),
        ('hold', 'nettrades_conversation_hold',
         'SELECT to_jsonb(t) FROM nettrades_conversation_hold t'),
        ('access', 'nettrades_conversation_access',
         'SELECT to_jsonb(t) FROM nettrades_conversation_access t WHERE ends_at >= $1'),
        ('record', 'nettrades_conversation_change',
         'SELECT to_jsonb(t) FROM nettrades_conversation_change t WHERE changed_at >= $1'),
        -- Closed, revoked and removed.
        ('person', 'nettrades_principal',
         'SELECT to_jsonb(t) FROM nettrades_principal t WHERE disabled_at >= $1'),
        ('key', 'nettrades_application_key',
         'SELECT to_jsonb(t) FROM nettrades_application_key t WHERE revoked_at >= $1'),
        ('invitation', 'nettrades_invitation',
         'SELECT to_jsonb(i) || jsonb_build_object(''revoked_at'', coalesce(i.revoked_at, p.disabled_at),'
         ' ''revoked_by'', coalesce(i.revoked_by, p.disabled_by, ''restore''))'
         ' FROM nettrades_invitation i LEFT JOIN nettrades_principal p ON p.principal_id = i.accepted_by'
         ' WHERE coalesce(i.revoked_at, p.disabled_at) >= $1'),
        ('node_token', 'nettrades_node_enrolment_token',
         'SELECT to_jsonb(t) FROM nettrades_node_enrolment_token t WHERE used_at >= $1 OR revoked_at >= $1'),
        ('node', 'nettrades_node_credential',
         'SELECT to_jsonb(t) FROM nettrades_node_credential t WHERE created_at >= $1 OR revoked_at >= $1'),
        ('peer', 'nettrades_wireguard_peer',
         'SELECT to_jsonb(t) FROM nettrades_wireguard_peer t WHERE revoked_at >= $1'),
        ('role', 'nettrades_tenancy_change',
         'SELECT DISTINCT jsonb_build_object(''principal_id'', c.target, ''role'', c.detail->>''role'')'
         ' FROM nettrades_tenancy_change c WHERE c.action = ''remove_role'' AND c.changed_at >= $1'
         ' AND NOT EXISTS (SELECT 1 FROM nettrades_tenant_role r'
         ' WHERE r.principal_id = c.target AND r.role = c.detail->>''role'')'),
        ('erasure', 'nettrades_erasure',
         'SELECT to_jsonb(t) FROM nettrades_erasure t'),
        -- role null: not a member any more.
        ('member', 'nettrades_tenancy_change',
         'SELECT DISTINCT jsonb_build_object(''principal_id'', c.target,'
         ' ''workspace_id'', c.detail->>''workspace_id'', ''role'', m.role)'
         ' FROM nettrades_tenancy_change c LEFT JOIN nettrades_workspace_membership m'
         ' ON m.principal_id = c.target AND m.workspace_id = c.detail->>''workspace_id'''
         ' WHERE c.action IN (''add_member'', ''remove_member'') AND c.changed_at >= $1'),
        -- Groups that are gone, who left one, and what one doesn't open any more.
        ('group', 'nettrades_group',
         'SELECT jsonb_build_object(''group_id'', c.target) FROM nettrades_tenancy_change c'
         ' WHERE c.action = ''delete_group'' AND c.changed_at >= $1'),
        ('group_member', 'nettrades_group_member',
         'SELECT DISTINCT jsonb_build_object(''principal_id'', c.target, ''group_id'', c.detail->>''group_id'')'
         ' FROM nettrades_tenancy_change c WHERE c.action = ''leave_group'' AND c.changed_at >= $1'
         ' AND NOT EXISTS (SELECT 1 FROM nettrades_group_member m'
         ' WHERE m.principal_id = c.target AND m.group_id = c.detail->>''group_id'')'),
        ('group_workspace', 'nettrades_group_workspace',
         'SELECT DISTINCT jsonb_build_object(''group_id'', c.target, ''workspace_id'', c.detail->>''workspace_id'')'
         ' FROM nettrades_tenancy_change c WHERE c.action = ''group_closes'' AND c.changed_at >= $1'
         ' AND NOT EXISTS (SELECT 1 FROM nettrades_group_workspace w'
         ' WHERE w.group_id = c.target AND w.workspace_id = c.detail->>''workspace_id'')'),
        -- Projects that were deleted, and the people who were taken out of one
        -- (role null) or got another role in it.
        ('project', 'nettrades_project_change',
         'SELECT DISTINCT jsonb_build_object(''project_id'', target)'
         ' FROM nettrades_project_change WHERE action = ''delete'' AND changed_at >= $1'),
        ('project_member', 'nettrades_project_change',
         'SELECT DISTINCT jsonb_build_object(''project_id'', c.target,'
         ' ''principal_id'', c.detail->>''principal_id'', ''role'', m.role)'
         ' FROM nettrades_project_change c LEFT JOIN nettrades_project_member m'
         ' ON m.project_id = c.target AND m.principal_id = c.detail->>''principal_id'''
         ' WHERE c.action IN (''put_member'', ''remove_member'') AND c.changed_at >= $1')
    ) AS v (kind, needs, query)
    LOOP
        CONTINUE WHEN to_regclass('public.' || q.needs) IS NULL;
        RETURN QUERY EXECUTE
            'SELECT jsonb_build_object(''kind'', $2, ''row'', r) FROM (' || q.query || ') x (r)'
            USING since, q.kind;
    END LOOP;
END
$$;

COPY (SELECT line FROM pg_temp.decided(:'since') AS d (line)) TO STDOUT;
