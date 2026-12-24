-- =============================================================================
-- 0010_node_model_source.sql: where the organisation's NODEs get models
-- (issue #310, ADR-048 decision 5)
-- =============================================================================
-- Adds model_source to the NODE policy (0005). Sent to every enrolled NODE
-- with each heartbeat answer; the NODE daemon and the Launcher refuse the
-- downloads it doesn't allow.
--
--   model_source  internet   Hugging Face search and the NETTRADES
--                            catalogue;
--                 catalogue  the NETTRADES catalogue only (the default:
--                            models with known sources and checksums);
--                 cache      the Coordinator's model cache only: no download
--                            from the internet, for sites without internet
--                            access.
--
-- Expand only (ADR-041): one new column with a default. The previous
-- release names its columns when it reads and writes the policy, so it
-- ignores the new column and an update leaves its value as it was.
-- =============================================================================

ALTER TABLE nettrades_node_policy
    ADD COLUMN IF NOT EXISTS model_source TEXT NOT NULL DEFAULT 'catalogue'
        CONSTRAINT nettrades_node_policy_model_source_check
        CHECK (model_source IN ('internet', 'catalogue', 'cache'));
