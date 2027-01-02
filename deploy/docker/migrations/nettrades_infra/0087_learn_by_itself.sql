-- =============================================================================
-- FILE: deploy/docker/migrations/nettrades_infra/0087_learn_by_itself.sql
-- PURPOSE:
--   The loop goes round by itself (#239, ADR-039; src/core/learning_rounds.py): the
--   administrators hear when a workspace has enough new answers of experts, and, if
--   they turned that on, the platform trains and compares with them outside the
--   working hours. One row for each workspace: when they were told, and the training
--   that is on its way now. Its names and numbers only, never a text.
--
--   Expand only (ADR-041): one new table.
-- SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
-- Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_learning_round (
    workspace_id TEXT        PRIMARY KEY REFERENCES nettrades_workspace (workspace_id),
    told_at      TIMESTAMPTZ,
    -- The training that the platform has started, until the experts have its answers.
    training     TEXT,
    started_at   TIMESTAMPTZ,
    CHECK ((training IS NULL) = (started_at IS NULL))
);

ALTER TABLE nettrades_learning_round ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_learning_round FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_learning_round;
CREATE POLICY application ON nettrades_learning_round
    TO nettrades_app, nettrades_migrate USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_learning_round FROM nettrades_workspace_scope;
