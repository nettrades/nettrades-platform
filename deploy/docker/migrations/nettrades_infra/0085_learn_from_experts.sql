-- =============================================================================
-- 0085_learn_from_experts.sql - examples from the answers of experts (#239)
-- =============================================================================
--   nettrades_training_examples.workspace_id  set for a set of expert answers.
--                                Its texts aren't copied: content stays empty
--   nettrades_training_example_item  which answers a set holds, and whether each
--                                is learned or kept back to ask the new model
--   nettrades_learned_model      a model that learned from them answers only the
--                                people of their workspace (ADR-039,
--                                src/core/model_rules.py). A name stays here for
--                                good: nobody knows where its file was copied to
--   nettrades_learned_item       from which answers, so that one that is taken
--                                back stops the model, and which questions were
--                                kept back to ask it
--
-- Who takes a permission back, objects, or deletes a question changes one row of
-- nettrades_review_item, and every later training is without it at once
-- (src/core/learning.py).
--
-- Expand only (ADR-041): one more column and three tables. The index that finds the
-- answers that may be learned from is 0086, because it is made while people work.
-- =============================================================================

ALTER TABLE nettrades_training_examples ADD COLUMN IF NOT EXISTS workspace_id TEXT
    REFERENCES nettrades_workspace (workspace_id);

CREATE TABLE IF NOT EXISTS nettrades_training_example_item (
    examples_id TEXT    NOT NULL
                REFERENCES nettrades_training_examples (id) ON DELETE CASCADE,
    item_id     TEXT    NOT NULL REFERENCES nettrades_review_item (item_id),
    learned     BOOLEAN NOT NULL,
    PRIMARY KEY (examples_id, item_id)
);

CREATE TABLE IF NOT EXISTS nettrades_learned_model (
    name         TEXT        PRIMARY KEY,
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    experts      BOOLEAN     NOT NULL, -- from their answers, and not from a file
    learned_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_learned_item (
    name    TEXT    NOT NULL REFERENCES nettrades_learned_model (name),
    item_id TEXT    NOT NULL REFERENCES nettrades_review_item (item_id),
    learned BOOLEAN NOT NULL,
    PRIMARY KEY (name, item_id)
);

-- Every replica knows it at once, as it does the rules for the models (0024).
CREATE OR REPLACE TRIGGER announce_change
    AFTER INSERT OR UPDATE OR DELETE ON nettrades_learned_model
    FOR EACH STATEMENT EXECUTE FUNCTION nettrades_announce_change('model_rule');

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_training_example_item',
                             'nettrades_learned_model',
                             'nettrades_learned_item'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;
