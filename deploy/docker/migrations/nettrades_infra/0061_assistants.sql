-- =============================================================================
-- 0061_assistants.sql - assistants that people build without code (#288)
-- =============================================================================
--   nettrades_assistant          one row for each: whose it is, in which
--                                workspace, who may use it, and which version
--                                counts.
--   nettrades_assistant_version  what it is, encrypted. card has its name and
--                                what a list shows, definition the rest. A
--                                version is never changed; a change is a new one.
--   nettrades_assistant_change   who made, changed or deleted which, never what
--                                is in it.
--
--   nettrades_inference_request.assistant_id, assistant_version
--                                the assistant that a question was put to.
--
-- src/core/assistants.py does the work (ADR-042). Row-Level Security shows the
-- role nettrades_workspace_scope the ones that a person has in a workspace:
-- their own, and those that are shared there.
--
-- Expand only (ADR-041): new tables, new columns, one more part of the view.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_assistant (
    assistant_id TEXT        PRIMARY KEY CHECK (assistant_id ~ '^ast_[0-9A-HJKMNP-TV-Z]{26}$'),
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    owner        TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    shared       TEXT        NOT NULL DEFAULT 'private' CHECK (shared IN ('private', 'workspace')),
    version      INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- A page of the shared ones, and one's own.
CREATE INDEX IF NOT EXISTS nettrades_assistant_shared
    ON nettrades_assistant (workspace_id, assistant_id DESC) WHERE shared = 'workspace';
CREATE INDEX IF NOT EXISTS nettrades_assistant_owner
    ON nettrades_assistant (owner, workspace_id, assistant_id DESC);

CREATE TABLE IF NOT EXISTS nettrades_assistant_version (
    assistant_id TEXT        NOT NULL REFERENCES nettrades_assistant (assistant_id) ON DELETE CASCADE,
    version      INTEGER     NOT NULL CHECK (version >= 1),
    key_id       TEXT        NOT NULL REFERENCES nettrades_file_key (key_id),
    card         BYTEA       NOT NULL,
    definition   BYTEA       NOT NULL,
    made_by      TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    made_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (assistant_id, version)
);

CREATE TABLE IF NOT EXISTS nettrades_assistant_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL,
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}',
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_assistant_change_at
    ON nettrades_assistant_change (changed_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_assistant', 'nettrades_assistant_version',
                             'nettrades_assistant_change'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;

DROP POLICY IF EXISTS person_scope ON nettrades_assistant;
CREATE POLICY person_scope ON nettrades_assistant TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true)
           AND (shared = 'workspace' OR owner = current_setting('nettrades.principal_id', true)))
    WITH CHECK (workspace_id = current_setting('nettrades.workspace_id', true));
-- The rows of nettrades_assistant that count here are the ones of the policy above.
DROP POLICY IF EXISTS person_scope ON nettrades_assistant_version;
CREATE POLICY person_scope ON nettrades_assistant_version TO nettrades_workspace_scope
    USING (EXISTS (SELECT 1 FROM nettrades_assistant a
                    WHERE a.assistant_id = nettrades_assistant_version.assistant_id));
GRANT SELECT, INSERT, UPDATE, DELETE ON nettrades_assistant TO nettrades_workspace_scope;
GRANT SELECT, INSERT ON nettrades_assistant_version TO nettrades_workspace_scope;
DROP POLICY IF EXISTS record ON nettrades_assistant_change;
CREATE POLICY record ON nettrades_assistant_change FOR INSERT TO nettrades_workspace_scope
    WITH CHECK (true);
GRANT INSERT ON nettrades_assistant_change TO nettrades_workspace_scope;
GRANT USAGE ON SEQUENCE nettrades_assistant_change_id_seq TO nettrades_workspace_scope;

ALTER TABLE nettrades_inference_request
    ADD COLUMN IF NOT EXISTS assistant_id TEXT,
    ADD COLUMN IF NOT EXISTS assistant_version INTEGER;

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
      FROM nettrades_assistant_change;

DROP TRIGGER IF EXISTS nettrades_audit_waits ON nettrades_assistant_change;
CREATE TRIGGER nettrades_audit_waits AFTER INSERT ON nettrades_assistant_change
    FOR EACH ROW EXECUTE FUNCTION nettrades_audit_waits('assistant');
