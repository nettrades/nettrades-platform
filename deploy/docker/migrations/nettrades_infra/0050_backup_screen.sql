-- =============================================================================
-- 0050_backup_screen.sql - backups, on a screen that does what it says (#636)
-- =============================================================================
--   nettrades_backup         one row: what the program on the server said last,
--                            and the order that it takes with it next
--   nettrades_backup_change  who chose another place, and who asked for a backup
--
-- scripts/backup-console.py comes for the order once a minute, through
-- src/core/backup_console.py. src/core/backups.py reads and writes both.
--
-- What an administrator enters to sign in to a place is encrypted for the server
-- before it comes here, and is gone when the order is done.
--
-- Expand only (ADR-041): new tables, and one more part of the view.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_backup (
    one         BOOLEAN     PRIMARY KEY DEFAULT true CHECK (one),
    report      JSONB,
    reported_at TIMESTAMPTZ,
    -- What the last order did.
    result      JSONB,
    -- {id, what, place, own, sealed}
    asked       JSONB       CHECK (asked IS NULL OR jsonb_typeof(asked) = 'object'),
    asked_by    TEXT,
    asked_at    TIMESTAMPTZ,
    -- The place that was chosen here, and whether it is the organisation's own.
    -- NULL: none was, so what the server's .env says is the server's matter.
    place       TEXT,
    place_own   BOOLEAN,
    CHECK ((asked IS NULL) = (asked_at IS NULL)),
    CHECK ((place IS NULL) = (place_own IS NULL))
);
INSERT INTO nettrades_backup DEFAULT VALUES ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS nettrades_backup_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL,
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}',
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_backup_change_at
    ON nettrades_backup_change (changed_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_backup', 'nettrades_backup_change'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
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
      FROM nettrades_backup_change;

DROP TRIGGER IF EXISTS nettrades_audit_waits ON nettrades_backup_change;
CREATE TRIGGER nettrades_audit_waits AFTER INSERT ON nettrades_backup_change
    FOR EACH ROW EXECUTE FUNCTION nettrades_audit_waits('backup');
