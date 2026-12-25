-- =============================================================================
-- 0018_model_rule.sql: the administrator decides which model answers (#437,
-- ADR-045 decision 9)
-- =============================================================================
--   nettrades_model_rule (one row for the organisation, with an empty
--   workspace_id, and one for each workspace that has a rule of its own)
--     choice          any, listed, fixed or auto (src/core/model_rules.py).
--     models          the models of a listed or a fixed rule: a JSON list of
--                     names.
--     default_model   the model when a request names none: a name or "auto";
--                     empty for the installation's default.
--     other_models    what happens to a request that names another model:
--                     refuse or use_default.
--     temperature,    what every answer is written with; empty: as the
--     seed            request says.
--     changed_by, changed_at
--   Whether the settings fit together is checked by model_rules.validate.
--
--   nettrades_model_rule_change (one row per change)
--     workspace_id    empty for the organisation. No reference, so the record
--                     outlives the workspace.
--     previous, rule  the rule before and after (JSON); empty: there was none.
--     changed_by, changed_at
--     Written in the same transaction as the change.
--
-- Without a row, people and applications choose the model, as before. Expand
-- only (ADR-041): two new tables, so the previous release keeps working.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_model_rule (
    id            BIGSERIAL        PRIMARY KEY,
    workspace_id  TEXT             REFERENCES nettrades_workspace (workspace_id),
    choice        TEXT             NOT NULL CHECK (choice IN ('any', 'listed', 'fixed', 'auto')),
    models        JSONB            NOT NULL DEFAULT '[]'::jsonb
                                   CHECK (jsonb_typeof(models) = 'array'),
    default_model TEXT             CHECK (length(default_model) <= 200),
    other_models  TEXT             NOT NULL CHECK (other_models IN ('refuse', 'use_default')),
    temperature   DOUBLE PRECISION CHECK (temperature BETWEEN 0 AND 2),
    seed          INTEGER          CHECK (seed >= 0),
    changed_by    TEXT             NOT NULL,
    changed_at    TIMESTAMPTZ      NOT NULL DEFAULT now(),
    CONSTRAINT nettrades_model_rule_one_per_scope
        UNIQUE NULLS NOT DISTINCT (workspace_id)
);

CREATE TABLE IF NOT EXISTS nettrades_model_rule_change (
    id           BIGSERIAL   PRIMARY KEY,
    workspace_id TEXT,
    previous     JSONB,
    rule         JSONB,
    changed_by   TEXT        NOT NULL,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE nettrades_model_rule ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_model_rule FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_model_rule;
CREATE POLICY application ON nettrades_model_rule
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

ALTER TABLE nettrades_model_rule_change ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_model_rule_change FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_model_rule_change;
CREATE POLICY application ON nettrades_model_rule_change
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
