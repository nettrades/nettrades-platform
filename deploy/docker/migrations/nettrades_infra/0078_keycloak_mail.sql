-- =============================================================================
-- 0078_keycloak_mail.sql - Keycloak sends with the organisation's mail server (#624)
-- =============================================================================
--   nettrades_keycloak_mail   one row: which version of the mail settings
--                             Keycloak has. A program on the server hands them
--                             over (scripts/keycloak-mail-console.py) and says
--                             how it went (src/core/keycloak_mail.py). There is
--                             no password here.
--
-- Who changed the mail server is in nettrades_connection_change (0037), so this
-- table has no record of changes of its own.
--
-- Expand only (ADR-041): a new table.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_keycloak_mail (
    only_one   BOOLEAN     PRIMARY KEY DEFAULT true CHECK (only_one),
    seen_at    TIMESTAMPTZ,                       -- the program came last
    applied    TEXT        NOT NULL DEFAULT '',   -- the version Keycloak has
    applied_at TIMESTAMPTZ,
    tried      TEXT        NOT NULL DEFAULT '',   -- the version that failed
    tried_at   TIMESTAMPTZ,
    why        TEXT        NOT NULL DEFAULT '' CHECK (length(why) <= 40)
);
INSERT INTO nettrades_keycloak_mail (only_one) VALUES (true) ON CONFLICT DO NOTHING;

ALTER TABLE nettrades_keycloak_mail ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_keycloak_mail FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_keycloak_mail;
CREATE POLICY application ON nettrades_keycloak_mail TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_keycloak_mail FROM nettrades_workspace_scope;
