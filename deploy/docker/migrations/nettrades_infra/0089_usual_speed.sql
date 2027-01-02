-- =============================================================================
-- 0089_usual_speed.sql: how fast each engine usually writes (#966)
-- =============================================================================
--   nettrades_inference_request.beside   how many other requests the engine had
--                                when it got this one. NULL: not known
--   nettrades_usage_day.alone_tokens, alone_ms   the tokens of the answers that an
--                                engine wrote with nothing beside them, and how
--                                long it wrote. Together they say how fast it is
--
-- The router knows from them which engine is quick when it has asked none for a
-- while, also after a restart (src/core/engine_stats.py). Only answers with nothing
-- beside them count: otherwise the engine that gets the most work would look slow.
--
-- Expand only (ADR-041): a constant default doesn't rewrite a table, and the
-- previous release leaves the columns at it.
-- =============================================================================

ALTER TABLE nettrades_inference_request ADD COLUMN IF NOT EXISTS beside INTEGER;

ALTER TABLE nettrades_usage_day
    ADD COLUMN IF NOT EXISTS alone_tokens BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS alone_ms     BIGINT NOT NULL DEFAULT 0;
