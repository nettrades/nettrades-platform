-- =============================================================================
-- 0038_documents.sql - finding passages in documents (#281)
-- =============================================================================
--   nettrades_document         a row for each uploaded document: whether its
--                              text is read, and how many passages it has
--   nettrades_document_part    its passages. The text is encrypted with a key
--                              that comes from the files' key, as the file is.
--                              words holds what it is found by: its words and
--                              their stems, each as a keyed hash (HMAC) that
--                              is different in every workspace
--   nettrades_document_vector  what each passage means, as 512 numbers
--
-- src/core/document_search.py makes and reads them.
--
-- The passages are partitioned by the workspace, so a search reads one of 16
-- parts, and so do the clean-up and the building of an index. A small
-- workspace is compared passage by passage, which finds every one; the HNSW
-- index is for large ones.
--
-- A row goes with its document (ON DELETE CASCADE), and the document in the
-- same transaction in which its file is hidden.
--
-- Row-Level Security shows the role nettrades_workspace_scope its own
-- workspace only.
--
-- Expand only (ADR-041): new tables.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS nettrades_document (
    file_id      TEXT        PRIMARY KEY REFERENCES nettrades_file (file_id) ON DELETE CASCADE,
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    -- waiting: its text isn't read yet; ready: it can be found; failed: it
    -- can't be read, and reason says why.
    state        TEXT        NOT NULL DEFAULT 'waiting'
                             CHECK (state IN ('waiting', 'ready', 'failed')),
    reason       TEXT        NOT NULL DEFAULT '' CHECK (length(reason) <= 300),
    parts        INTEGER     NOT NULL DEFAULT 0 CHECK (parts >= 0),
    -- Pages without text, and whether the end was too much to read.
    without_text INTEGER     NOT NULL DEFAULT 0,
    cut          BOOLEAN     NOT NULL DEFAULT false,
    -- The model whose vectors all its passages have; '': not yet.
    embedded_by  TEXT        NOT NULL DEFAULT '',
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, file_id)
);
-- What still needs vectors.
CREATE INDEX IF NOT EXISTS nettrades_document_embedded
    ON nettrades_document (workspace_id, file_id, embedded_by) WHERE state = 'ready';
-- What isn't read yet.
CREATE INDEX IF NOT EXISTS nettrades_document_waiting
    ON nettrades_document (changed_at) WHERE state = 'waiting';

CREATE TABLE IF NOT EXISTS nettrades_document_part (
    workspace_id TEXT     NOT NULL,
    file_id      TEXT     NOT NULL,
    number       INTEGER  NOT NULL,
    sealed       BYTEA    NOT NULL,
    word_count   INTEGER  NOT NULL,
    words        TSVECTOR NOT NULL,
    PRIMARY KEY (workspace_id, file_id, number),
    FOREIGN KEY (workspace_id, file_id)
        REFERENCES nettrades_document (workspace_id, file_id) ON DELETE CASCADE
) PARTITION BY HASH (workspace_id);

CREATE TABLE IF NOT EXISTS nettrades_document_vector (
    workspace_id TEXT         NOT NULL,
    file_id      TEXT         NOT NULL,
    number       INTEGER      NOT NULL,
    embedding    HALFVEC(512) NOT NULL,
    PRIMARY KEY (workspace_id, file_id, number),
    FOREIGN KEY (workspace_id, file_id)
        REFERENCES nettrades_document (workspace_id, file_id) ON DELETE CASCADE
) PARTITION BY HASH (workspace_id);

DO $$
DECLARE t TEXT; n INTEGER;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_document_part', 'nettrades_document_vector'] LOOP
        FOR n IN 0..15 LOOP
            EXECUTE format('CREATE TABLE IF NOT EXISTS %I PARTITION OF %I'
                           ' FOR VALUES WITH (MODULUS 16, REMAINDER %s)',
                           t || '_h' || to_char(n, 'FM00'), t, n);
        END LOOP;
    END LOOP;
END
$$;

CREATE INDEX IF NOT EXISTS nettrades_document_part_words
    ON nettrades_document_part USING gin (words);
CREATE INDEX IF NOT EXISTS nettrades_document_vector_near
    ON nettrades_document_vector USING hnsw (embedding halfvec_ip_ops);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_document', 'nettrades_document_part',
                             'nettrades_document_vector'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
        EXECUTE format('DROP POLICY IF EXISTS workspace_scope ON %I', t);
        EXECUTE format('CREATE POLICY workspace_scope ON %I TO nettrades_workspace_scope'
                       ' USING (workspace_id = current_setting(''nettrades.workspace_id'', true))'
                       ' WITH CHECK (workspace_id = current_setting(''nettrades.workspace_id'', true))', t);
    END LOOP;
END
$$;
GRANT SELECT, INSERT, DELETE ON nettrades_document TO nettrades_workspace_scope;
GRANT SELECT ON nettrades_document_part TO nettrades_workspace_scope;
