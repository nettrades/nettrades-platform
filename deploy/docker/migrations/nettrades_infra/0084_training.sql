-- =============================================================================
-- 0084_training.sql - training a model, on the screen (#945)
-- =============================================================================
--   nettrades_training           one row: what the program on the server said
--                                last, and the order that it takes with it next
--   nettrades_training_change    who installed it, trained a model, added or
--                                deleted examples
--   nettrades_training_examples  the files of examples. They hold what people
--                                wrote, so an administrator can delete each one,
--                                and lines that seem to hold something private
--                                never get in (src/core/training_examples.py)
--
-- scripts/training-console.py comes for the order once a minute, through
-- src/core/server_console.py. src/core/training.py reads and writes all three.
--
-- Expand only (ADR-041): new tables, and one more part of the view.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_training (
    one         BOOLEAN     PRIMARY KEY DEFAULT true CHECK (one),
    report      JSONB,
    reported_at TIMESTAMPTZ,
    -- What the last order did.
    result      JSONB,
    -- {id, what, name, model, examples, ...}
    asked       JSONB       CHECK (asked IS NULL OR jsonb_typeof(asked) = 'object'),
    asked_by    TEXT,
    asked_at    TIMESTAMPTZ,
    CHECK ((asked IS NULL) = (asked_at IS NULL))
);
INSERT INTO nettrades_training DEFAULT VALUES ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS nettrades_training_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL,
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}',
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_training_change_at
    ON nettrades_training_change (changed_at DESC);

CREATE TABLE IF NOT EXISTS nettrades_training_examples (
    id        TEXT        PRIMARY KEY,
    name      TEXT        NOT NULL UNIQUE,
    -- One example in each line, as scripts/train.py reads them.
    content   TEXT        NOT NULL,
    good      INTEGER     NOT NULL CHECK (good > 0),
    -- Lines that stayed outside: there twice, or with something private.
    twice     INTEGER     NOT NULL DEFAULT 0,
    private   INTEGER     NOT NULL DEFAULT 0,
    added_by  TEXT        NOT NULL,
    added_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_training', 'nettrades_training_change',
                             'nettrades_training_examples'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;

-- "A model is trained", or why not.
ALTER TABLE nettrades_notification DROP CONSTRAINT IF EXISTS nettrades_notification_kind_check;
ALTER TABLE nettrades_notification ADD CONSTRAINT nettrades_notification_kind_check
    CHECK (kind IN ('node_offline', 'node_online', 'failover', 'mode_changed',
                    'provider_failed', 'invitation_accepted', 'security', 'job_failed',
                    'review_asked', 'review_answered', 'review_unanswered',
                    'key_ending', 'fairness_failed', 'connection', 'update',
                    'conversation_rules', 'alert', 'alert_over', 'join_asked', 'training'))
    NOT VALID;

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
      FROM nettrades_project_change
    UNION ALL
    SELECT 'diagnosis', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_diagnosis_change
    UNION ALL
    SELECT 'training', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at, id
      FROM nettrades_training_change;

DROP TRIGGER IF EXISTS nettrades_audit_waits ON nettrades_training_change;
CREATE TRIGGER nettrades_audit_waits AFTER INSERT ON nettrades_training_change
    FOR EACH ROW EXECUTE FUNCTION nettrades_audit_waits('training');
