-- =============================================================================
-- 0053_one_way_out.sql - what has left the organisation's computers (#623)
-- =============================================================================
--   nettrades_egress_audit    (0001, 0037) one row for each request that leaves,
--                             stored before it is sent. New: its data class, its
--                             place ("own": a business system of the
--                             organisation, "outside": everything else) and the
--                             operational mode that allowed it
--   nettrades_egress_day      those rows added up by the day, for each target
--                             and purpose, however many there were
--   nettrades_egress_counted  one row: up to which moment they are added up. It
--                             moves in the transaction that adds
--
-- A day is a day in UTC. src/core/egress.py does the work.
--
-- Expand only (ADR-041): new tables, and new columns with a default.
-- =============================================================================

ALTER TABLE nettrades_egress_audit
    ADD COLUMN IF NOT EXISTS data_class TEXT,
    ADD COLUMN IF NOT EXISTS place      TEXT NOT NULL DEFAULT 'outside',
    ADD COLUMN IF NOT EXISTS mode       TEXT;

CREATE TABLE IF NOT EXISTS nettrades_egress_day (
    day            DATE   NOT NULL,
    destination    TEXT   NOT NULL,
    place          TEXT   NOT NULL CHECK (place IN ('own', 'outside')),
    purpose        TEXT   NOT NULL,
    data_class     TEXT   NOT NULL,
    requests       BIGINT NOT NULL,
    failed         BIGINT NOT NULL,
    bytes_sent     BIGINT NOT NULL,
    bytes_received BIGINT NOT NULL,
    PRIMARY KEY (day, destination, place, purpose, data_class)
);

CREATE TABLE IF NOT EXISTS nettrades_egress_counted (
    only_one BOOLEAN     PRIMARY KEY DEFAULT true CHECK (only_one),
    until    TIMESTAMPTZ NOT NULL
);
INSERT INTO nettrades_egress_counted (until)
    SELECT date_trunc('hour', coalesce(min(initiated_at), now()))
      FROM nettrades_egress_audit
    ON CONFLICT DO NOTHING;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_egress_day', 'nettrades_egress_counted'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;
