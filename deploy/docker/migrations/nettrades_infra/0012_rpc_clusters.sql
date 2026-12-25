-- =============================================================================
-- 0012_rpc_clusters.sql: RPC clusters are the Coordinator's own records
-- (issue #24, ADR-020, ADR-024, ADR-043)
-- =============================================================================
-- An RPC cluster splits one model across GPU workers (ADR-024). Until now its
-- settings lived in Odoo (gpu.cluster) and this table held only the
-- scheduler's copy of the last layer assignment. From this migration the
-- Coordinator owns the cluster: an administrator creates and changes it
-- through the Coordinator API (/rpc-clusters, cluster_store.py), and the
-- scheduler and the supervisor read it here, with Odoo stopped or removed.
--
--   nettrades_rpc_cluster         gains the settings the scheduler and the
--                                 supervisor read: the failover choices and
--                                 the WireGuard mesh subnet. The operational
--                                 mode is still the outer limit on every
--                                 failover choice (operational_mode.py).
--   nettrades_rpc_node.cluster_id the cluster a GPU worker belongs to (0001).
--                                 Removing a cluster now clears it instead of
--                                 deleting the worker's row.
--   nettrades_rpc_cluster_change  one row per change, written in the same
--                                 transaction as the change.
--
-- Expand only (ADR-041): new columns have defaults, odoo_cluster_id becomes
-- optional, and the foreign key keeps the rows it used to delete. The
-- previous release does not write this table, so it keeps working.
-- =============================================================================

ALTER TABLE nettrades_rpc_cluster ALTER COLUMN odoo_cluster_id DROP NOT NULL;

UPDATE nettrades_rpc_cluster
   SET name = 'cluster-' || id
 WHERE name IS NULL OR btrim(name) = '';

ALTER TABLE nettrades_rpc_cluster
    ALTER COLUMN name SET NOT NULL,
    ADD COLUMN IF NOT EXISTS allow_dynamo_fallback       BOOLEAN     NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS allow_rpc_partial_fallback  BOOLEAN     NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS allow_marketplace_fallback  BOOLEAN     NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS allow_external_api_fallback BOOLEAN     NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS external_api_provider       TEXT        NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS external_api_model          TEXT        NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS wireguard_mesh_subnet       TEXT        NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS created_by                  TEXT        NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS changed_by                  TEXT        NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS created_at                  TIMESTAMPTZ NOT NULL DEFAULT now();

ALTER TABLE nettrades_rpc_cluster
    DROP CONSTRAINT IF EXISTS nettrades_rpc_cluster_name_length,
    ADD CONSTRAINT nettrades_rpc_cluster_name_length
        CHECK (length(btrim(name)) BETWEEN 1 AND 100);

CREATE UNIQUE INDEX IF NOT EXISTS uq_rpc_cluster_name
    ON nettrades_rpc_cluster (lower(name));

-- The worker's row is the Coordinator's record of a NODE (0002, 0003): it
-- must outlive the cluster it was in. 0001 created the key ON DELETE CASCADE
-- without a name, so find it by its column.
DO $$
DECLARE
    c TEXT;
BEGIN
    FOR c IN
        SELECT con.conname
          FROM pg_constraint con
          JOIN pg_attribute att
            ON att.attrelid = con.conrelid AND att.attnum = ANY (con.conkey)
         WHERE con.conrelid = 'nettrades_rpc_node'::regclass
           AND con.contype = 'f'
           AND att.attname = 'cluster_id'
    LOOP
        EXECUTE format('ALTER TABLE nettrades_rpc_node DROP CONSTRAINT %I', c);
    END LOOP;
END
$$;

ALTER TABLE nettrades_rpc_node
    ADD CONSTRAINT nettrades_rpc_node_cluster_id_fkey
        FOREIGN KEY (cluster_id) REFERENCES nettrades_rpc_cluster (id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_rpc_node_cluster ON nettrades_rpc_node (cluster_id);

CREATE TABLE IF NOT EXISTS nettrades_rpc_cluster_change (
    id          BIGSERIAL   PRIMARY KEY,
    cluster_id  INTEGER     NOT NULL,
    action      TEXT        NOT NULL
                            CHECK (action IN ('create', 'update', 'members', 'assignment', 'delete')),
    detail      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by  TEXT        NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_rpc_cluster_change_cluster
    ON nettrades_rpc_cluster_change (cluster_id, changed_at DESC);
