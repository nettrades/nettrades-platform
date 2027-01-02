-- =============================================================================
-- 0081_server_checks.sql - the checks on the server, for the page "Diagnosis" (#891)
-- =============================================================================
--   nettrades_service_desk.checks_asked_at   when somebody asked for the checks
--                                            of scripts/verify-deployment.sh.
--                                            Empty: nobody waits for them
--
-- Their result is in the report that the program of the server brings
-- (src/core/service_desk.py).
--
-- Expand only (ADR-041): one column without a value, which rewrites no row.
-- =============================================================================

ALTER TABLE nettrades_service_desk ADD COLUMN IF NOT EXISTS checks_asked_at TIMESTAMPTZ;
