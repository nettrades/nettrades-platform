-- =============================================================================
-- 0008_least_privilege_rls.sql: Row-Level Security for the least-privilege
-- roles (issue #262)
-- =============================================================================
-- From #262 the Coordinator connects as nettrades_app, which is not a
-- superuser and does not own the tables, so Row-Level Security applies to it.
-- The tenancy module manages every workspace through it (ensure_tenant,
-- memberships), so it gets a policy for all rows. Inside
-- tenancy.workspace_scope() the session's role is nettrades_workspace_scope,
-- and only 0007's per-workspace policy applies.
--
-- FORCE ROW LEVEL SECURITY makes the owner (nettrades_migrate) obey the
-- policies too. It gets its own policy, so data migrations still work, and no
-- other role sees these rows.
--
-- The roles are made by src/core/db_roles.py before the migrations run. When
-- the migrations run without it (tests, a fresh database by hand), they are
-- created here without login so the policies can name them.
--
-- Expand only (ADR-041): new policies; no table or column changes.
-- =============================================================================

DO $$
DECLARE
    r TEXT;
BEGIN
    FOREACH r IN ARRAY ARRAY['nettrades_app', 'nettrades_migrate'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS', r);
        END IF;
    END LOOP;
EXCEPTION WHEN insufficient_privilege THEN
    RAISE EXCEPTION 'roles nettrades_app and nettrades_migrate are missing: '
        'run the migrations through infra-migrate (schema_migrate.py --roles)';
END
$$;

DROP POLICY IF EXISTS application ON nettrades_workspace;
CREATE POLICY application ON nettrades_workspace
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS application ON nettrades_workspace_membership;
CREATE POLICY application ON nettrades_workspace_membership
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

ALTER TABLE nettrades_workspace FORCE ROW LEVEL SECURITY;
ALTER TABLE nettrades_workspace_membership FORCE ROW LEVEL SECURITY;
