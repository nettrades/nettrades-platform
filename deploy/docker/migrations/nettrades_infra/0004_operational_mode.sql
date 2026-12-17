-- =============================================================================
-- 0004_operational_mode.sql: the Coordinator's operational mode
-- (issue #185, ADR-045 decision 8)
-- =============================================================================
-- The administrator's limit on where requests may be processed:
--
--   sovereign  100% Sovereign AI  the organisation's own GPUs and CPUs only
--   hybrid     Hybrid Mode        ... and the GPU marketplace
--   cloud      Cloud              ... and external API providers
--
--   nettrades_operational_mode (exactly one row, id = 1)
--     mode        one of the three values above; starts as sovereign.
--     changed_by  who made the last change ('service' for the service key).
--     changed_at  when.
--
--   nettrades_operational_mode_change (one row per change)
--     previous_mode, mode, changed_by, changed_at. Written in the same
--     transaction as the change (src/core/operational_mode.py::set_mode),
--     so a change that is not recorded is not made.
--
-- Expand only (ADR-041): two new tables, nothing existing changes, so the
-- previous release keeps working against this schema.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_operational_mode (
    id          SMALLINT    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    mode        TEXT        NOT NULL DEFAULT 'sovereign'
                            CHECK (mode IN ('sovereign', 'hybrid', 'cloud')),
    changed_by  TEXT        NOT NULL DEFAULT '',
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO nettrades_operational_mode (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS nettrades_operational_mode_change (
    id             BIGSERIAL   PRIMARY KEY,
    previous_mode  TEXT        NOT NULL,
    mode           TEXT        NOT NULL
                               CHECK (mode IN ('sovereign', 'hybrid', 'cloud')),
    changed_by     TEXT        NOT NULL,
    changed_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
