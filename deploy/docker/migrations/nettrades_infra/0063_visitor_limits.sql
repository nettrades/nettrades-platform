-- =============================================================================
-- 0063_visitor_limits.sql: a limit for each visitor of a website (#843,
-- ADR-053 decision 5)
-- =============================================================================
-- A website with accounts of its own asks the Coordinator with one application
-- key and names its visitor in the header X-NETTRADES-Visitor. So one visitor
-- can't use up what all of them share.
--
-- nettrades_application_key
--   visitor_per_minute, visitor_per_day
--                  requests of one visitor (NULL = no limit). With either, a
--                  request that names no visitor is refused.
--
-- nettrades_visitor: today's visitors of the keys that have such a limit.
--   visitor        an HMAC-SHA-256 of the name that the website gave, made with
--                  the key itself, which is stored nowhere. So nobody can find
--                  out from this table who it was, also not by trying names.
--   minute_start, minute_count, day_start, day_count
--                  the counts of the current windows (UTC), as those of the key.
--
-- The job keys.visitors deletes a row once its day is over. No workspace scope
-- has a right here. It isn't in the change record: it holds counts only.
--
-- Expand only (ADR-041): two columns that may be empty, and a new table.
-- =============================================================================

ALTER TABLE nettrades_application_key
    ADD COLUMN IF NOT EXISTS visitor_per_minute INTEGER
        CHECK (visitor_per_minute BETWEEN 1 AND 1000000),
    ADD COLUMN IF NOT EXISTS visitor_per_day INTEGER
        CHECK (visitor_per_day BETWEEN 1 AND 100000000);

CREATE TABLE IF NOT EXISTS nettrades_visitor (
    key_id       TEXT        NOT NULL REFERENCES nettrades_application_key (key_id),
    visitor      BYTEA       NOT NULL CHECK (length(visitor) = 32),
    minute_start TIMESTAMPTZ NOT NULL,
    minute_count INTEGER     NOT NULL CHECK (minute_count > 0),
    day_start    TIMESTAMPTZ NOT NULL,
    day_count    INTEGER     NOT NULL CHECK (day_count > 0),
    PRIMARY KEY (key_id, visitor)
);
CREATE INDEX IF NOT EXISTS nettrades_visitor_day ON nettrades_visitor (day_start);

ALTER TABLE nettrades_visitor ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_visitor FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_visitor;
CREATE POLICY application ON nettrades_visitor
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_visitor FROM nettrades_workspace_scope;
