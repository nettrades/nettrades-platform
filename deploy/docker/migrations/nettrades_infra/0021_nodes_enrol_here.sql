-- =============================================================================
-- 0021_nodes_enrol_here.sql: every node has enrolled with the Coordinator (#24)
-- =============================================================================
-- NODEs and GPU workers enrol with the Coordinator and send it signed
-- heartbeats (ADR-047), so nettrades_rpc_node has one source. Rows that were
-- copied from Odoo's list (source 'odoo') belong to no enrolled computer:
-- they become inactive and stay in the table. A computer that enrols gets a
-- row of its own.
--
-- odoo_node_id stays: the previous release still reads this table (ADR-041).
-- =============================================================================

UPDATE nettrades_rpc_node
   SET state = 'inactive', updated_at = now()
 WHERE source = 'odoo' AND state = 'active';

ALTER TABLE nettrades_rpc_node ALTER COLUMN source SET DEFAULT 'heartbeat';
