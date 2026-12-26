-- =============================================================================
-- 0024_changes_and_audit.sql - changes reach every replica; one audit view
-- (#275; R17 and R18 of odoo-parity-and-architecture-refinement.md)
-- =============================================================================
-- 1. Changes. A trigger announces a change on the channel nettrades_changes
--    when its transaction commits, and every replica of the Coordinator reads
--    the changed settings again (src/core/changes.py). A trigger, so that no
--    code that makes a change can forget it. The payload says what kind of
--    thing changed and, for a NODE, which one: never a value.
--
--    Only for settings that a replica keeps in memory, and that
--    administrators change: a NOTIFY makes commits wait for each other for a
--    moment, so it isn't for what happens with every request.
--
-- 2. nettrades_audit: a view over every change table, with the same columns.
--      domain, action, target   what was done to what
--      detail                   JSON; the value before and after where the
--                               change table has them
--      changed_by, changed_at   who (tenancy.names_of has the name) and when
--      entry                    tells two changes of one moment apart
--    A new change table is added here by the migration that makes it
--    (tests/test_changes.py checks that none is missing).
--
-- 3. An index on the time for each change table, so that the last changes are
--    found at once however many there are, and one on the person.
--
-- 4. nettrades_node_change: a record per change of who may join as a NODE,
--    like the change tables of the other parts. The target is the token's
--    number or the NODE's key; never a token.
--
-- Expand only (ADR-041): a new table, indexes, triggers and a view. An older
-- version runs with it.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_node_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL CHECK (action IN (
                               'create_token', 'revoke_token', 'enrol', 'revoke')),
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- -----------------------------------------------------------------------------
-- 1. Changes
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION nettrades_announce_change() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_notify('nettrades_changes', TG_ARGV[0]);
    RETURN NULL;
END
$$;

CREATE OR REPLACE FUNCTION nettrades_announce_node() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_notify('nettrades_changes', 'node:' || NEW.target);
    RETURN NULL;
END
$$;

CREATE OR REPLACE TRIGGER announce_change
    AFTER INSERT ON nettrades_operational_mode_change
    FOR EACH STATEMENT EXECUTE FUNCTION nettrades_announce_change('operational_mode');
CREATE OR REPLACE TRIGGER announce_change
    AFTER INSERT ON nettrades_inference_provider_change
    FOR EACH STATEMENT EXECUTE FUNCTION nettrades_announce_change('inference_provider');
CREATE OR REPLACE TRIGGER announce_change
    AFTER INSERT ON nettrades_router_policy_change
    FOR EACH STATEMENT EXECUTE FUNCTION nettrades_announce_change('router_policy');
CREATE OR REPLACE TRIGGER announce_change
    AFTER INSERT ON nettrades_model_rule_change
    FOR EACH STATEMENT EXECUTE FUNCTION nettrades_announce_change('model_rule');

CREATE OR REPLACE TRIGGER announce_change
    AFTER INSERT ON nettrades_node_change
    FOR EACH ROW WHEN (NEW.action = 'revoke')
    EXECUTE FUNCTION nettrades_announce_node();

-- -----------------------------------------------------------------------------
-- 2. Indexes
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS nettrades_operational_mode_change_at
    ON nettrades_operational_mode_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_node_policy_change_at
    ON nettrades_node_policy_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_inference_provider_change_at
    ON nettrades_inference_provider_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_tenancy_change_at
    ON nettrades_tenancy_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_rpc_cluster_change_at
    ON nettrades_rpc_cluster_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_application_key_change_at
    ON nettrades_application_key_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_wireguard_change_at
    ON nettrades_wireguard_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_router_policy_change_at
    ON nettrades_router_policy_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_model_rule_change_at
    ON nettrades_model_rule_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_job_change_at
    ON nettrades_job_change (changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_key_file_event_at
    ON nettrades_key_file_event (recorded_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_node_change_at
    ON nettrades_node_change (changed_at DESC);

-- The changes of one person and of one thing, in the tables that grow with
-- the number of people and NODEs.
CREATE INDEX IF NOT EXISTS nettrades_tenancy_change_by
    ON nettrades_tenancy_change (changed_by, changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_tenancy_change_target
    ON nettrades_tenancy_change (target, changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_application_key_change_by
    ON nettrades_application_key_change (changed_by, changed_at DESC);
CREATE INDEX IF NOT EXISTS nettrades_node_change_target
    ON nettrades_node_change (target, changed_at DESC);

-- -----------------------------------------------------------------------------
-- 3. The view. Each part is a plain SELECT, without WHERE or a join: only then
--    does PostgreSQL read all the indexes in step, and stop after one page.
--    security_invoker: who reads it needs the right to read the
--    tables, and their row-level security applies.
-- -----------------------------------------------------------------------------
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
      FROM nettrades_node_change;
