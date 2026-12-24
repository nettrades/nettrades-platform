-- =============================================================================
-- 0016_notification.sql: the Coordinator's notifications, in nettrades_infra
-- instead of Odoo's user.notification (#266, ADR-043 decision 1)
-- =============================================================================
--   nettrades_notification
--     notification_id  ntf_<ULID>.
--     the audience, exactly one of:
--       principal_id   one person or service account;
--       workspace_id   every member of the workspace;
--       roles          every principal holding one of these tenant roles.
--                      NODEs, clusters, the operational mode and providers
--                      belong to the whole Coordinator, not to a workspace,
--                      so their notifications go to roles (admin, operator).
--     kind, severity   from the lists below.
--     title, body      short text from the producer: IDs and names, never a
--                      secret, a prompt or an answer.
--     link             a path on the Coordinator ("/nodes"), never an
--                      address elsewhere.
--
--   nettrades_notification_read
--     one row per principal who has read a notification. A workspace or
--     role notification is read by each member separately.
--
-- Rows older than NETTRADES_NOTIFICATION_DAYS (default 90) are deleted by
-- notifications.prune(); the read rows go with them (ON DELETE CASCADE).
--
-- Row-Level Security is forced. The application's roles see every row; under
-- tenancy.workspace_scope a transaction sees only its workspace's
-- notifications and their read rows.
--
-- Expand only (ADR-041): two new tables. Odoo's user.notification is not
-- copied: there is no data to move.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_notification (
    notification_id TEXT        PRIMARY KEY
        CHECK (notification_id ~ '^ntf_[0-9A-HJKMNP-TV-Z]{26}$'),
    principal_id    TEXT        REFERENCES nettrades_principal (principal_id),
    workspace_id    TEXT        REFERENCES nettrades_workspace (workspace_id),
    roles           TEXT[]
        CHECK (roles IS NULL OR (
            cardinality(roles) BETWEEN 1 AND 7
            AND roles <@ ARRAY['owner', 'admin', 'operator', 'developer',
                               'reviewer', 'member', 'auditor']::TEXT[])),
    kind            TEXT        NOT NULL CHECK (kind IN (
        'node_offline', 'node_online', 'failover', 'mode_changed',
        'provider_failed', 'invitation_accepted', 'security')),
    severity        TEXT        NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    title           TEXT        NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 200),
    body            TEXT        NOT NULL DEFAULT '' CHECK (length(body) <= 4000),
    link            TEXT        CHECK (link IS NULL OR (
        link ~ '^/[A-Za-z0-9/_.~?=&%-]{0,199}$' AND link !~ '^//' AND link !~ '\.\.')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT nettrades_notification_one_audience CHECK (
        (principal_id IS NOT NULL)::int + (workspace_id IS NOT NULL)::int
        + (roles IS NOT NULL)::int = 1)
);

CREATE INDEX IF NOT EXISTS nettrades_notification_principal
    ON nettrades_notification (principal_id, created_at DESC) WHERE principal_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_notification_workspace
    ON nettrades_notification (workspace_id, created_at DESC) WHERE workspace_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_notification_roles
    ON nettrades_notification USING gin (roles) WHERE roles IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_notification_created
    ON nettrades_notification (created_at);

CREATE TABLE IF NOT EXISTS nettrades_notification_read (
    notification_id TEXT        NOT NULL
        REFERENCES nettrades_notification (notification_id) ON DELETE CASCADE,
    principal_id    TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    read_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (notification_id, principal_id)
);

CREATE INDEX IF NOT EXISTS nettrades_notification_read_principal
    ON nettrades_notification_read (principal_id);

-- The roles exist already when infra-migrate runs (db_roles.py, then 0008).
ALTER TABLE nettrades_notification ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_notification FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_notification;
CREATE POLICY application ON nettrades_notification
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS workspace_scope ON nettrades_notification;
CREATE POLICY workspace_scope ON nettrades_notification
    TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true));

ALTER TABLE nettrades_notification_read ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_notification_read FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_notification_read;
CREATE POLICY application ON nettrades_notification_read
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS workspace_scope ON nettrades_notification_read;
CREATE POLICY workspace_scope ON nettrades_notification_read
    TO nettrades_workspace_scope
    USING (notification_id IN (
        SELECT notification_id FROM nettrades_notification
        WHERE workspace_id = current_setting('nettrades.workspace_id', true)))
    WITH CHECK (notification_id IN (
        SELECT notification_id FROM nettrades_notification
        WHERE workspace_id = current_setting('nettrades.workspace_id', true)));

GRANT SELECT ON nettrades_notification TO nettrades_workspace_scope;
GRANT SELECT, INSERT ON nettrades_notification_read TO nettrades_workspace_scope;
