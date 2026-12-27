-- =============================================================================
-- 0044_hold_end_reason.sql - why a hold on conversations was ended (#622)
-- =============================================================================
-- What a hold kept can be deleted once it has ended, so the reason stays with
-- the hold, as the one for making it does. It can be empty: a Coordinator of
-- the version before doesn't write it.
--
-- src/core/conversation_rules.py writes and reads it.
--
-- Expand only (ADR-041): a new column.
-- =============================================================================

ALTER TABLE nettrades_conversation_hold ADD COLUMN IF NOT EXISTS end_reason TEXT
    CHECK (length(btrim(end_reason)) BETWEEN 1 AND 2000);
