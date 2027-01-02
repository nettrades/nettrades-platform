-- =============================================================================
-- 0090_web_conversations.sql: chats that search the web (#283)
-- =============================================================================
--   nettrades_conversation.web   this chat may search the web. It is said when the
--                                chat is made and never changes, and no document,
--                                memory, project or connected system gets into it
--                                (src/core/conversations.py)
--
-- So what an organisation has inside and what comes from the web never meet in one
-- chat, whatever a page or a model says.
--
-- Expand only (ADR-041): a constant default doesn't rewrite the table, and for the
-- previous release every chat is one that doesn't search.
-- =============================================================================

ALTER TABLE nettrades_conversation
    ADD COLUMN IF NOT EXISTS web BOOLEAN NOT NULL DEFAULT false;
