-- =============================================================================
-- 0048_audit_chain.sql - a record of changes that shows when it was changed
--                        (#621, ADR-038)
-- =============================================================================
--   nettrades_audit_waiting   changes that aren't in the chain yet. A trigger on
--                             each change table puts them there, in the
--                             transaction of the change: it only adds a row, so
--                             nobody waits for anybody.
--   nettrades_audit_block     the chain. A block holds up to 1000 records of one
--                             part and month: their IDs, their checksums, and
--                             the checksum of the block before it. When a month
--                             is dropped (0025), its blocks lose the lists and
--                             keep their checksums, so the chain can still be
--                             checked.
--   nettrades_audit_check     what each check of the chain has found
--   nettrades_audit_change    what was done with the record itself: months that
--                             were dropped, findings that were explained, and
--                             exports
--
-- src/core/audit_chain.py makes and checks them, and says what a checksum is
-- made of. The view gets the ID as a number, so that records are found by it.
--
-- WHAT THE VIEW SAYS OF A RECORD IS PART OF ITS CHECKSUM. A later version must
-- not change it for a part that is there: only add parts.
--
-- Expand only (ADR-041): new tables, triggers, and one more column at the end of
-- the view.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_audit_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL CHECK (action IN ('drop_months', 'explain', 'export')),
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}',
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_audit_change_at
    ON nettrades_audit_change (changed_at DESC);

CREATE TABLE IF NOT EXISTS nettrades_audit_waiting (
    domain TEXT        NOT NULL,
    id     BIGINT      NOT NULL,
    since  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (domain, id)
);

CREATE TABLE IF NOT EXISTS nettrades_audit_block (
    number     BIGINT      PRIMARY KEY CHECK (number > 0),
    domain     TEXT        NOT NULL,
    month      DATE        NOT NULL,
    records    INTEGER     NOT NULL CHECK (records > 0),
    made_at    TIMESTAMPTZ NOT NULL,
    -- The IDs, and 32 bytes for each. NULL: the month was dropped.
    ids        BIGINT[],
    sums       BYTEA,
    -- The smallest and the largest ID.
    low        BIGINT      NOT NULL,
    high       BIGINT      NOT NULL,
    digest     BYTEA       NOT NULL,
    sum        BYTEA       NOT NULL,
    -- When its records were last compared with it.
    checked_at TIMESTAMPTZ,
    CHECK ((ids IS NULL) = (sums IS NULL))
);
CREATE INDEX IF NOT EXISTS nettrades_audit_block_ids
    ON nettrades_audit_block (domain, high);
CREATE INDEX IF NOT EXISTS nettrades_audit_block_to_check
    ON nettrades_audit_block (checked_at NULLS FIRST, number) WHERE ids IS NOT NULL;

CREATE TABLE IF NOT EXISTS nettrades_audit_check (
    id          BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at  TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    blocks      BIGINT      NOT NULL,
    records     BIGINT      NOT NULL,
    checkpoints INTEGER     NOT NULL,
    -- Of those that nobody has explained yet.
    findings    JSONB       NOT NULL CHECK (jsonb_typeof(findings) = 'array')
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_audit_change', 'nettrades_audit_waiting',
                             'nettrades_audit_block', 'nettrades_audit_check'] LOOP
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
      FROM nettrades_audit_change;

CREATE OR REPLACE FUNCTION nettrades_audit_waits() RETURNS TRIGGER
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    INSERT INTO nettrades_audit_waiting (domain, id) VALUES (TG_ARGV[0], NEW.id)
        ON CONFLICT DO NOTHING;
    RETURN NULL;
END
$$;

DO $$
DECLARE part RECORD;
BEGIN
    FOR part IN SELECT * FROM (VALUES
        ('operational_mode', 'nettrades_operational_mode_change'),
        ('node_policy', 'nettrades_node_policy_change'),
        ('router_policy', 'nettrades_router_policy_change'),
        ('model_rule', 'nettrades_model_rule_change'),
        ('inference_provider', 'nettrades_inference_provider_change'),
        ('tenancy', 'nettrades_tenancy_change'),
        ('rpc_cluster', 'nettrades_rpc_cluster_change'),
        ('application_key', 'nettrades_application_key_change'),
        ('wireguard', 'nettrades_wireguard_change'),
        ('job', 'nettrades_job_change'),
        ('key_files', 'nettrades_key_file_event'),
        ('node', 'nettrades_node_change'),
        ('setting', 'nettrades_setting_change'),
        ('file', 'nettrades_file_change'),
        ('review', 'nettrades_review_change'),
        ('first_page', 'nettrades_first_page_change'),
        ('fairness', 'nettrades_fairness_change'),
        ('connection', 'nettrades_connection_change'),
        ('update', 'nettrades_update_change'),
        ('conversation', 'nettrades_conversation_change'),
        ('audit', 'nettrades_audit_change')) AS v (domain, name)
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS nettrades_audit_waits ON %I', part.name);
        EXECUTE format('CREATE TRIGGER nettrades_audit_waits AFTER INSERT ON %I'
                       ' FOR EACH ROW EXECUTE FUNCTION nettrades_audit_waits(%L)',
                       part.name, part.domain);
    END LOOP;
END
$$;

-- What was changed before this version.
INSERT INTO nettrades_audit_waiting (domain, id)
    SELECT domain, id FROM nettrades_audit ON CONFLICT DO NOTHING;
