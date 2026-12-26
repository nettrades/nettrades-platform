-- =============================================================================
-- 0046_node_own_models.sql: which models people may run on the organisation's
-- NODEs (#616)
-- =============================================================================
-- Adds own_models to the NODE policy (0005). Sent to every enrolled NODE with
-- each heartbeat answer; the NODE runs nothing that it doesn't allow.
--
--   {"choice": "any", "models": []}                      whatever people like
--                                                        (the default)
--   {"choice": "listed", "models": [{"name", "sha256"}]}  only these files
--   {"choice": "fixed", "models": [{"name", "sha256"}]}   only this one
--
-- node_policy.py checks the list. Expand only (ADR-041): the previous release
-- names its columns, so an update by it leaves the rule as it was.
-- =============================================================================

ALTER TABLE nettrades_node_policy
    ADD COLUMN IF NOT EXISTS own_models JSONB NOT NULL DEFAULT '{"choice": "any", "models": []}'
        CONSTRAINT nettrades_node_policy_own_models_check
        CHECK (own_models ->> 'choice' IN ('any', 'listed', 'fixed')
               AND jsonb_typeof(own_models -> 'models') = 'array'
               AND pg_column_size(own_models) <= 65536);
