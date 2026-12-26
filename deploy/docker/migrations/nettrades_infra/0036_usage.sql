-- =============================================================================
-- 0036_usage.sql - how much the models are used (#272)
-- =============================================================================
--   nettrades_usage_day      the requests of a day added up: for each
--                            workspace, model, engine and outcome. A year of it
--                            is a few thousand rows, however many requests
--                            there were
--   nettrades_usage_counted  one row: up to which moment they are added up. It
--                            moves in the transaction that adds, so no request
--                            is counted twice or left out. What came later is
--                            counted when somebody looks
--
-- A day is a day in UTC. There is no person in it: administrators see how much
-- is used, not who uses how much. src/core/usage.py does the work.
--
-- The indexes: the requests of a short time (BRIN: a few kB, as rows are
-- added in the order of time), and those that failed.
--
-- Expand only (ADR-041): new tables and indexes.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_usage_day (
    day               DATE    NOT NULL,
    workspace_id      TEXT    NOT NULL DEFAULT '',  -- '': the service key
    model             TEXT    NOT NULL DEFAULT '',  -- '': not known
    engine            TEXT    NOT NULL DEFAULT '',  -- '': none answered
    status            TEXT    NOT NULL,
    requests          BIGINT  NOT NULL,
    prompt_tokens     BIGINT  NOT NULL,
    completion_tokens BIGINT  NOT NULL,
    duration_ms       BIGINT  NOT NULL,
    PRIMARY KEY (day, workspace_id, model, engine, status)
);

CREATE TABLE IF NOT EXISTS nettrades_usage_counted (
    only_one BOOLEAN     PRIMARY KEY DEFAULT true CHECK (only_one),
    until    TIMESTAMPTZ NOT NULL
);
INSERT INTO nettrades_usage_counted (until)
    SELECT date_trunc('hour', coalesce(min(created_at), now()))
      FROM nettrades_inference_request
    ON CONFLICT DO NOTHING;

CREATE INDEX IF NOT EXISTS nettrades_inference_request_time
    ON nettrades_inference_request USING brin (created_at) WITH (pages_per_range = 16);
CREATE INDEX IF NOT EXISTS nettrades_inference_request_failed
    ON nettrades_inference_request (created_at DESC, id DESC) WHERE status <> 'ok';

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_usage_day', 'nettrades_usage_counted'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;
