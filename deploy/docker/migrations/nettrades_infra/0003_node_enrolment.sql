-- =============================================================================
-- 0003_node_enrolment.sql: NODE enrolment with per-node credentials
-- (issue #162, ADR-034 decision 9)
-- =============================================================================
-- A NODE joins the Coordinator with a single-use enrolment token, and
-- registers its own Ed25519 public key. From then on it signs every heartbeat
-- with the matching private key (src/core/node_enrolment.py). The Coordinator
-- can revoke one NODE without touching any other.
--
--   nettrades_node_enrolment_token
--     token_hash   SHA-256 (hex) of the token. The token itself is shown once,
--                  to the administrator who created it, and never stored.
--     expires_at   a token cannot be used after this time.
--     used_at      set when a NODE enrols with it; a used token is refused.
--     used_by_node_key  the NODE that used it, for the audit trail.
--     role         the role the enrolled NODE gets (rpc_worker by default).
--     created_by   who created it (from the request; 'service' for the key).
--
--   nettrades_node_credential (one row per enrolled NODE)
--     node_key     the key the Coordinator assigned (nettrades_rpc_node).
--     public_key   Ed25519 public key, 32 raw bytes as base64url, no padding.
--     endpoint     the only address this NODE's rpc_backends may use: the
--                  address its enrolment request came from, chosen by the
--                  Coordinator, not by the NODE.
--     revoked_at   set by POST /nodes/{node_key}/revoke; the NODE's
--                  heartbeats are refused from then on.
--
-- nettrades_rpc_node.source gains the value 'enrolled', and state the value
-- 'revoked'. Both columns are free text (0002), so no constraint changes.
--
-- Expand only (ADR-041): two new tables, nothing existing changes, so the
-- previous release keeps working against this schema.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_node_enrolment_token (
    id               BIGSERIAL   PRIMARY KEY,
    token_hash       TEXT        NOT NULL UNIQUE,
    role             TEXT        NOT NULL DEFAULT 'rpc_worker',
    created_by       TEXT        NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at       TIMESTAMPTZ NOT NULL,
    used_at          TIMESTAMPTZ,
    used_by_node_key TEXT
);

-- Finding the open tokens (cleanup, listing) without scanning used ones.
CREATE INDEX IF NOT EXISTS idx_node_enrolment_token_open
    ON nettrades_node_enrolment_token(expires_at) WHERE used_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_node_credential (
    node_key    TEXT        PRIMARY KEY,
    public_key  TEXT        NOT NULL,
    endpoint    TEXT        NOT NULL,
    token_id    BIGINT      REFERENCES nettrades_node_enrolment_token(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at  TIMESTAMPTZ
);
