-- =============================================================================
-- 0037_connections.sql - the business systems that are connected (#267)
-- =============================================================================
--   nettrades_connection         a system that the Connector Gateway may ask:
--                                its address, what may be asked, and by which
--                                workspaces (NULL: all). The credential is not
--                                here but in OpenBao, where only the gateway can
--                                read it
--   nettrades_connection_change  who changed what
--
-- Every question to such a system is one row of nettrades_egress_audit, which
-- gets the columns for it: who asked, in which workspace, what kind of
-- question, how long it took and how many records came. Never the question
-- itself or the answer. src/core/connections.py writes them.
--
-- Expand only (ADR-041): new tables, and new columns without a rewrite.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_connection (
    name            TEXT        PRIMARY KEY
                                CHECK (name ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'),
    title           TEXT        NOT NULL CHECK (length(title) BETWEEN 1 AND 100),
    kind            TEXT        NOT NULL,
    endpoint        TEXT        NOT NULL,
    place           TEXT        NOT NULL CHECK (place IN ('own', 'cloud')),
    capabilities    TEXT[]      NOT NULL DEFAULT '{}',
    workspaces      TEXT[],
    enabled         BOOLEAN     NOT NULL DEFAULT false,
    available       JSONB       NOT NULL DEFAULT '{}',
    version         TEXT        NOT NULL DEFAULT '',
    status          TEXT        NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'failed')),
    last_test_at    TIMESTAMPTZ,
    last_test_error TEXT        NOT NULL DEFAULT '',
    key_ends_on     DATE,
    created_by      TEXT        NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by      TEXT        NOT NULL,
    changed_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_connection_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL,
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}',
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_connection_change_at
    ON nettrades_connection_change (changed_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_connection', 'nettrades_connection_change'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;

ALTER TABLE nettrades_egress_audit
    ADD COLUMN IF NOT EXISTS workspace_id TEXT,
    ADD COLUMN IF NOT EXISTS connection   TEXT,
    ADD COLUMN IF NOT EXISTS purpose      TEXT,
    ADD COLUMN IF NOT EXISTS result       TEXT,
    ADD COLUMN IF NOT EXISTS records      INTEGER,
    ADD COLUMN IF NOT EXISTS duration_ms  INTEGER;

ALTER TABLE nettrades_notification DROP CONSTRAINT IF EXISTS nettrades_notification_kind_check;
ALTER TABLE nettrades_notification ADD CONSTRAINT nettrades_notification_kind_check
    CHECK (kind IN ('node_offline', 'node_online', 'failover', 'mode_changed',
                    'provider_failed', 'invitation_accepted', 'security', 'job_failed',
                    'review_asked', 'review_answered', 'review_unanswered',
                    'key_ending', 'fairness_failed', 'connection'))
    NOT VALID;
ALTER TABLE nettrades_notification
    VALIDATE CONSTRAINT nettrades_notification_kind_check;

CREATE OR REPLACE VIEW nettrades_audit WITH (security_invoker = true) AS
    SELECT 'operational_mode'::text AS domain, lpad(id::text, 19, '0') AS entry,
           'change'::text AS action, 'organisation'::text AS target,
           jsonb_build_object('previous', previous_mode, 'now', mode) AS detail,
           changed_by, changed_at
      FROM nettrades_operational_mode_change
    UNION ALL
    SELECT 'node_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at
      FROM nettrades_node_policy_change
    UNION ALL
    SELECT 'router_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at
      FROM nettrades_router_policy_change
    UNION ALL
    SELECT 'model_rule', lpad(id::text, 19, '0'),
           CASE WHEN rule IS NULL THEN 'remove' ELSE 'change' END,
           coalesce(workspace_id, 'organisation'),
           jsonb_build_object('previous', previous, 'now', rule),
           changed_by, changed_at
      FROM nettrades_model_rule_change
    UNION ALL
    SELECT 'inference_provider', lpad(id::text, 19, '0'), action, provider, detail,
           changed_by, changed_at
      FROM nettrades_inference_provider_change
    UNION ALL
    SELECT 'tenancy', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_tenancy_change
    UNION ALL
    SELECT 'rpc_cluster', lpad(id::text, 19, '0'), action, cluster_id::text, detail,
           changed_by, changed_at
      FROM nettrades_rpc_cluster_change
    UNION ALL
    SELECT 'application_key', lpad(id::text, 19, '0'), action, key_id, detail,
           changed_by, changed_at
      FROM nettrades_application_key_change
    UNION ALL
    SELECT 'wireguard', lpad(id::text, 19, '0'), action, peer_id, detail,
           changed_by, changed_at
      FROM nettrades_wireguard_change
    UNION ALL
    SELECT 'job', lpad(id::text, 19, '0'), 'change', name, detail,
           changed_by, changed_at
      FROM nettrades_job_change
    UNION ALL
    SELECT 'key_files', lpad(id::text, 19, '0'), event, 'key files',
           jsonb_strip_nulls(jsonb_build_object(
               'happened_at', happened_at, 'kit_sha256', kit_sha256)),
           'system', recorded_at
      FROM nettrades_key_file_event
    UNION ALL
    SELECT 'node', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_node_change
    UNION ALL
    SELECT 'setting', lpad(id::text, 19, '0'), 'change', key,
           jsonb_build_object('previous', previous, 'now', value),
           changed_by, changed_at
      FROM nettrades_setting_change
    UNION ALL
    SELECT 'file', lpad(id::text, 19, '0'), action, file_id, detail,
           changed_by, changed_at
      FROM nettrades_file_change
    UNION ALL
    SELECT 'review', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_review_change
    UNION ALL
    SELECT 'first_page', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', now),
           changed_by, changed_at
      FROM nettrades_first_page_change
    UNION ALL
    SELECT 'fairness', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_fairness_change
    UNION ALL
    SELECT 'connection', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_connection_change;
