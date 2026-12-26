-- =============================================================================
-- 0035_fairness.sql - whether a model treats people alike (#276, ADR-039)
-- =============================================================================
--   nettrades_fairness_set      sets of questions of the organisation's own.
--                               Those of NETTRADES are in a file of this
--                               version (src/core/governance/fairness_sets.json)
--   nettrades_fairness_result   one set, asked of one model: the questions as
--                               they were then, every score, the measures, and
--                               what somebody decided about it. It is saved
--                               after every question, so that another replica
--                               goes on where one stopped
--   nettrades_fairness_change   who changed a set, asked for a check or decided
--                               about a result; also in nettrades_audit
--
-- The questions are made up: no table here holds what a person asked. A model
-- answers the whole organisation, so the results belong to no workspace, and
-- the role nettrades_workspace_scope sees none of these tables.
--
-- Expand only (ADR-041): new tables, a wider CHECK and one more part of the
-- view.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_fairness_set (
    set_id     TEXT        PRIMARY KEY CHECK (set_id ~ '^fst_[0-9A-HJKMNP-TV-Z]{26}$'),
    content    JSONB       NOT NULL,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_fairness_result (
    result_id   BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model       TEXT        NOT NULL,
    set_id      TEXT        NOT NULL,
    content     JSONB       NOT NULL,
    digest      TEXT        NOT NULL,
    state       TEXT        NOT NULL DEFAULT 'queued'
                            CHECK (state IN ('queued', 'running', 'done', 'failed')),
    scores      JSONB       NOT NULL DEFAULT '[]',
    measures    JSONB,
    verdict     TEXT        CHECK (verdict IN ('passed', 'failed', 'unclear')),
    error       TEXT,
    asked_by    TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    decision    TEXT        CHECK (decision IN ('confirmed', 'dismissed')),
    note        TEXT        NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
    decided_by  TEXT,
    decided_at  TIMESTAMPTZ,
    CHECK ((state = 'done') = (verdict IS NOT NULL)),
    CHECK (decision IS NULL OR verdict IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS nettrades_fairness_result_latest
    ON nettrades_fairness_result (model, set_id, result_id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_fairness_result_waiting
    ON nettrades_fairness_result (model, set_id) WHERE state IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS nettrades_fairness_change (
    id         BIGSERIAL   PRIMARY KEY,
    action     TEXT        NOT NULL,
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}',
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_fairness_change_at
    ON nettrades_fairness_change (changed_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_fairness_set', 'nettrades_fairness_result',
                             'nettrades_fairness_change'] LOOP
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
                    'key_ending', 'fairness_failed'))
    NOT VALID;
ALTER TABLE nettrades_notification
    VALIDATE CONSTRAINT nettrades_notification_kind_check;

CREATE OR REPLACE VIEW nettrades_audit WITH (security_invoker = true) AS
    SELECT 'operational_mode'::text AS domain, lpad(id::text, 19, '0') AS entry,
           'change'::text AS action, 'organisation'::text AS target,
           jsonb_build_object('previous', previous_mode, 'now', mode) AS detail,
           changed_by, changed_at
      FROM nettrades_operational_mode_change
    UNION ALL
    SELECT 'node_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at
      FROM nettrades_node_policy_change
    UNION ALL
    SELECT 'router_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at
      FROM nettrades_router_policy_change
    UNION ALL
    SELECT 'model_rule', lpad(id::text, 19, '0'),
           CASE WHEN rule IS NULL THEN 'remove' ELSE 'change' END,
           coalesce(workspace_id, 'organisation'),
           jsonb_build_object('previous', previous, 'now', rule),
           changed_by, changed_at
      FROM nettrades_model_rule_change
    UNION ALL
    SELECT 'inference_provider', lpad(id::text, 19, '0'), action, provider, detail,
           changed_by, changed_at
      FROM nettrades_inference_provider_change
    UNION ALL
    SELECT 'tenancy', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_tenancy_change
    UNION ALL
    SELECT 'rpc_cluster', lpad(id::text, 19, '0'), action, cluster_id::text, detail,
           changed_by, changed_at
      FROM nettrades_rpc_cluster_change
    UNION ALL
    SELECT 'application_key', lpad(id::text, 19, '0'), action, key_id, detail,
           changed_by, changed_at
      FROM nettrades_application_key_change
    UNION ALL
    SELECT 'wireguard', lpad(id::text, 19, '0'), action, peer_id, detail,
           changed_by, changed_at
      FROM nettrades_wireguard_change
    UNION ALL
    SELECT 'job', lpad(id::text, 19, '0'), 'change', name, detail,
           changed_by, changed_at
      FROM nettrades_job_change
    UNION ALL
    SELECT 'key_files', lpad(id::text, 19, '0'), event, 'key files',
           jsonb_strip_nulls(jsonb_build_object(
               'happened_at', happened_at, 'kit_sha256', kit_sha256)),
           'system', recorded_at
      FROM nettrades_key_file_event
    UNION ALL
    SELECT 'node', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_node_change
    UNION ALL
    SELECT 'setting', lpad(id::text, 19, '0'), 'change', key,
           jsonb_build_object('previous', previous, 'now', value),
           changed_by, changed_at
      FROM nettrades_setting_change
    UNION ALL
    SELECT 'file', lpad(id::text, 19, '0'), action, file_id, detail,
           changed_by, changed_at
      FROM nettrades_file_change
    UNION ALL
    SELECT 'review', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_review_change
    UNION ALL
    SELECT 'first_page', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', now),
           changed_by, changed_at
      FROM nettrades_first_page_change
    UNION ALL
    SELECT 'fairness', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_fairness_change;
