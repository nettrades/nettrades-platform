-- =============================================================================
-- 0058_node_agent_changes.sql: whether the assistant on a NODE may change
-- files after asking the person (#645, ADR-050 decisions 3 and 6)
-- =============================================================================
-- Adds agent_changes to the NODE policy (0005). Sent to every enrolled NODE
-- with each heartbeat answer. With true, a person can allow a model there to
-- propose changes to text files in a folder that they chose; each change is
-- made only after they said yes to it. False at first. It counts only
-- together with agent_tools (0057).
--
-- Expand only (ADR-041): the previous release names its columns, so an update
-- by it leaves this as it was.
-- =============================================================================

ALTER TABLE nettrades_node_policy
    ADD COLUMN IF NOT EXISTS agent_changes BOOLEAN NOT NULL DEFAULT false;
