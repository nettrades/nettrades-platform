-- =============================================================================
-- 0087_compare_models.sql - a new model against the one in use (#239, ADR-039)
-- =============================================================================
--   nettrades_comparison         one for each model that learned from experts: how
--                                far it is, and which model it is compared with
--   nettrades_comparison_answer  a question that was kept back, what each of the
--                                two answered, and which answer the expert found
--                                better. The two texts are deleted with the verdict
--
-- src/core/comparison.py has the steps and the rule. Expand only (ADR-041): new
-- tables.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_comparison (
    name     TEXT        PRIMARY KEY REFERENCES nettrades_learned_model (name),
    state    TEXT        NOT NULL DEFAULT 'server'
                         CHECK (state IN ('server', 'coordinator', 'experts', 'failed')),
    why      TEXT        NOT NULL DEFAULT '',
    in_use   TEXT,
    general  JSONB       NOT NULL DEFAULT '{}'::jsonb,
    asked_by TEXT        NOT NULL,
    asked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_comparison_answer (
    name          TEXT    NOT NULL
                  REFERENCES nettrades_comparison (name) ON DELETE CASCADE,
    item_id       TEXT    NOT NULL REFERENCES nettrades_review_item (item_id),
    judge         TEXT    NOT NULL,
    trained       TEXT,
    in_use        TEXT,
    trained_first BOOLEAN NOT NULL DEFAULT random() < 0.5,
    better        TEXT    CHECK (better IN ('trained', 'in_use', 'both', 'neither')),
    judged_at     TIMESTAMPTZ,
    PRIMARY KEY (name, item_id)
);
-- What an expert still has to judge.
CREATE INDEX IF NOT EXISTS nettrades_comparison_answer_judge
    ON nettrades_comparison_answer (judge) WHERE better IS NULL;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_comparison',
                             'nettrades_comparison_answer'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;
