-- =============================================================================
-- 0065_own_sign_in.sql: people who leave the organisation (#638, ADR-034 e)
-- =============================================================================
-- Somebody who came in through the organisation's own sign-in has to pass it
-- again from time to time; else their access and their API keys pause.
--
--   provider      through which one they came in: entra, google or oidc.
--                 NULL: they have an account of this Coordinator only
--   confirmed_at  when they last signed in
--
-- Expand only (ADR-041): two columns.
-- =============================================================================

ALTER TABLE nettrades_principal_identity
    ADD COLUMN IF NOT EXISTS provider TEXT,
    ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMPTZ;
-- NOT VALID: the rows that are there have no provider yet, so nobody has to wait
-- while they are read.
ALTER TABLE nettrades_principal_identity
    DROP CONSTRAINT IF EXISTS nettrades_principal_identity_provider_check;
ALTER TABLE nettrades_principal_identity
    ADD CONSTRAINT nettrades_principal_identity_provider_check
    CHECK (length(provider) BETWEEN 1 AND 100) NOT VALID;
