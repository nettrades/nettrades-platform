-- =============================================================================
-- 0079_connection_step.sql - how far a connection came (#891)
-- =============================================================================
-- When another system doesn't answer, last_test_step says where the connection
-- ended: its name, its address, the port and so on, a word of STEPS in
-- src/core/connection_steps.py. '' when it works, or when nobody knows.
--
-- Expand only (ADR-041): a constant default rewrites no row.
-- =============================================================================

ALTER TABLE nettrades_connection
    ADD COLUMN IF NOT EXISTS last_test_step TEXT NOT NULL DEFAULT '';
ALTER TABLE nettrades_mail_server
    ADD COLUMN IF NOT EXISTS last_test_step TEXT NOT NULL DEFAULT '';
