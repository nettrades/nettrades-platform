-- =============================================================================
-- 0041_conversation_rules.sql - how long conversations are kept (#622)
-- =============================================================================
--   nettrades_conversation_rules  every version of the rules, the last one
--                                 last. counts_from: a change by which more
--                                 would be deleted waits. A version is never
--                                 changed or deleted.
--   nettrades_conversation_hold   what is kept whatever the rules say: people,
--                                 workspaces, a time, or all of them together.
--                                 Empty means every one.
--
-- src/core/conversation_rules.py makes and reads them, and says what they
-- mean. Without a version nothing is deleted by itself. Changes are recorded
-- in nettrades_conversation_change (0040).
--
-- Expand only (ADR-041): new tables, and one more kind of notification.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_conversation_rules (
    version     BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    rules       JSONB       NOT NULL CHECK (jsonb_typeof(rules) = 'array'),
    changed_by  TEXT        NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    counts_from TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS nettrades_conversation_hold (
    hold_id    TEXT        PRIMARY KEY CHECK (hold_id ~ '^hld_[0-9A-HJKMNP-TV-Z]{26}$'),
    name       TEXT        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    reason     TEXT        NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 2000),
    people     TEXT[]      NOT NULL DEFAULT '{}',
    workspaces TEXT[]      NOT NULL DEFAULT '{}',
    first_day  DATE,
    last_day   DATE,
    created_by TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Until then it holds. Without a day it goes on.
    ends_at    TIMESTAMPTZ,
    ended_by   TEXT,
    CHECK (last_day >= first_day),
    CHECK ((ends_at IS NULL) = (ended_by IS NULL))
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_conversation_rules', 'nettrades_conversation_hold'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
END
$$;

ALTER TABLE nettrades_notification DROP CONSTRAINT IF EXISTS nettrades_notification_kind_check;
ALTER TABLE nettrades_notification ADD CONSTRAINT nettrades_notification_kind_check
    CHECK (kind IN ('node_offline', 'node_online', 'failover', 'mode_changed',
                    'provider_failed', 'invitation_accepted', 'security', 'job_failed',
                    'review_asked', 'review_answered', 'review_unanswered',
                    'key_ending', 'fairness_failed', 'connection', 'update',
                    'conversation_rules'))
    NOT VALID;
ALTER TABLE nettrades_notification
    VALIDATE CONSTRAINT nettrades_notification_kind_check;
