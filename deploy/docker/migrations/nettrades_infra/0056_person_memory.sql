-- =============================================================================
-- 0056_person_memory.sql - what the assistant remembers about a person (#282)
-- =============================================================================
--   nettrades_workspace.memory_allowed  whether the people of a workspace may
--                                       have a memory there. Off until an
--                                       administrator allows it.
--   nettrades_memory_choice             who turned their memory on, in which
--                                       workspace. No row: off.
--   nettrades_memory                    a row for each thing that is remembered
--                                       about one person in one workspace. The
--                                       text is encrypted; mark is a keyed hash
--                                       of it, so that nothing is there twice.
--
-- src/core/memories.py does the work. Both tables are only for the person in
-- nettrades.principal_id and the workspace in nettrades.workspace_id:
-- Row-Level Security shows the role nettrades_workspace_scope nothing else.
-- What a person deletes is gone at once. The record of it, how many and never
-- what, is in nettrades_conversation_change.
--
-- Expand only (ADR-041): a new column and new tables.
-- =============================================================================

ALTER TABLE nettrades_workspace
    ADD COLUMN IF NOT EXISTS memory_allowed BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS nettrades_memory_choice (
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    wanted       BOOLEAN     NOT NULL,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (principal_id, workspace_id)
);

CREATE TABLE IF NOT EXISTS nettrades_memory (
    principal_id    TEXT        NOT NULL,
    workspace_id    TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    memory_id       TEXT        NOT NULL CHECK (memory_id ~ '^mem_[0-9A-HJKMNP-TV-Z]{26}$'),
    key_id          TEXT        NOT NULL REFERENCES nettrades_file_key (key_id),
    sealed          BYTEA       NOT NULL,
    mark            BYTEA       NOT NULL CHECK (length(mark) = 32),
    -- Where it comes from: the person wrote it down, or uploaded it.
    source          TEXT        NOT NULL CHECK (source IN ('person', 'upload')),
    -- The conversation that it was noted in, which can be gone by now.
    conversation_id TEXT        CHECK (conversation_id ~ '^cnv_[0-9A-HJKMNP-TV-Z]{26}$'),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (principal_id, workspace_id, memory_id),
    UNIQUE (principal_id, workspace_id, mark)
) PARTITION BY HASH (principal_id);

DO $$
DECLARE t TEXT; n INTEGER;
BEGIN
    FOR n IN 0..31 LOOP
        EXECUTE format('CREATE TABLE IF NOT EXISTS %I PARTITION OF nettrades_memory'
                       ' FOR VALUES WITH (MODULUS 32, REMAINDER %s)',
                       'nettrades_memory_h' || to_char(n, 'FM00'), n);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['nettrades_memory_choice', 'nettrades_memory'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
        EXECUTE format('DROP POLICY IF EXISTS person_scope ON %I', t);
        EXECUTE format('CREATE POLICY person_scope ON %I TO nettrades_workspace_scope'
                       ' USING (principal_id = current_setting(''nettrades.principal_id'', true)'
                       ' AND workspace_id = current_setting(''nettrades.workspace_id'', true))'
                       ' WITH CHECK (principal_id = current_setting(''nettrades.principal_id'', true)'
                       ' AND workspace_id = current_setting(''nettrades.workspace_id'', true))', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO nettrades_workspace_scope', t);
    END LOOP;
END
$$;
GRANT DELETE ON nettrades_memory TO nettrades_workspace_scope;

ALTER TABLE nettrades_tenancy_change
    DROP CONSTRAINT IF EXISTS nettrades_tenancy_change_action_check;
ALTER TABLE nettrades_tenancy_change
    ADD CONSTRAINT nettrades_tenancy_change_action_check
    CHECK (action IN ('create_tenant', 'create_workspace', 'archive_workspace',
                      'rename_workspace', 'restore_workspace', 'workspace_memory',
                      'create_principal', 'link_identity', 'grant_role', 'remove_role',
                      'add_member', 'remove_member', 'disable_principal',
                      'enable_principal', 'first_password',
                      'create_invitation', 'revoke_invitation', 'accept_invitation',
                      'erase_person', 'person_erased'))
    NOT VALID;
ALTER TABLE nettrades_tenancy_change
    VALIDATE CONSTRAINT nettrades_tenancy_change_action_check;
