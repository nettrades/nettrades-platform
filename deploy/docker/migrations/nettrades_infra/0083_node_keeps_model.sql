-- =============================================================================
-- 0083_node_keeps_model.sql - computers that keep a model ready (#939, ADR-024)
-- =============================================================================
-- keeps_model: the SHA-256 of the model that a NODE which answers for others
-- (0064) keeps loaded with nobody at it. NULL: none, as before. It counts only
-- while the NODE may answer.
--
-- A change is recorded, and announced to every replica, as 'answers' (0064).
--
-- Expand only (ADR-041): a column without a default, so the table isn't written
-- again. An older version runs with it. NOT VALID: new values are checked, and
-- the rows that are there, all NULL, aren't read while others want to write.
-- =============================================================================
ALTER TABLE nettrades_node_credential
    ADD COLUMN IF NOT EXISTS keeps_model TEXT;
ALTER TABLE nettrades_node_credential
    DROP CONSTRAINT IF EXISTS nettrades_node_credential_keeps_model_check;
ALTER TABLE nettrades_node_credential
    ADD CONSTRAINT nettrades_node_credential_keeps_model_check
        CHECK (keeps_model ~ '^[0-9a-f]{64}$') NOT VALID;
