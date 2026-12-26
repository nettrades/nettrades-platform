-- =============================================================================
-- 0025_settings_and_retention.sql - settings in one place, and old event
-- records deleted by the month (#277; R20 and R21 of
-- odoo-parity-and-architecture-refinement.md)
-- =============================================================================
-- 1. nettrades_setting: what an administrator changed. src/core/settings.py
--    knows every setting, with its default and its limits; a setting without
--    a row here has its default, so a new version can bring a better one.
--    nettrades_setting_change: a record per change, also in nettrades_audit.
--
-- 2. The tables that get a row per event are partitioned by month (UTC):
--      nettrades_inference_request   a request to a model   created_at
--      nettrades_signin_event        a sign-in or refusal   occurred_at
--      nettrades_egress_audit        a connection outwards  initiated_at
--    A month that is older than its setting is dropped as a whole, which
--    takes the same moment for a thousand rows as for a billion, and leaves
--    nothing to clean up. src/core/retention.py asks for it once a day.
--    * Each has a default partition, so a row is always stored, also when the
--      job didn't run for months.
--    * The keys of a partitioned table contain its time. The IDs of requests
--      are random (128 bits), so the index on them needn't be unique.
--    * They don't refer to other tables (REFERENCES). The IDs of people, keys
--      and workspaces are never used again, each check would cost time with
--      every request, and dropping a month would lock those tables.
--
-- 3. nettrades_keep_months(): makes the months to come and drops the old
--    ones. It runs with the rights of its owner, because the application's
--    role can neither create nor drop a table. So it does this for these
--    three tables only, and never deletes what is younger than 30 days.
--
-- ADR-041: a release that doesn't know the partitions reads and writes the
-- three tables as before.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Settings
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS nettrades_setting (
    key        TEXT        PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$'
                                              AND length(key) <= 100),
    value      JSONB       NOT NULL CHECK (pg_column_size(value) <= 65536),
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_setting_change (
    id         BIGSERIAL   PRIMARY KEY,
    key        TEXT        NOT NULL,
    previous   JSONB       NOT NULL,
    value      JSONB       NOT NULL,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_setting_change_at
    ON nettrades_setting_change (changed_at DESC);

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
      FROM nettrades_setting_change;

-- -----------------------------------------------------------------------------
-- 2. The event tables, by month
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    t RECORD;
    c RECORD;
    old TEXT;
    seq TEXT;
BEGIN
    FOR t IN
        SELECT * FROM (VALUES
            ('nettrades_inference_request', 'created_at'),
            ('nettrades_signin_event', 'occurred_at'),
            ('nettrades_egress_audit', 'initiated_at')) AS v(name, moment)
         WHERE (SELECT relkind FROM pg_class WHERE oid = to_regclass('public.' || v.name)) = 'r'
    LOOP
        old := t.name || '_whole';
        EXECUTE format('ALTER TABLE %I RENAME TO %I', t.name, old);
        EXECUTE format('CREATE TABLE %I (LIKE %I INCLUDING DEFAULTS INCLUDING CONSTRAINTS'
                       ' INCLUDING STORAGE INCLUDING COMMENTS) PARTITION BY RANGE (%I)',
                       t.name, old, t.moment);
        EXECUTE format('CREATE TABLE %I PARTITION OF %I DEFAULT', t.name || '_other', t.name);
        -- The sequence of the IDs goes on in the new table.
        seq := pg_get_serial_sequence(old, 'id');
        EXECUTE format('ALTER SEQUENCE %s OWNED BY %I.id', seq, t.name);
        EXECUTE format('INSERT INTO %I SELECT * FROM %I', t.name, old);
        -- Who may see which rows: as before.
        FOR c IN SELECT * FROM pg_policies WHERE schemaname = 'public' AND tablename = old LOOP
            EXECUTE format('CREATE POLICY %I ON %I FOR %s TO %s USING (%s) %s',
                c.policyname, t.name, c.cmd, array_to_string(c.roles, ', '), c.qual,
                coalesce('WITH CHECK (' || c.with_check || ')', ''));
        END LOOP;
        IF (SELECT relrowsecurity FROM pg_class WHERE oid = old::regclass) THEN
            EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t.name);
            EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t.name);
        END IF;
        EXECUTE format('DROP TABLE %I', old);
        EXECUTE format('ALTER TABLE %I ADD PRIMARY KEY (id, %I)', t.name, t.moment);
    END LOOP;
