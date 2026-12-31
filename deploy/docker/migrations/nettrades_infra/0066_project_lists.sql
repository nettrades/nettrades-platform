-- =============================================================================
-- 0066_project_lists.sql - the lists of projects are found quickly (#281)
-- =============================================================================
--   Indexes for the columns of 0065_projects.sql on tables that people are
--   using. An online file: it is applied while they read and write, and goes on
--   after an interruption (see the README beside this folder).
-- =============================================================================

-- The lists: of the workspace's own files, and of those of a project.
CREATE INDEX CONCURRENTLY IF NOT EXISTS nettrades_file_no_project
    ON nettrades_file (workspace_id, file_id DESC) WHERE state = 'ready' AND project_id IS NULL;
CREATE INDEX CONCURRENTLY IF NOT EXISTS nettrades_file_project
    ON nettrades_file (project_id, file_id DESC) WHERE project_id IS NOT NULL;
-- A person's chats in one project, the last one first.
CREATE INDEX CONCURRENTLY IF NOT EXISTS nettrades_conversation_project
    ON nettrades_conversation (principal_id, project_id, changed_at DESC, conversation_id DESC)
    WHERE deleted_at IS NULL AND project_id IS NOT NULL;
