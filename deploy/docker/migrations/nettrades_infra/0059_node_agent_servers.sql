-- =============================================================================
-- 0059_node_agent_servers.sql: which programs with tools people may add on
-- the organisation's NODEs (#646, ADR-050)
-- =============================================================================
-- Adds agent_servers to the NODE policy (0005). Sent to every enrolled NODE
-- with each heartbeat answer. The assistant there can use only the programs
-- (MCP servers) in this list, with exactly these arguments, after the person
-- approved the program and its tools:
--
--   [{"command": "/opt/notes/notes-server", "args": ["--read-only"]}]
--
-- Empty at first: none. node_policy.py checks the list. Expand only (ADR-041):
-- the previous release names its columns, so an update by it leaves this as
-- it was.
-- =============================================================================

ALTER TABLE nettrades_node_policy
    ADD COLUMN IF NOT EXISTS agent_servers JSONB NOT NULL DEFAULT '[]'
        CONSTRAINT nettrades_node_policy_agent_servers_check
        CHECK (jsonb_typeof(agent_servers) = 'array'
               AND pg_column_size(agent_servers) <= 32768);