END
$$;

GRANT SELECT ON nettrades_inference_request TO nettrades_workspace_scope;

CREATE INDEX IF NOT EXISTS nettrades_inference_request_id
    ON nettrades_inference_request (request_id);
CREATE INDEX IF NOT EXISTS nettrades_inference_request_key
    ON nettrades_inference_request (key_id, created_at);
CREATE INDEX IF NOT EXISTS nettrades_inference_request_workspace
    ON nettrades_inference_request (workspace_id, created_at);
CREATE INDEX IF NOT EXISTS nettrades_signin_event_occurred_at
    ON nettrades_signin_event (occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_egress_audit_initiated_at
    ON nettrades_egress_audit (initiated_at DESC);

-- -----------------------------------------------------------------------------
-- 3. The months to come, and the old ones
-- -----------------------------------------------------------------------------
-- Returns the names of the months it dropped. lock_timeout: when somebody
-- holds a table for long, this gives up and the job tries again later, rather
-- than have every request wait behind it.
CREATE OR REPLACE FUNCTION nettrades_keep_months(event_table TEXT, keep_days INTEGER)
    RETURNS SETOF TEXT
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = public, pg_temp
    SET lock_timeout = '2s'
    SET timezone = 'UTC' AS $$
DECLARE
    moment TEXT := CASE event_table
        WHEN 'nettrades_inference_request' THEN 'created_at'
        WHEN 'nettrades_signin_event' THEN 'occurred_at'
        WHEN 'nettrades_egress_audit' THEN 'initiated_at' END;
    rest TEXT := event_table || '_other';
    first DATE;
    part TEXT;
BEGIN
    IF moment IS NULL THEN
        RAISE EXCEPTION 'no event table %', event_table;
    END IF;
    IF keep_days IS NULL OR keep_days < 30 THEN
        RAISE EXCEPTION 'at least 30 days are kept';
    END IF;
    -- One at a time, should two replicas be at it.
    PERFORM pg_advisory_xact_lock(hashtextextended('nettrades_keep_months ' || event_table, 0));

    -- This month and the next three, and any month whose rows are in the
    -- default partition. Attached rather than created in place: rows go on
    -- being stored meanwhile.
    FOR first IN EXECUTE format(
        'SELECT generate_series(date_trunc(''month'', now()),'
        ' date_trunc(''month'', now()) + interval ''3 months'', ''1 month'')::date'
        ' UNION SELECT date_trunc(''month'', %I)::date FROM %I ORDER BY 1', moment, rest)
    LOOP
        part := event_table || to_char(first, '"_p"YYYY_MM');
        CONTINUE WHEN to_regclass('public.' || part) IS NOT NULL;
        EXECUTE format('CREATE TABLE %I (LIKE %I INCLUDING DEFAULTS INCLUDING CONSTRAINTS'
                       ' INCLUDING STORAGE)', part, event_table);
        EXECUTE format('WITH moved AS (DELETE FROM %I WHERE %I >= %L AND %I < %L RETURNING *)'
                       ' INSERT INTO %I SELECT * FROM moved',
                       rest, moment, first, moment, first + interval '1 month', part);
        EXECUTE format('ALTER TABLE %I ATTACH PARTITION %I FOR VALUES FROM (%L) TO (%L)',
                       event_table, part, first, (first + interval '1 month')::date);
    END LOOP;

    -- Months that ended before the time that is kept.
    FOR part IN
        SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
         WHERE i.inhparent = ('public.' || event_table)::regclass
           AND c.relname ~ '_p[0-9]{4}_[0-9]{2}$'
           AND to_date(right(c.relname, 7), 'YYYY_MM') + interval '1 month'
               <= now() - make_interval(days => keep_days)
         ORDER BY 1
    LOOP
        EXECUTE format('DROP TABLE %I', part);
        RETURN NEXT part;
    END LOOP;
END
$$;
REVOKE ALL ON FUNCTION nettrades_keep_months(TEXT, INTEGER) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nettrades_keep_months(TEXT, INTEGER) TO nettrades_app;

SELECT nettrades_keep_months('nettrades_inference_request', 3650),
       nettrades_keep_months('nettrades_signin_event', 3650),
       nettrades_keep_months('nettrades_egress_audit', 3650);
