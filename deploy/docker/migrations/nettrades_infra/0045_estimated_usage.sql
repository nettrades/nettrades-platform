-- =============================================================================
-- 0045_estimated_usage.sql: the record of a request says when its number of
-- tokens is an estimate (#619)
-- =============================================================================
-- An engine reports the tokens of an answer at its end. When the caller leaves
-- before that, or the engine breaks, the work was still done, so the
-- Coordinator counts it by its own estimate and says so here.
--
-- Expand only (ADR-041): a constant default doesn't rewrite the table, and the
-- previous release leaves the column at it.
-- =============================================================================

ALTER TABLE nettrades_inference_request
    ADD COLUMN IF NOT EXISTS usage_estimated BOOLEAN NOT NULL DEFAULT false;
