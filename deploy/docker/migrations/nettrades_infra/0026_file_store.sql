-- =============================================================================
-- 0026_file_store.sql - the platform's own file store (#274)
-- =============================================================================
--   nettrades_file_key      the tenant's data keys, each wrapped by OpenBao
--                           Transit. The key itself is never stored. One is
--                           in use at a time; the others stay for the files
--                           that were written with them.
--   nettrades_file          a row per file. The content is not in the
--                           database: src/core/file_store.py keeps it,
--                           encrypted, under the file's ID.
--   nettrades_file_change   a record per upload, refusal and deletion, by
--                           month, also in nettrades_audit. It has no file
--                           names, because it is kept longer than the file.
--
-- A file belongs to one workspace. Row-Level Security shows the role
-- nettrades_workspace_scope the files of its own workspace only, and no keys.
--
-- Expand only (ADR-041): new tables, and one more in the view and in
-- nettrades_keep_months().
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_file_key (
    key_id     TEXT        PRIMARY KEY CHECK (key_id ~ '^fky_[0-9A-HJKMNP-TV-Z]{26}$'),
    tenant_id  TEXT        NOT NULL REFERENCES nettrades_tenant (tenant_id),
    wrapped    TEXT        NOT NULL CHECK (length(wrapped) BETWEEN 20 AND 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_file_key_in_use
    ON nettrades_file_key (tenant_id) WHERE retired_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_file (
    file_id      TEXT        PRIMARY KEY CHECK (file_id ~ '^fil_[0-9A-HJKMNP-TV-Z]{26}$'),
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    kind         TEXT        NOT NULL CHECK (kind ~ '^[a-z][a-z_]{1,30}$'),
    name         TEXT        NOT NULL CHECK (length(name) BETWEEN 1 AND 255),
    key_id       TEXT        NOT NULL REFERENCES nettrades_file_key (key_id),
    -- uploading: being received; ready: can be read; deleted: nobody can
    -- read it, and its content goes when retention.deleted_files_days is over.
    state        TEXT        NOT NULL DEFAULT 'uploading'
                             CHECK (state IN ('uploading', 'ready', 'deleted')),
    media_type   TEXT        NOT NULL DEFAULT '',
    size         BIGINT      NOT NULL DEFAULT 0 CHECK (size >= 0),
    sha256       TEXT        NOT NULL DEFAULT '' CHECK (sha256 ~ '^([0-9a-f]{64})?$'),
    created_by   TEXT        NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ,
    deleted_at   TIMESTAMPTZ,
    CHECK (state <> 'ready' OR (sha256 <> '' AND media_type <> '')),
    CHECK ((state = 'deleted') = (deleted_at IS NOT NULL))
);
-- The list of a workspace, the newest first.
CREATE INDEX IF NOT EXISTS nettrades_file_workspace
    ON nettrades_file (workspace_id, file_id DESC) WHERE state = 'ready';
-- What the clean-up looks for. Each holds only what is waiting for it.
CREATE INDEX IF NOT EXISTS nettrades_file_expires
    ON nettrades_file (expires_at) WHERE state = 'ready' AND expires_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_file_deleted
    ON nettrades_file (deleted_at) WHERE state = 'deleted';
CREATE INDEX IF NOT EXISTS nettrades_file_uploading
    ON nettrades_file (created_at) WHERE state = 'uploading';

CREATE TABLE IF NOT EXISTS nettrades_file_change (
    id           BIGSERIAL   NOT NULL,
    file_id      TEXT        NOT NULL,
    workspace_id TEXT        NOT NULL,
    action       TEXT        NOT NULL CHECK (action IN ('upload', 'refuse', 'delete')),
    detail       JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by   TEXT        NOT NULL,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id, changed_at)
) PARTITION BY RANGE (changed_at);
CREATE TABLE IF NOT EXISTS nettrades_file_change_other
    PARTITION OF nettrades_file_change DEFAULT;
CREATE INDEX IF NOT EXISTS nettrades_file_change_at
    ON nettrades_file_change (changed_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_file_key', 'nettrades_file', 'nettrades_file_change'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
    END LOOP;
END
$$;
REVOKE ALL ON nettrades_file_key, nettrades_file, nettrades_file_change
    FROM nettrades_workspace_scope;
GRANT SELECT, INSERT, UPDATE ON nettrades_file TO nettrades_workspace_scope;
GRANT INSERT ON nettrades_file_change TO nettrades_workspace_scope;
GRANT USAGE ON SEQUENCE nettrades_file_change_id_seq TO nettrades_workspace_scope;

DROP POLICY IF EXISTS workspace_scope ON nettrades_file;
CREATE POLICY workspace_scope ON nettrades_file
    TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true))
    WITH CHECK (workspace_id = current_setting('nettrades.workspace_id', true));
DROP POLICY IF EXISTS workspace_scope ON nettrades_file_change;
CREATE POLICY workspace_scope ON nettrades_file_change
    TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true))
    WITH CHECK (workspace_id = current_setting('nettrades.workspace_id', true));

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
      FROM nettrades_file_change;

-- As in 0025, and also for the records of the files.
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
        WHEN 'nettrades_egress_audit' THEN 'initiated_at'
        WHEN 'nettrades_file_change' THEN 'changed_at' END;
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

SELECT nettrades_keep_months('nettrades_file_change', 3650);
