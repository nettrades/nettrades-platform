-- =============================================================================
-- 0007_tenancy.sql: the Coordinator's tenant, workspaces, principals, roles and
-- memberships, with Row-Level Security (issue #29; ADR-028, ADR-034, ADR-044)
-- =============================================================================
-- Tenancy and membership are operational metadata about who belongs to this
-- Coordinator, not tenant business data, so the baseline's rule that this
-- database holds no tenant business data (0001) still holds.
--
-- No table here holds a password or a password hash: sign-in, passwords and
-- federation stay in Keycloak (ADR-034). Keycloak's IDs appear only in
-- nettrades_principal_identity; everything else is keyed by NETTRADES' own IDs
-- (a prefix and a ULID: tnt_, wsp_, prn_).
--
--   nettrades_tenant              exactly one row: one Coordinator is one
--                                 tenant (ADR-028)
--   nettrades_workspace           groups inside the tenant (ADR-044); exactly
--                                 one default, which can't be archived
--   nettrades_principal           a user or a service account; disabled_at
--                                 set when it is disabled (SCIM or the admin)
--   nettrades_principal_identity  (issuer, subject) -> principal
--   nettrades_tenant_role         principal -> the seven ADR-034 tenant roles
--   nettrades_workspace_membership principal <-> workspace, admin or member
--   nettrades_tenancy_change      one row per change, in the same transaction
--
-- Row-Level Security: the application connects as a role that bypasses RLS,
-- so workspace-scoped work switches to nettrades_workspace_scope for one
-- transaction (tenancy.workspace_scope) and sets nettrades.workspace_id.
-- That role sees and changes only rows of that workspace; with no workspace
-- set it sees nothing. Workspace-owned tables added later (application keys,
-- #179) get the same policy.
--
-- Expand only (ADR-041): new tables and a new role; nothing existing changes.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_tenant (
    tenant_id   TEXT        PRIMARY KEY CHECK (tenant_id ~ '^tnt_[0-9A-HJKMNP-TV-Z]{26}$'),
    name        TEXT        NOT NULL DEFAULT '' CHECK (length(name) <= 200),
    singleton   BOOLEAN     NOT NULL DEFAULT TRUE UNIQUE CHECK (singleton),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_workspace (
    workspace_id TEXT        PRIMARY KEY CHECK (workspace_id ~ '^wsp_[0-9A-HJKMNP-TV-Z]{26}$'),
    tenant_id    TEXT        NOT NULL REFERENCES nettrades_tenant (tenant_id),
    name         TEXT        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    is_default   BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at  TIMESTAMPTZ,
    CHECK (NOT (is_default AND archived_at IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_workspace_one_default
    ON nettrades_workspace (tenant_id) WHERE is_default;
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_workspace_name
    ON nettrades_workspace (tenant_id, lower(name)) WHERE archived_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_principal (
    principal_id    TEXT        PRIMARY KEY CHECK (principal_id ~ '^prn_[0-9A-HJKMNP-TV-Z]{26}$'),
    tenant_id       TEXT        NOT NULL REFERENCES nettrades_tenant (tenant_id),
    kind            TEXT        NOT NULL CHECK (kind IN ('user', 'service_account')),
    display_name    TEXT        NOT NULL CHECK (length(btrim(display_name)) BETWEEN 1 AND 200),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    disabled_at     TIMESTAMPTZ,
    disabled_by     TEXT,
    disabled_reason TEXT        CHECK (length(disabled_reason) <= 500)
);

CREATE TABLE IF NOT EXISTS nettrades_principal_identity (
    issuer       TEXT        NOT NULL CHECK (length(issuer) BETWEEN 1 AND 500),
    subject      TEXT        NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (issuer, subject)
);
CREATE INDEX IF NOT EXISTS nettrades_principal_identity_principal
    ON nettrades_principal_identity (principal_id);

CREATE TABLE IF NOT EXISTS nettrades_tenant_role (
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    role         TEXT        NOT NULL CHECK (role IN ('owner', 'admin', 'operator',
                                 'developer', 'reviewer', 'member', 'auditor')),
    granted_by   TEXT        NOT NULL,
    granted_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (principal_id, role)
);

CREATE TABLE IF NOT EXISTS nettrades_workspace_membership (
    workspace_id TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    role         TEXT        NOT NULL CHECK (role IN ('admin', 'member')),
    granted_by   TEXT        NOT NULL,
    granted_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, principal_id)
);
CREATE INDEX IF NOT EXISTS nettrades_workspace_membership_principal
    ON nettrades_workspace_membership (principal_id);

CREATE TABLE IF NOT EXISTS nettrades_tenancy_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL CHECK (action IN ('create_tenant', 'create_workspace',
                               'archive_workspace', 'create_principal', 'link_identity',
                               'grant_role', 'remove_role', 'add_member', 'remove_member',
                               'disable_principal')),
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- -----------------------------------------------------------------------------
-- Row-Level Security
-- -----------------------------------------------------------------------------
-- A role without login or special rights. Roles belong to the whole server,
-- so it may exist already (another database of the same server).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nettrades_workspace_scope') THEN
        CREATE ROLE nettrades_workspace_scope NOLOGIN NOSUPERUSER NOINHERIT NOBYPASSRLS;
    END IF;
EXCEPTION WHEN insufficient_privilege THEN
    RAISE EXCEPTION 'creating role nettrades_workspace_scope needs CREATEROLE: '
        'create it once as a superuser (CREATE ROLE nettrades_workspace_scope NOLOGIN), '
        'then run the migration again';
END
$$;

-- The application's role is made a member of it where it is created
-- by the database-roles step (#262); an administrator role can switch to it
-- anyway.

GRANT SELECT ON nettrades_workspace TO nettrades_workspace_scope;
GRANT SELECT, INSERT, UPDATE, DELETE ON nettrades_workspace_membership
    TO nettrades_workspace_scope;

ALTER TABLE nettrades_workspace ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_workspace_membership ENABLE ROW LEVEL SECURITY;

-- current_setting(..., true) is NULL or '' when unset, which matches no row.
DROP POLICY IF EXISTS workspace_scope ON nettrades_workspace;
CREATE POLICY workspace_scope ON nettrades_workspace
    TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true));

DROP POLICY IF EXISTS workspace_scope ON nettrades_workspace_membership;
CREATE POLICY workspace_scope ON nettrades_workspace_membership
    TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true))
    WITH CHECK (workspace_id = current_setting('nettrades.workspace_id', true));
