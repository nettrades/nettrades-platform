-- =============================================================================
-- 0018_rpc_cluster_model.sql: the administrator chooses an RPC cluster's
-- model, and starts and stops the cluster (#480, ADR-024)
-- =============================================================================
-- An RPC cluster runs one model: its computers hold the model's parts between
-- them. Until now the model came from settings on the server
-- (RPC_MASTER_MODEL, MODEL_LAYERS, MODEL_SIZE_BYTES), which no screen showed.
--
--   nettrades_rpc_cluster gets
--     model_file   the GGUF file below the Coordinator's models folder
--                  (src/core/cluster_models.py), '' while none is chosen.
--     model        the name the model answers to; it is what applications ask
--                  for and what the rules about models name.
--     running      whether the cluster should run. The scheduler starts it,
--                  and starts it again after a failure (rpc_scheduler.py).
--
--   Both names or neither; a cluster without a model can't run; and at most
--   one cluster runs at a time, because there is one engine.
--
--   nettrades_rpc_cluster_change.action also takes 'start' and 'stop'.
--
-- Expand only (ADR-041): the new columns have defaults, and the previous
-- release writes neither of them nor the new actions.
-- =============================================================================

ALTER TABLE nettrades_rpc_cluster
    ADD COLUMN IF NOT EXISTS model_file TEXT    NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS model      TEXT    NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS running    BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE nettrades_rpc_cluster
    DROP CONSTRAINT IF EXISTS nettrades_rpc_cluster_model_check,
    ADD CONSTRAINT nettrades_rpc_cluster_model_check
        CHECK (length(model) <= 200
               AND length(model_file) <= 300
               AND (model = '') = (model_file = '')
               AND (model <> '' OR NOT running));

CREATE UNIQUE INDEX IF NOT EXISTS uq_rpc_cluster_running
    ON nettrades_rpc_cluster (running) WHERE running;

ALTER TABLE nettrades_rpc_cluster_change
    DROP CONSTRAINT IF EXISTS nettrades_rpc_cluster_change_action_check,
    ADD CONSTRAINT nettrades_rpc_cluster_change_action_check
        CHECK (action IN ('create', 'update', 'members', 'assignment',
                          'start', 'stop', 'delete'));
