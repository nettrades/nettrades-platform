-- =============================================================================
-- 0055_session_rating.sql - how a session went: bad, fine or good (#609)
-- =============================================================================
--   nettrades_session_rating   what somebody said about a session in the chat,
--                              with the models that answered in it and the
--                              version of the platform. Never what was asked or
--                              answered, nor which conversation it was.
--   nettrades_session_ask      for each person: when they were asked last,
--                              whether they may still answer, and whether they
--                              want to be asked at all
--
-- src/core/ratings.py does the work. The role nettrades_workspace_scope sees
-- neither.
--
-- Expand only (ADR-041): new tables.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_session_rating (
    id           BIGSERIAL   PRIMARY KEY,
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    workspace_id TEXT        REFERENCES nettrades_workspace (workspace_id),
    rating       TEXT        NOT NULL CHECK (rating IN ('bad', 'fine', 'good')),
    models       TEXT[]      NOT NULL CHECK (cardinality(models) BETWEEN 1 AND 50),
    -- '' while no updater has said which version is installed.
    version      TEXT        NOT NULL CHECK (length(version) <= 100),
    rated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_session_rating_at
    ON nettrades_session_rating (rated_at);
CREATE INDEX IF NOT EXISTS nettrades_session_rating_person
    ON nettrades_session_rating (principal_id);

CREATE TABLE IF NOT EXISTS nettrades_session_ask (
    principal_id TEXT        PRIMARY KEY REFERENCES nettrades_principal (principal_id),
    wanted       BOOLEAN     NOT NULL DEFAULT true,
    asked_at     TIMESTAMPTZ,
    open         BOOLEAN     NOT NULL DEFAULT false
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_session_rating', 'nettrades_session_ask'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;
