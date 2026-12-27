-- =============================================================================
-- 0049_alerts.sql - the alerts of the monitoring reach people (#624)
-- =============================================================================
--   nettrades_alert   one row for each alert that is there or was there lately:
--                     what people were told of it (src/core/alerts.py)
--
-- Expand only (ADR-041): a new table, and two more kinds of notifications.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_alert (
    name          TEXT        PRIMARY KEY,
    -- Alertmanager's names of those that people were told of. Empty: of none.
    told          TEXT[]      NOT NULL DEFAULT '{}',
    title         TEXT        NOT NULL DEFAULT '',
    told_at       TIMESTAMPTZ,
    -- Since when Alertmanager hasn't got it any more.
    missing_since TIMESTAMPTZ
);
ALTER TABLE nettrades_alert ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_alert FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_alert;
CREATE POLICY application ON nettrades_alert TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);
REVOKE ALL ON nettrades_alert FROM nettrades_workspace_scope;

ALTER TABLE nettrades_notification DROP CONSTRAINT IF EXISTS nettrades_notification_kind_check;
ALTER TABLE nettrades_notification ADD CONSTRAINT nettrades_notification_kind_check
    CHECK (kind IN ('node_offline', 'node_online', 'failover', 'mode_changed',
                    'provider_failed', 'invitation_accepted', 'security', 'job_failed',
                    'review_asked', 'review_answered', 'review_unanswered',
                    'key_ending', 'fairness_failed', 'connection', 'update',
                    'conversation_rules', 'alert', 'alert_over'))
    NOT VALID;
ALTER TABLE nettrades_notification
    VALIDATE CONSTRAINT nettrades_notification_kind_check;
