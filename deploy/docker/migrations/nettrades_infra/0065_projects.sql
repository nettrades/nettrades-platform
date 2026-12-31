-- =============================================================================
-- 0065_projects.sql - projects inside a workspace (#281)
-- =============================================================================
--   nettrades_project          one row for each. sealed has its name, what it is
--                              about and its instructions, encrypted. A deleted
--                              one keeps its row, without them.
--   nettrades_project_member   who is in it, and who manages it. Whoever leaves
--                              the workspace leaves its projects in the same
--                              moment (ON DELETE CASCADE).
--   nettrades_project_change   who did what, never what is in a project.
--
--   project_id of nettrades_file, nettrades_document, nettrades_document_part
--   and nettrades_document_vector
--                              the project that a file belongs to. NULL: it is
--                              the workspace's. It never changes.
--   project_id of nettrades_conversation
--                              the project that a person's chat is in.
--
-- WHO SEES A FILE OF A PROJECT. The role nettrades_workspace_scope sees it only
-- when nettrades.principal_id names one of its members. Without a person, such
-- as for a service, it sees the files of the workspace and no others. An older
-- version of the Coordinator names no person, so it doesn't show them either.
--
-- src/core/projects.py does the work.
--
-- Expand only (ADR-041): new tables, new columns that can be NULL, and one more
-- part of the view. The row rules of files and documents get one more condition.
-- It changes nothing for the files that are there, because none has a project.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_project (
    project_id   TEXT        PRIMARY KEY CHECK (project_id ~ '^prj_[0-9A-HJKMNP-TV-Z]{26}$'),
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    -- What encrypts sealed.
    key_id       TEXT        NOT NULL REFERENCES nettrades_file_key (key_id),
    sealed       BYTEA,
    -- Goes up with each change, so that nobody overwrites what they haven't seen.
    version      INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_by   TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at   TIMESTAMPTZ,
    UNIQUE (workspace_id, project_id),
    CHECK ((deleted_at IS NULL) = (sealed IS NOT NULL))
);
-- A workspace's projects, to find those that nobody manages.
CREATE INDEX IF NOT EXISTS nettrades_project_workspace
    ON nettrades_project (workspace_id, project_id DESC) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_project_member (
    project_id   TEXT        NOT NULL,
    workspace_id TEXT        NOT NULL,
    principal_id TEXT        NOT NULL,
    role         TEXT        NOT NULL CHECK (role IN ('manager', 'member')),
    added_by     TEXT        NOT NULL,
    added_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, principal_id),
    FOREIGN KEY (workspace_id, project_id)
        REFERENCES nettrades_project (workspace_id, project_id) ON DELETE CASCADE,
    FOREIGN KEY (workspace_id, principal_id)
        REFERENCES nettrades_workspace_membership (workspace_id, principal_id) ON DELETE CASCADE
);
-- The projects of a person, the newest first; also for the CASCADE above.
CREATE INDEX IF NOT EXISTS nettrades_project_member_person
    ON nettrades_project_member (workspace_id, principal_id, project_id DESC);

CREATE TABLE IF NOT EXISTS nettrades_project_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL CHECK (action ~ '^[a-z][a-z_]{1,30}$'),
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_project_change_at
    ON nettrades_project_change (changed_at DESC);

ALTER TABLE nettrades_file
    ADD COLUMN IF NOT EXISTS project_id TEXT REFERENCES nettrades_project (project_id);
ALTER TABLE nettrades_document ADD COLUMN IF NOT EXISTS project_id TEXT;
ALTER TABLE nettrades_document_part ADD COLUMN IF NOT EXISTS project_id TEXT;
ALTER TABLE nettrades_document_vector ADD COLUMN IF NOT EXISTS project_id TEXT;
ALTER TABLE nettrades_conversation ADD COLUMN IF NOT EXISTS project_id TEXT;

-- The lists: of the workspace's own files, and of those of a project.
CREATE INDEX IF NOT EXISTS nettrades_file_no_project
    ON nettrades_file (workspace_id, file_id DESC) WHERE state = 'ready' AND project_id IS NULL;
CREATE INDEX IF NOT EXISTS nettrades_file_project
    ON nettrades_file (project_id, file_id DESC) WHERE project_id IS NOT NULL;
-- A person's chats in one project, the last one first.
CREATE INDEX IF NOT EXISTS nettrades_conversation_project
    ON nettrades_conversation (principal_id, project_id, changed_at DESC, conversation_id DESC)
    WHERE deleted_at IS NULL AND project_id IS NOT NULL;

-- -----------------------------------------------------------------------------
-- Who sees what
-- -----------------------------------------------------------------------------
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_project', 'nettrades_project_member',
                             'nettrades_project_change'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;

-- A person sees their own memberships, and through them their projects. Lists of
-- the other members, and every change, are for the application's own role, which
-- projects.py uses after it has checked that the person may.
DROP POLICY IF EXISTS person_scope ON nettrades_project_member;
CREATE POLICY person_scope ON nettrades_project_member TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true)
           AND principal_id = current_setting('nettrades.principal_id', true));
