-- =============================================================================
-- 0060_mcp_server.sql: other AI programs use this Coordinator (#31)
-- =============================================================================
-- nettrades_application_key.scopes takes two more: "mcp" lets a key use the MCP
-- server, "documents:read" lets it search the documents of its workspace there.
--
-- nettrades_mcp_call: one row for each tool that a program used.
--
--   principal_id, key_id, workspace_id
--                  who, with which key (NULL: they signed in), and where.
--   tool           the name of the tool.
--   outcome        ok; failed (the program was told why); stopped (it left
--                  before the end).
--   request_id     for a question to a model, its record in
--                  nettrades_inference_request.
--   duration_ms    how long it took.
--
-- No row holds the question, the answer or what was found. By month, as the
-- other records of events (0025): retention.mcp_calls_days.
--
-- Expand only (ADR-041): a check that takes more than before, and a new table.
-- =============================================================================

ALTER TABLE nettrades_application_key
    DROP CONSTRAINT IF EXISTS nettrades_application_key_scopes_check,
    ADD CONSTRAINT nettrades_application_key_scopes_check
        CHECK (cardinality(scopes) BETWEEN 1 AND 6
               AND scopes <@ ARRAY['inference', 'models:read', 'agents', 'review',
                                   'mcp', 'documents:read']::TEXT[]);

CREATE TABLE IF NOT EXISTS nettrades_mcp_call (
    id           BIGINT      GENERATED ALWAYS AS IDENTITY,
    principal_id TEXT        REFERENCES nettrades_principal (principal_id),
    key_id       TEXT        REFERENCES nettrades_application_key (key_id),
    workspace_id TEXT        REFERENCES nettrades_workspace (workspace_id),
    tool         TEXT        NOT NULL CHECK (length(tool) <= 64),
    outcome      TEXT        NOT NULL CHECK (outcome IN ('ok', 'failed', 'stopped')),
    request_id   TEXT        CHECK (request_id ~ '^req_[0-9a-f]{32}$'),
    duration_ms  INTEGER     NOT NULL CHECK (duration_ms >= 0),
    called_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id, called_at)
) PARTITION BY RANGE (called_at);
CREATE TABLE IF NOT EXISTS nettrades_mcp_call_other PARTITION OF nettrades_mcp_call DEFAULT;
CREATE INDEX IF NOT EXISTS nettrades_mcp_call_principal
    ON nettrades_mcp_call (principal_id, called_at);

ALTER TABLE nettrades_mcp_call ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_mcp_call FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_mcp_call;
CREATE POLICY application ON nettrades_mcp_call
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

-- As in 0040, and also for these records.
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
        WHEN 'nettrades_file_change' THEN 'changed_at'
        WHEN 'nettrades_review_change' THEN 'changed_at'
        WHEN 'nettrades_conversation_change' THEN 'changed_at'
        WHEN 'nettrades_mcp_call' THEN 'called_at' END;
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

SELECT nettrades_keep_months('nettrades_mcp_call', 3650);
