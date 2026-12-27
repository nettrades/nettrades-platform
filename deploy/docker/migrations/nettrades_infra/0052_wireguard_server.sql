-- =============================================================================
-- 0052_wireguard_server.sql - the private network, on the screen (#626)
-- =============================================================================
--   nettrades_wireguard_server   one row: what the program on the server said
--                                last about the interface wg0, which has the
--                                devices and NODEs of nettrades_wireguard_peer
--
-- scripts/wireguard-console.py brings it once a minute, through
-- src/core/server_console.py. src/core/wireguard_peers.py reads and writes it.
-- Who added and removed a device is in nettrades_wireguard_change (0015).
--
-- Expand only (ADR-041): a new table.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_wireguard_server (
    one         BOOLEAN     PRIMARY KEY DEFAULT true CHECK (one),
    -- {interface: {public_key, port, address}, why, peers: [{key, allowed, seen}], refused: [key]}
    report      JSONB,
    reported_at TIMESTAMPTZ,
    CHECK ((report IS NULL) = (reported_at IS NULL))
);
INSERT INTO nettrades_wireguard_server DEFAULT VALUES ON CONFLICT DO NOTHING;

ALTER TABLE nettrades_wireguard_server ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_wireguard_server FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_wireguard_server;
CREATE POLICY application ON nettrades_wireguard_server
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_wireguard_server FROM nettrades_workspace_scope;
