-- =============================================================================
-- 0074_assistants_for_everybody.sql: an administrator offers an assistant to
--                                    the whole organisation (#288)
-- =============================================================================
--   nettrades_assistant.offered   the version that everybody may use, in every
--                                 workspace; none when it is only for its own.
--                                 It is exactly the version that an
--                                 administrator has looked at: a newer one is
--                                 used in its own workspace, and elsewhere only
--                                 after it has been offered too.
--
-- In another workspace an offered assistant can be read, in that version, and
-- nothing about it can be changed. Only one that is shared with its own
-- workspace is offered, so that taking it back there takes it back everywhere.
-- src/core/assistants.py does the work. The index is in 0075.
--
-- Expand only (ADR-041): a column that can be empty.
-- =============================================================================

ALTER TABLE nettrades_assistant ADD COLUMN IF NOT EXISTS offered INTEGER;
ALTER TABLE nettrades_assistant
    DROP CONSTRAINT IF EXISTS nettrades_assistant_offered_is_shared;
ALTER TABLE nettrades_assistant
    ADD CONSTRAINT nettrades_assistant_offered_is_shared
    CHECK (offered IS NULL OR shared = 'workspace') NOT VALID;

-- To look at, from every workspace. What changes a row still needs the policy
-- person_scope of 0061, which is for the assistant's own workspace.
DROP POLICY IF EXISTS offered ON nettrades_assistant;
CREATE POLICY offered ON nettrades_assistant FOR SELECT TO nettrades_workspace_scope
    USING (offered IS NOT NULL);

-- All versions in its own workspace, and elsewhere the offered one.
DROP POLICY IF EXISTS person_scope ON nettrades_assistant_version;
CREATE POLICY person_scope ON nettrades_assistant_version TO nettrades_workspace_scope
    USING (EXISTS (SELECT 1 FROM nettrades_assistant a
                    WHERE a.assistant_id = nettrades_assistant_version.assistant_id
                      AND a.workspace_id = current_setting('nettrades.workspace_id', true)));
DROP POLICY IF EXISTS offered ON nettrades_assistant_version;
CREATE POLICY offered ON nettrades_assistant_version FOR SELECT TO nettrades_workspace_scope
    USING (EXISTS (SELECT 1 FROM nettrades_assistant a
                    WHERE a.assistant_id = nettrades_assistant_version.assistant_id
                      AND a.offered = nettrades_assistant_version.version));
