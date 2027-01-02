-- =============================================================================
-- 0091_workflows.sql: workflows, and what their runs did (#977, ADR-042)
-- =============================================================================
--   nettrades_assistant.steps   this assistant is a workflow: its versions hold
--                               steps. A list asks for the one kind or the other
--   nettrades_workflow_run      one row for each time that somebody runs one: who,
--                               which version, and how it ended. given is what they
--                               filled in, encrypted
--   nettrades_workflow_step     what each step of a run gave, encrypted. place is
--                               the step with the number of each loop around it, so
--                               a step that begins again after a crash finds what
--                               it did before
--
-- Only the person who began a run sees it: what its steps read is what that person
-- may read. src/core/workflow_runs.py does the work.
--
-- Expand only (ADR-041): a column with a constant default, and new tables.
-- =============================================================================

ALTER TABLE nettrades_assistant ADD COLUMN IF NOT EXISTS steps BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS nettrades_workflow_run (
    run_id       TEXT        PRIMARY KEY CHECK (run_id ~ '^wfr_[0-9A-HJKMNP-TV-Z]{26}$'),
    assistant_id TEXT        NOT NULL REFERENCES nettrades_assistant (assistant_id) ON DELETE CASCADE,
    version      INTEGER     NOT NULL CHECK (version >= 1),
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    state        TEXT        NOT NULL DEFAULT 'queued'
                 CHECK (state IN ('queued', 'running', 'held', 'done', 'failed', 'stopped')),
    why          TEXT        NOT NULL DEFAULT '',
    why_step     TEXT        NOT NULL DEFAULT '',
    key_id       TEXT        NOT NULL REFERENCES nettrades_file_key (key_id),
    given        BYTEA       NOT NULL,
    begun_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at     TIMESTAMPTZ
);
-- A person's runs, the newest first, and how many of them haven't ended.
CREATE INDEX IF NOT EXISTS nettrades_workflow_run_person
    ON nettrades_workflow_run (principal_id, workspace_id, run_id DESC);
CREATE INDEX IF NOT EXISTS nettrades_workflow_run_open
    ON nettrades_workflow_run (principal_id, begun_at) WHERE ended_at IS NULL;
-- What is old, and what goes with a workflow.
CREATE INDEX IF NOT EXISTS nettrades_workflow_run_ended
    ON nettrades_workflow_run (ended_at) WHERE ended_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_workflow_run_of
    ON nettrades_workflow_run (assistant_id);

CREATE TABLE IF NOT EXISTS nettrades_workflow_step (
    run_id   TEXT        NOT NULL REFERENCES nettrades_workflow_run (run_id) ON DELETE CASCADE,
    place    TEXT        NOT NULL,
    number   BIGINT      GENERATED ALWAYS AS IDENTITY,
    step     TEXT        NOT NULL,
    state    TEXT        NOT NULL CHECK (state IN ('running', 'done', 'failed', 'stopped')),
    why      TEXT        NOT NULL DEFAULT '',
    result   BYTEA,
    took_ms  INTEGER     NOT NULL DEFAULT 0,
    ended_at TIMESTAMPTZ,
    PRIMARY KEY (run_id, place)
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_workflow_run', 'nettrades_workflow_step'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;

DROP POLICY IF EXISTS person_scope ON nettrades_workflow_run;
CREATE POLICY person_scope ON nettrades_workflow_run TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true)
           AND principal_id = current_setting('nettrades.principal_id', true));
GRANT SELECT, INSERT, UPDATE ON nettrades_workflow_run TO nettrades_workspace_scope;
-- The rows of nettrades_workflow_run that count here are those of the policy above.
DROP POLICY IF EXISTS person_scope ON nettrades_workflow_step;
CREATE POLICY person_scope ON nettrades_workflow_step TO nettrades_workspace_scope
    USING (EXISTS (SELECT 1 FROM nettrades_workflow_run r
                    WHERE r.run_id = nettrades_workflow_step.run_id));
GRANT SELECT ON nettrades_workflow_step TO nettrades_workspace_scope;
