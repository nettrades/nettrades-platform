-- =============================================================================
-- 0066_open_views.sql: the views of a connected database that may be asked (#764)
-- =============================================================================
--   nettrades_connection.views  {"report.sales": {"about": "Sales by month",
--                               "columns": {"month": "date", ...}}}: what an
--                               administrator opened. The types come from the
--                               database. Empty for every other kind of system
--
-- Expand only (ADR-041): a column with a constant default.
-- =============================================================================

ALTER TABLE nettrades_connection
    ADD COLUMN IF NOT EXISTS views JSONB NOT NULL DEFAULT '{}'
        CHECK (jsonb_typeof(views) = 'object');
