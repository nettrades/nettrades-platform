-- =============================================================================
-- 0057_node_agent_tools.sql: whether the assistant on a NODE may look into
-- folders of the computer (#645, ADR-050 decision 6)
-- =============================================================================
-- Adds agent_tools to the NODE policy (0005). Sent to every enrolled NODE with
-- each heartbeat answer. With true, a person can choose folders of their
-- computer that a model there may list, read and search. False at first.
--
-- Expand only (ADR-041): the previous release names its columns, so an update
-- by it leaves this as it was.
-- =============================================================================

ALTER TABLE nettrades_node_policy
    ADD COLUMN IF NOT EXISTS agent_tools BOOLEAN NOT NULL DEFAULT false;