DROP POLICY IF EXISTS person_scope ON nettrades_project;
CREATE POLICY person_scope ON nettrades_project TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true)
           AND project_id IN (SELECT m.project_id FROM nettrades_project_member m));
GRANT SELECT ON nettrades_project, nettrades_project_member TO nettrades_workspace_scope;

-- The files of the workspace as before, and those of the person's projects.
DO $$
DECLARE
    t TEXT;
    rule CONSTANT TEXT := 'workspace_id = current_setting(''nettrades.workspace_id'', true)'
        ' AND (project_id IS NULL'
        ' OR project_id IN (SELECT m.project_id FROM nettrades_project_member m))';
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_file', 'nettrades_document',
                             'nettrades_document_part', 'nettrades_document_vector'] LOOP
        EXECUTE format('DROP POLICY IF EXISTS workspace_scope ON %I', t);
        EXECUTE format('CREATE POLICY workspace_scope ON %I TO nettrades_workspace_scope'
                       ' USING (%s) WITH CHECK (%s)', t, rule, rule);
    END LOOP;
END
$$;

CREATE OR REPLACE VIEW nettrades_audit WITH (security_invoker = true) AS
    SELECT 'operational_mode'::text AS domain, lpad(id::text, 19, '0') AS entry,
           'change'::text AS action, 'organisation'::text AS target,
           jsonb_build_object('previous', previous_mode, 'now', mode) AS detail,
           changed_by, changed_at, id
      FROM nettrades_operational_mode_change
    UNION ALL
    SELECT 'node_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at, id
      FROM nettrades_node_policy_change
    UNION ALL
    SELECT 'router_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at, id
      FROM nettrades_router_policy_change
    UNION ALL
    SELECT 'model_rule', lpad(id::text, 19, '0'),
           CASE WHEN rule IS NULL THEN 'remove' ELSE 'change' END,
           coalesce(workspace_id, 'organisation'),
           jsonb_build_object('previous', previous, 'now', rule),
           changed_by, changed_at, id
      FROM nettrades_model_rule_change
    UNION ALL
    SELECT 'inference_provider', lpad(id::text, 19, '0'), action, provider, detail,
           changed_by, changed_at, id
      FROM nettrades_inference_provider_change
    UNION ALL
    SELECT 'tenancy', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_tenancy_change
    UNION ALL
    SELECT 'rpc_cluster', lpad(id::text, 19, '0'), action, cluster_id::text, detail,
           changed_by, changed_at, id
      FROM nettrades_rpc_cluster_change
    UNION ALL
    SELECT 'application_key', lpad(id::text, 19, '0'), action, key_id, detail,
           changed_by, changed_at, id
      FROM nettrades_application_key_change
    UNION ALL
    SELECT 'wireguard', lpad(id::text, 19, '0'), action, peer_id, detail,
           changed_by, changed_at, id
      FROM nettrades_wireguard_change
    UNION ALL
    SELECT 'job', lpad(id::text, 19, '0'), 'change', name, detail,
           changed_by, changed_at, id
      FROM nettrades_job_change
    UNION ALL
    SELECT 'key_files', lpad(id::text, 19, '0'), event, 'key files',
           jsonb_strip_nulls(jsonb_build_object(
               'happened_at', happened_at, 'kit_sha256', kit_sha256)),
           'system', recorded_at, id
      FROM nettrades_key_file_event
    UNION ALL
    SELECT 'node', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_node_change
    UNION ALL
    SELECT 'setting', lpad(id::text, 19, '0'), 'change', key,
           jsonb_build_object('previous', previous, 'now', value),
           changed_by, changed_at, id
      FROM nettrades_setting_change
    UNION ALL
    SELECT 'file', lpad(id::text, 19, '0'), action, file_id, detail,
           changed_by, changed_at, id
      FROM nettrades_file_change
    UNION ALL
    SELECT 'review', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_review_change
    UNION ALL
    SELECT 'first_page', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', now),
           changed_by, changed_at, id
      FROM nettrades_first_page_change
    UNION ALL
    SELECT 'fairness', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_fairness_change
    UNION ALL
    SELECT 'connection', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_connection_change
    UNION ALL
    SELECT 'update', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_update_change
    UNION ALL
    SELECT 'conversation', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_conversation_change
    UNION ALL
    SELECT 'audit', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_audit_change
    UNION ALL
    SELECT 'backup', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_backup_change
    UNION ALL
    SELECT 'model', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_model_store_change
    UNION ALL
    SELECT 'service', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_service_desk_change
    UNION ALL
    SELECT 'assistant', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_assistant_change
    UNION ALL
    SELECT 'project', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_project_change;

DROP TRIGGER IF EXISTS nettrades_audit_waits ON nettrades_project_change;
CREATE TRIGGER nettrades_audit_waits AFTER INSERT ON nettrades_project_change
    FOR EACH ROW EXECUTE FUNCTION nettrades_audit_waits('project');
