-- =============================================================================
-- 0002_node_state.sql: node state owned by the Coordinator (issue #24, ADR-020)
-- =============================================================================
-- The control plane kept its node inventory in Odoo (gpu.node) and heartbeats
-- only in memory, so with Odoo stopped, or after a restart, it lost its nodes.
-- nettrades_rpc_node becomes the Coordinator's own record of every node:
--
--   node_key      the Coordinator's id for a node. For nodes copied from Odoo
--                 it is the gpu.node id as text (the id heartbeats already
--                 send), so nothing changes for existing NODEs.
--   odoo_node_id  now optional: a node does not have to exist in Odoo.
--   source        'odoo' (copied from gpu.node, read-only) or 'heartbeat'
--                 (first seen through a heartbeat).
--
-- Expand only (ADR-041): columns are added with defaults and one NOT NULL is
-- relaxed, so the previous release keeps working against this schema.
-- =============================================================================

ALTER TABLE nettrades_rpc_node ALTER COLUMN odoo_node_id DROP NOT NULL;

ALTER TABLE nettrades_rpc_node
    ADD COLUMN IF NOT EXISTS node_key        TEXT,
    ADD COLUMN IF NOT EXISTS role            TEXT    NOT NULL DEFAULT 'rpc_worker',
    ADD COLUMN IF NOT EXISTS endpoint        TEXT    NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS gpus            JSONB   NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS vram_total_mb   INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS gpu_count       INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS model_cached    BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS rpc_backends    JSONB   NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS draining        BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS state           TEXT    NOT NULL DEFAULT 'active',
    ADD COLUMN IF NOT EXISTS source          TEXT    NOT NULL DEFAULT 'odoo',
    ADD COLUMN IF NOT EXISTS last_metrics    JSONB   NOT NULL DEFAULT '{}'::jsonb;

UPDATE nettrades_rpc_node
   SET node_key = odoo_node_id::text
 WHERE node_key IS NULL AND odoo_node_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_rpc_node_node_key ON nettrades_rpc_node(node_key);
CREATE INDEX IF NOT EXISTS idx_rpc_node_state ON nettrades_rpc_node(state);
