-- =============================================================================
-- 0015_wireguard_peer.sql: the Coordinator's WireGuard peers, in
-- nettrades_infra instead of Odoo (#265, ADR-043 decision 1)
-- =============================================================================
-- An administrator or operator gives a person's device, or a NODE, a peer on
-- the Coordinator's WireGuard interface (/api/wireguard/users).
--
--   nettrades_wireguard_peer
--     peer_id       wgp_<ULID>.
--     principal_id  the person (or service account) the peer is for, or
--     node_key      the NODE it is for (nettrades_node_credential); exactly
--                   one of the two is set.
--     name          a label, for example "Ada's laptop".
--     public_key    the peer's WireGuard public key: 32 bytes in base64,
--                   44 characters, unique. The private key never reaches the
--                   Coordinator: the device makes its key pair and sends only
--                   the public key.
--     address       the peer's tunnel address, inside NETTRADES_WG_SUBNET,
--                   unique among peers that are not revoked, so a revoked
--                   peer's address can be given again.
--     allowed_ips   what the Coordinator routes to that peer: its own
--                   address (/32 or /128) unless an administrator adds more.
--     revoked_at, revoked_by
--                   a revoked peer is left out of the interface's
--                   configuration; revoking cannot be undone.
--
--   nettrades_wireguard_change
--     one record per change (add, revoke), in the same transaction.
--
-- Row-Level Security is forced; only the application's roles have a policy.
--
-- Expand only (ADR-041): two new tables; nothing existing changes. Odoo's
-- nettrades.wireguard model is not copied: there is no data to move.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_wireguard_peer (
    peer_id      TEXT        PRIMARY KEY CHECK (peer_id ~ '^wgp_[0-9A-HJKMNP-TV-Z]{26}$'),
    principal_id TEXT        REFERENCES nettrades_principal (principal_id),
    node_key     TEXT        REFERENCES nettrades_node_credential (node_key),
    name         TEXT        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
    public_key   TEXT        NOT NULL UNIQUE CHECK (public_key ~ '^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$'),
    address      INET        NOT NULL,
    allowed_ips  CIDR[]      NOT NULL CHECK (cardinality(allowed_ips) BETWEEN 1 AND 16),
    created_by   TEXT        NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at   TIMESTAMPTZ,
    revoked_by   TEXT        NOT NULL DEFAULT '',
    CHECK ((principal_id IS NULL) <> (node_key IS NULL)),
    CHECK (masklen(address) = CASE family(address) WHEN 4 THEN 32 ELSE 128 END)
);
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_wireguard_peer_address
    ON nettrades_wireguard_peer (address) WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_wireguard_change (
    id         BIGSERIAL   PRIMARY KEY,
    peer_id    TEXT        NOT NULL REFERENCES nettrades_wireguard_peer (peer_id),
    action     TEXT        NOT NULL CHECK (action IN ('add', 'revoke')),
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_wireguard_change_peer
    ON nettrades_wireguard_change (peer_id);

ALTER TABLE nettrades_wireguard_peer ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_wireguard_peer FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_wireguard_peer;
CREATE POLICY application ON nettrades_wireguard_peer
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

ALTER TABLE nettrades_wireguard_change ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_wireguard_change FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_wireguard_change;
CREATE POLICY application ON nettrades_wireguard_change
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
