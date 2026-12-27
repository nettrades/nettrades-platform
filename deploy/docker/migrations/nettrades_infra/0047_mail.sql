-- =============================================================================
-- 0047_mail.sql - notifications by e-mail (#624)
-- =============================================================================
--   nettrades_mail_server   the organisation's mail server; one row, or none.
--                           The password is not here but in OpenBao, where only
--                           the Connector Gateway can read it. Changes are
--                           recorded in nettrades_connection_change (0037).
--   nettrades_mail_choice   the kinds of notifications that a person wants by
--                           e-mail. Without a row: those of src/core/mail.py
--   nettrades_mail_sent     who has got which notification. A row is there
--                           before the mail leaves, so that nobody gets it
--                           twice: 'sending' stays when nobody knows whether
--                           the server has taken it. It goes with the
--                           notification.
--
-- Expand only (ADR-041): new tables.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_mail_server (
    only_one        BOOLEAN     PRIMARY KEY DEFAULT true CHECK (only_one),
    host            TEXT        NOT NULL CHECK (length(host) BETWEEN 1 AND 253),
    port            INTEGER     NOT NULL CHECK (port BETWEEN 1 AND 65535),
    security        TEXT        NOT NULL CHECK (security IN ('starttls', 'tls')),
    username        TEXT        NOT NULL DEFAULT '',
    place           TEXT        NOT NULL CHECK (place IN ('own', 'cloud')),
    sender          TEXT        NOT NULL CHECK (length(sender) BETWEEN 3 AND 254),
    sender_name     TEXT        NOT NULL DEFAULT '' CHECK (length(sender_name) <= 100),
    enabled         BOOLEAN     NOT NULL DEFAULT false,
    status          TEXT        NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'failed')),
    last_test_at    TIMESTAMPTZ,
    last_test_error TEXT        NOT NULL DEFAULT '',
    changed_by      TEXT        NOT NULL,
    changed_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_mail_choice (
    principal_id TEXT        PRIMARY KEY REFERENCES nettrades_principal (principal_id),
    kinds        TEXT[]      NOT NULL CHECK (cardinality(kinds) <= 100),
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_mail_sent (
    notification_id TEXT        NOT NULL
        REFERENCES nettrades_notification (notification_id) ON DELETE CASCADE,
    principal_id    TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    state           TEXT        NOT NULL DEFAULT 'sending'
                                CHECK (state IN ('sending', 'sent', 'refused')),
    at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (notification_id, principal_id)
);
CREATE INDEX IF NOT EXISTS nettrades_mail_sent_principal
    ON nettrades_mail_sent (principal_id);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_mail_server', 'nettrades_mail_choice',
                             'nettrades_mail_sent'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;
