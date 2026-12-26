-- =============================================================================
-- 0034_keys_page.sql - the screens for application keys (#272)
-- =============================================================================
-- For src/core/application_keys.py: finding a key by its name, its last four
-- characters or its owner, and telling the owner before a key ends.
--
--   warned_at   when the owner was told that the key ends soon.
--
-- Expand only (ADR-041): a column, indexes and a wider CHECK.
-- =============================================================================

ALTER TABLE nettrades_application_key ADD COLUMN IF NOT EXISTS warned_at TIMESTAMPTZ;

-- Key IDs are in the order of time, so they give "the newest first".
CREATE INDEX IF NOT EXISTS nettrades_application_key_of_principal
    ON nettrades_application_key (principal_id, key_id DESC);
CREATE INDEX IF NOT EXISTS nettrades_application_key_in_use
    ON nettrades_application_key (key_id) WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS nettrades_application_key_revoked
    ON nettrades_application_key (key_id) WHERE revoked_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_application_key_ending
    ON nettrades_application_key (expires_at) WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS nettrades_application_key_words
    ON nettrades_application_key USING gin (to_tsvector('simple', name));
CREATE INDEX IF NOT EXISTS nettrades_application_key_last4
    ON nettrades_application_key (last4);

-- Service accounts, the newest first.
CREATE INDEX IF NOT EXISTS nettrades_principal_service_accounts
    ON nettrades_principal (principal_id) WHERE kind = 'service_account';

ALTER TABLE nettrades_notification DROP CONSTRAINT IF EXISTS nettrades_notification_kind_check;
ALTER TABLE nettrades_notification ADD CONSTRAINT nettrades_notification_kind_check
    CHECK (kind IN ('node_offline', 'node_online', 'failover', 'mode_changed',
                    'provider_failed', 'invitation_accepted', 'security', 'job_failed',
                    'review_asked', 'review_answered', 'review_unanswered',
                    'key_ending'))
    NOT VALID;
ALTER TABLE nettrades_notification
    VALIDATE CONSTRAINT nettrades_notification_kind_check;
