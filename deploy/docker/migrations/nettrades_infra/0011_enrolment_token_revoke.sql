-- =============================================================================
-- 0011_enrolment_token_revoke.sql: an administrator can revoke an enrolment
-- token before it is used (#337)
-- =============================================================================
-- A NODE enrolment token (0003) works once, until it expires. If one is sent
-- to the wrong place, or is no longer needed, the administrator revokes it
-- (POST /nodes/enrolment-tokens/{id}/revoke, the Launcher's Tokens tab):
--
--   revoked_at   when it was revoked; NULL while it is not. Enrolment
--                (node_enrolment.enrol) refuses a revoked token in the same
--                UPDATE that checks it is unused and unexpired, so revoking
--                and enrolling can't race.
--   revoked_by   who revoked it (the caller's changed_by), for the record.
--
-- Only an open token (unused, unexpired, not revoked) can be revoked; a NODE
-- that already joined is revoked with POST /nodes/{node_key}/revoke.
--
-- Expand only (ADR-041): two new columns with defaults, nothing existing
-- changes, so the previous release keeps working against this schema.
-- =============================================================================

ALTER TABLE nettrades_node_enrolment_token
    ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS revoked_by TEXT NOT NULL DEFAULT '';
