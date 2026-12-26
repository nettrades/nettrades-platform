-- =============================================================================
-- 0028_people_search.sql - find a person by name or e-mail address (#238)
-- =============================================================================
-- For src/core/identity/people.py: a screen finds a person by the start of any
-- word of their name, or of the address they were invited with, also among
-- millions. PostgreSQL's own full-text index does it, with no extension.
--
-- Expand only (ADR-041): indexes.
-- =============================================================================

CREATE INDEX IF NOT EXISTS nettrades_principal_words
    ON nettrades_principal USING gin (to_tsvector('simple', display_name))
    WHERE kind = 'user';
CREATE INDEX IF NOT EXISTS nettrades_principal_by_name
    ON nettrades_principal (lower(display_name) COLLATE "C", principal_id)
    WHERE kind = 'user';
CREATE INDEX IF NOT EXISTS nettrades_invitation_accepted_email
    ON nettrades_invitation (email text_pattern_ops)
    WHERE accepted_by IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_invitation_accepted_by
    ON nettrades_invitation (accepted_by)
    WHERE accepted_by IS NOT NULL;
