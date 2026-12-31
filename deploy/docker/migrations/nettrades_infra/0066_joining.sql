-- =============================================================================
-- 0066_joining.sql: joining by the organisation's own sign-in (#638, ADR-034 d)
-- =============================================================================
-- An administrator can let people join whom the organisation's own sign-in lets
-- in. While they approve each one, a request waits here for them.
--
--   issuer, subject  the permanent ID in Keycloak, as in nettrades_principal_identity
--   provider         through which one they came: entra, google or oidc
--   display_name, email
--                    what the provider says, for the administrator to know who it
--                    is. Never confirmed, and nothing is decided by it
--   refused_at       NULL: it waits
--
-- An approved request is deleted when the person is made. The others are deleted
-- after some time (src/core/identity/joining.py).
--
-- Expand only (ADR-041): a table and two wider CHECKs.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_join_request (
    request_id   TEXT PRIMARY KEY CHECK (request_id ~ '^jrq_[0-9A-HJKMNP-TV-Z]{26}$'),
    issuer       TEXT NOT NULL CHECK (length(issuer) BETWEEN 1 AND 500),
    subject      TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
    provider     TEXT NOT NULL CHECK (provider IN ('entra', 'google', 'oidc')),
    display_name TEXT NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
    email        TEXT NOT NULL DEFAULT '' CHECK (length(email) <= 320),
    asked_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    refused_at   TIMESTAMPTZ,
    refused_by   TEXT CHECK (length(refused_by) <= 200),
    UNIQUE (issuer, subject),
    CHECK ((refused_at IS NULL) = (refused_by IS NULL))
);

CREATE INDEX IF NOT EXISTS nettrades_join_request_waiting
    ON nettrades_join_request (asked_at, request_id)
    WHERE refused_at IS NULL;
CREATE INDEX IF NOT EXISTS nettrades_join_request_refused
    ON nettrades_join_request (refused_at)
    WHERE refused_at IS NOT NULL;

ALTER TABLE nettrades_join_request ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_join_request FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_join_request;
CREATE POLICY application ON nettrades_join_request TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_join_request FROM nettrades_workspace_scope;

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
                      'invitation_link', 'erase_person', 'person_erased',
                      'refuse_join'))
    NOT VALID;
ALTER TABLE nettrades_tenancy_change
    VALIDATE CONSTRAINT nettrades_tenancy_change_action_check;

ALTER TABLE nettrades_notification DROP CONSTRAINT IF EXISTS nettrades_notification_kind_check;
ALTER TABLE nettrades_notification ADD CONSTRAINT nettrades_notification_kind_check
    CHECK (kind IN ('node_offline', 'node_online', 'failover', 'mode_changed',
                    'provider_failed', 'invitation_accepted', 'security', 'job_failed',
                    'review_asked', 'review_answered', 'review_unanswered',
                    'key_ending', 'fairness_failed', 'connection', 'update',
                    'conversation_rules', 'alert', 'alert_over', 'join_asked'))
    NOT VALID;
ALTER TABLE nettrades_notification
    VALIDATE CONSTRAINT nettrades_notification_kind_check;
