-- =============================================================================
-- 0009_identity.sql: invitations and sign-in events (issue #261, ADR-034)
-- =============================================================================
-- People sign in through the Coordinator's Keycloak. The API checks the
-- access token offline and maps (issuer, subject) to a principal (0007).
-- The first time an identity signs in it is not mapped yet: it may then
-- sign in only if an administrator has invited its verified e-mail address.
-- There is no automatic sign-up.
--
--   nettrades_invitation    one row per invitation; at most one open
--                           invitation per address; used once
--   nettrades_signin_event  sign-ins and refusals, with the principal ID and
--                           a short reason; never a token, and no issuer or
--                           subject (those stay in nettrades_principal_identity)
--
-- nettrades_tenancy_change gains the invitation actions.
--
-- Expand only (ADR-041): new tables and a wider CHECK.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_invitation (
    invitation_id TEXT        PRIMARY KEY
                              CHECK (invitation_id ~ '^inv_[0-9A-HJKMNP-TV-Z]{26}$'),
    -- Stored lower-case; compared with the token's e-mail lower-cased.
    email         TEXT        NOT NULL
                              CHECK (email = lower(email)
                                     AND length(email) BETWEEN 3 AND 320
                                     AND position('@' IN email) > 1),
    role          TEXT        NOT NULL
                              CHECK (role IN ('owner', 'admin', 'operator', 'developer',
                                              'reviewer', 'member', 'auditor')),
    invited_by    TEXT        NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at    TIMESTAMPTZ NOT NULL,
    accepted_at   TIMESTAMPTZ,
    accepted_by   TEXT        REFERENCES nettrades_principal (principal_id),
    revoked_at    TIMESTAMPTZ,
    revoked_by    TEXT,
    CHECK (expires_at > created_at),
    CHECK ((accepted_at IS NULL) = (accepted_by IS NULL)),
    CHECK (accepted_at IS NULL OR revoked_at IS NULL)
);

-- At most one open (neither used nor revoked) invitation per address.
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_invitation_open_email
    ON nettrades_invitation (email)
    WHERE accepted_at IS NULL AND revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_signin_event (
    id           BIGSERIAL   PRIMARY KEY,
    occurred_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    outcome      TEXT        NOT NULL
                             CHECK (outcome IN ('signed_in', 'first_signin', 'refused')),
    -- A short code such as not_invited or principal_disabled.
    reason       TEXT        NOT NULL DEFAULT '' CHECK (length(reason) <= 100),
    principal_id TEXT,
    client_ip    TEXT        CHECK (length(client_ip) <= 64)
);

CREATE INDEX IF NOT EXISTS nettrades_signin_event_occurred_at
    ON nettrades_signin_event (occurred_at DESC);

ALTER TABLE nettrades_tenancy_change
    DROP CONSTRAINT IF EXISTS nettrades_tenancy_change_action_check;
ALTER TABLE nettrades_tenancy_change
    ADD CONSTRAINT nettrades_tenancy_change_action_check
    CHECK (action IN ('create_tenant', 'create_workspace', 'archive_workspace',
                      'create_principal', 'link_identity', 'grant_role', 'remove_role',
                      'add_member', 'remove_member', 'disable_principal',
                      'create_invitation', 'revoke_invitation', 'accept_invitation'));
