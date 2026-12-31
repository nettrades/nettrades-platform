-- =============================================================================
-- 0068_open_views.sql: the views of a connected database that may be asked (#764)
-- =============================================================================
--   nettrades_connection.views  {"report.sales": {"about": "Sales by month",
--                               "columns": {"month": "date", ...}}}: what an
--                               administrator opened. The types come from the
--                               database. Empty for every other kind of system
--
-- Expand only (ADR-041): a column with a constant default.
-- =============================================================================

ALTER TABLE nettrades_connection
    ADD COLUMN IF NOT EXISTS views JSONB NOT NULL DEFAULT '{}';
-- NOT VALID: the rows that are there have the default, so nobody has to wait
-- while they are read.
ALTER TABLE nettrades_connection
    DROP CONSTRAINT IF EXISTS nettrades_connection_views_check;
ALTER TABLE nettrades_connection
    ADD CONSTRAINT nettrades_connection_views_check
    CHECK (jsonb_typeof(views) = 'object') NOT VALID;
