-- =============================================================================
-- 0030_ratings.sql - whether an answer helped (#238, ADR-039)
-- =============================================================================
--   nettrades_answer_rating    an answer of a model, by the person who got it.
--                              It is about a request in
--                              nettrades_inference_request.
--   nettrades_review_rating    an answer of an expert, by who asked and by
--                              colleagues who found it
--   nettrades_reputation       what the ratings of an expert's answers in a
--                              subject add up to. Older ones count for less.
--                              good and bad are as of as_of.
--
-- None of them has what was asked or answered. src/core/ratings.py does the
-- work. The role nettrades_workspace_scope sees none of these tables.
--
-- Expand only (ADR-041): new tables.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_answer_rating (
    request_id   TEXT        PRIMARY KEY CHECK (request_id ~ '^req_[0-9a-f]{32}$'),
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    workspace_id TEXT        REFERENCES nettrades_workspace (workspace_id),
    model        TEXT        NOT NULL,
    helpful      BOOLEAN     NOT NULL,
    reason       TEXT        CHECK (reason IN ('wrong', 'outdated', 'incomplete',
                                               'unclear', 'refused', 'other')),
    rated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (reason IS NULL OR NOT helpful)
);
CREATE INDEX IF NOT EXISTS nettrades_answer_rating_at
    ON nettrades_answer_rating (rated_at) INCLUDE (model, helpful, reason);

CREATE TABLE IF NOT EXISTS nettrades_review_rating (
    item_id      TEXT        NOT NULL REFERENCES nettrades_review_item (item_id),
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    field_id     TEXT        NOT NULL REFERENCES nettrades_review_field (field_id),
    expert       TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    helpful      BOOLEAN     NOT NULL,
    rated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, principal_id),
    CHECK (expert <> principal_id)
);
CREATE INDEX IF NOT EXISTS nettrades_review_rating_expert
    ON nettrades_review_rating (expert, field_id) INCLUDE (helpful);

CREATE TABLE IF NOT EXISTS nettrades_reputation (
    field_id     TEXT             NOT NULL REFERENCES nettrades_review_field (field_id),
    principal_id TEXT             NOT NULL REFERENCES nettrades_principal (principal_id),
    good         DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (good >= 0),
    bad          DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (bad >= 0),
    as_of        TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (field_id, principal_id)
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_answer_rating', 'nettrades_review_rating',
                             'nettrades_reputation'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;
