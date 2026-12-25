-- =============================================================================
-- 0020_inference_request_cluster.sql: the record of a request also says when
-- the RPC cluster has answered it (#437, #480)
-- =============================================================================
-- Since the AI Router sends requests to the RPC cluster too, a request runs in
-- one of three places:
--
--   placement   provider
--   local       NULL             this Coordinator's NODEs
--   cluster     'RPC cluster'    the cluster that the administrator runs
--   provider    its name         a registered data-centre engine (#180)
--   NULL        NULL             nowhere
--
-- The names of registered engines are in lower case, so none of them can be
-- called like the cluster.
--
-- Expand only (ADR-041): the two checks allow everything they allowed before,
-- and the previous release never writes the new value.
-- =============================================================================

ALTER TABLE nettrades_inference_request
    DROP CONSTRAINT IF EXISTS nettrades_inference_request_placement_check,
    DROP CONSTRAINT IF EXISTS nettrades_inference_request_check,
    ADD CONSTRAINT nettrades_inference_request_placement_check
        CHECK (placement IN ('local', 'cluster', 'provider')),
    ADD CONSTRAINT nettrades_inference_request_check
        CHECK ((placement IN ('cluster', 'provider')) = (provider IS NOT NULL));
