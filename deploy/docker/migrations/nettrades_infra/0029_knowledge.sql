-- =============================================================================
-- 0029_knowledge.sql - what a workspace knows and can find again (#238, #281)
-- =============================================================================
--   nettrades_passage   a text that the members of a workspace can find, with
--                       where it comes from. For now: what an expert answered
--                       (nettrades_review_item). It is made and removed in the
--                       same transaction as what it comes from.
--
-- words holds what a passage is found by: its words, their stems, pairs of
-- characters for languages that don't put spaces between words, and the ID of
-- its workspace. With the ID in the same index, a search only looks at the
-- passages of one workspace, however many there are in all. asked_words is the
-- same for the question alone, and asked_count its number of words that say
-- something. src/core/knowledge.py makes both.
--
-- Row-Level Security shows the role nettrades_workspace_scope the passages of
-- its own workspace only.
--
-- On a question to an expert: share is whether colleagues may find it, and
-- expert_objected_at is the objection of who answered. objected_at is the one
-- of who asked.
--
-- Expand only (ADR-041): a new table and two new columns.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_passage (
    source       TEXT        NOT NULL CHECK (source IN ('review')),
    source_id    TEXT        NOT NULL CHECK (length(source_id) BETWEEN 1 AND 100),
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    question     TEXT        NOT NULL CHECK (length(question) <= 50000),
    answer       TEXT        NOT NULL CHECK (length(answer) <= 100000),
    author       TEXT        NOT NULL,
    made_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    asked_count  INTEGER     NOT NULL,
    asked_words  TSVECTOR    NOT NULL,
    words        TSVECTOR    NOT NULL,
    PRIMARY KEY (source, source_id)
);
CREATE INDEX IF NOT EXISTS nettrades_passage_words ON nettrades_passage USING gin (words);
CREATE INDEX IF NOT EXISTS nettrades_passage_workspace
    ON nettrades_passage (workspace_id, made_at DESC);

ALTER TABLE nettrades_passage ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_passage FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_passage;
CREATE POLICY application ON nettrades_passage TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_passage FROM nettrades_workspace_scope;
GRANT SELECT ON nettrades_passage TO nettrades_workspace_scope;
DROP POLICY IF EXISTS workspace_scope ON nettrades_passage;
CREATE POLICY workspace_scope ON nettrades_passage
    FOR SELECT TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true));

ALTER TABLE nettrades_review_item
    ADD COLUMN IF NOT EXISTS share BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS expert_objected_at TIMESTAMPTZ;
