-- =============================================================================
-- 0022_key_files.sql: when the last recovery kit was made, and when the key
-- files last changed (#240)
-- =============================================================================
--   nettrades_key_file_event   one row per event, never changed afterwards:
--     event        kit_created   scripts/recovery-kit.sh made a kit
--                  keys_changed  a file that belongs in the kit has changed
--                                (deploy/docker/secrets, deploy/docker/.env)
--     kit_sha256   of the kit file, so that a kit can be recognised; only
--                  with kit_created.
--     happened_at  the time of the file itself, not of this row.
--
-- The scripts that make or change these files write the rows
-- (scripts/lib/key-files.sh), and the administrator screen compares the two
-- times. No row holds the passphrase, a key, a file's name or where a kit is
-- kept.
--
-- Expand only (ADR-041): one new table.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_key_file_event (
    id          BIGSERIAL   PRIMARY KEY,
    event       TEXT        NOT NULL CHECK (event IN ('kit_created', 'keys_changed')),
    kit_sha256  TEXT        CHECK (kit_sha256 ~ '^[0-9a-f]{64}$'),
    happened_at TIMESTAMPTZ NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT nettrades_key_file_event_kit_has_hash
        CHECK ((event = 'kit_created') = (kit_sha256 IS NOT NULL))
);

-- One row per kit and per change, however often a script records it.
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_key_file_event_once
    ON nettrades_key_file_event (event, happened_at, COALESCE(kit_sha256, ''));
