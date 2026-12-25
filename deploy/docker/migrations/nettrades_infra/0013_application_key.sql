-- =============================================================================
-- 0013_application_key.sql: application keys for the Coordinator's public
-- API (#179, ADR-044 decisions 1, 3 and 5)
-- =============================================================================
-- Scripts, services and other applications call the Coordinator's public
-- routes with a key of their own, in place of the one shared service key.
--
--   nettrades_application_key
--     key_id        key_<ULID>, the ID shown in lists and used to revoke.
--     key_hash      SHA-256 of the whole key, in hex. The key itself is shown
--                   once, when it is made, and is never stored. A key is
--                   "ntk_c_" and 32 random bytes, so its hash cannot be
--                   reversed or guessed, and looking it up by hash is safe.
--     last4         the key's last four characters, to tell keys apart.
--     principal_id  the owner: a user, or a service account for machines.
--                   When the owner is disabled, its keys stop at once.
--     workspace_id  the one workspace the key works in. The owner must be a
--                   member of it; when the owner leaves it, the key stops.
--     scopes        what the key may do: inference, models:read, agents,
--                   review. Never administration: administration routes
--                   refuse every application key.
--     expires_at    optional; an expired key is refused.
--     quota_per_minute, quota_per_day
--                   optional request quotas (NULL = no limit). Past either,
--                   the API answers 429 with Retry-After.
--     minute_start, minute_count, day_start, day_count
--                   the current windows' counts (UTC), updated in the same
--                   statement that checks the quota, so two requests can't
--                   both take the last one.
--     total_requests, last_used_at
--                   usage, for the owner and the administrator.
--     revoked_at, revoked_by, revoked_reason
--                   a revoked key is refused; revoking cannot be undone.
--
--   nettrades_application_key_change
--     one record per change (created, revoked), written in the same
--     transaction as the change. It never holds the key or its hash.
--
-- Row-Level Security: the application's roles get a policy for every row.
-- nettrades_workspace_scope (tenancy.workspace_scope) is given no right on
-- these tables at all: work running inside one workspace never reads keys.
--
-- Expand only (ADR-041): two new tables; nothing existing changes.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_application_key (
    key_id           TEXT        PRIMARY KEY CHECK (key_id ~ '^key_[0-9A-HJKMNP-TV-Z]{26}$'),
    key_hash         TEXT        NOT NULL UNIQUE CHECK (key_hash ~ '^[0-9a-f]{64}$'),
    last4            TEXT        NOT NULL CHECK (length(last4) = 4),
    name             TEXT        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
    principal_id     TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    workspace_id     TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    scopes           TEXT[]      NOT NULL CHECK (
                         cardinality(scopes) BETWEEN 1 AND 4
                         AND scopes <@ ARRAY['inference', 'models:read', 'agents', 'review']::TEXT[]),
    expires_at       TIMESTAMPTZ,
    quota_per_minute INTEGER     CHECK (quota_per_minute BETWEEN 1 AND 1000000),
    quota_per_day    INTEGER     CHECK (quota_per_day BETWEEN 1 AND 100000000),
    minute_start     TIMESTAMPTZ,
    minute_count     INTEGER     NOT NULL DEFAULT 0 CHECK (minute_count >= 0),
    day_start        TIMESTAMPTZ,
    day_count        INTEGER     NOT NULL DEFAULT 0 CHECK (day_count >= 0),
    total_requests   BIGINT      NOT NULL DEFAULT 0 CHECK (total_requests >= 0),
    last_used_at     TIMESTAMPTZ,
    created_by       TEXT        NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at       TIMESTAMPTZ,
    revoked_by       TEXT        NOT NULL DEFAULT '',
    revoked_reason   TEXT        NOT NULL DEFAULT '' CHECK (length(revoked_reason) <= 500),
    CHECK (expires_at IS NULL OR expires_at > created_at)
);
CREATE INDEX IF NOT EXISTS nettrades_application_key_principal
    ON nettrades_application_key (principal_id);
CREATE INDEX IF NOT EXISTS nettrades_application_key_workspace
    ON nettrades_application_key (workspace_id);

CREATE TABLE IF NOT EXISTS nettrades_application_key_change (
    id         BIGSERIAL   PRIMARY KEY,
    key_id     TEXT        NOT NULL REFERENCES nettrades_application_key (key_id),
    action     TEXT        NOT NULL CHECK (action IN ('create', 'revoke')),
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_application_key_change_key
    ON nettrades_application_key_change (key_id);

-- The roles exist already when infra-migrate runs (db_roles.py, then 0008).
ALTER TABLE nettrades_application_key ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_application_key FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_application_key;
CREATE POLICY application ON nettrades_application_key
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

ALTER TABLE nettrades_application_key_change ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_application_key_change FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_application_key_change;
CREATE POLICY application ON nettrades_application_key_change
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

REVOKE ALL ON nettrades_application_key, nettrades_application_key_change
    FROM nettrades_workspace_scope;
