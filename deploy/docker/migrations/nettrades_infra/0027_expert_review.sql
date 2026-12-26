-- =============================================================================
-- 0027_expert_review.sql - ask an expert in the organisation (#238, ADR-039)
-- =============================================================================
--   nettrades_review_field     the subjects that people can ask about
--   nettrades_reviewer         a person who answers: how many questions at a
--                              time, and until when they are away
--   nettrades_field_reviewer   who answers for which subject
--   nettrades_review_item      a question, or an answer of the AI, and what the
--                              expert said about it
--   nettrades_review_ask       who was asked, and how that ended. Nobody is
--                              asked for the same item twice.
--   nettrades_review_change    a record per change, by month, also in
--                              nettrades_audit. It never has what a person or
--                              the AI wrote, because it is kept longer.
--
-- An item is seen by who asked, by who is or was asked, and, while it waits
-- for somebody, by the reviewers of its subject. That is decided in
-- src/core/reviews.py, because reviewers need not be members of the item's
-- workspace. The role nettrades_workspace_scope sees none of these tables.
--
-- Expand only (ADR-041): new tables, more kinds of notification, and one more
-- table in the view and in nettrades_keep_months().
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_review_field (
    field_id   TEXT        PRIMARY KEY CHECK (field_id ~ '^fld_[0-9A-HJKMNP-TV-Z]{26}$'),
    name       TEXT        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
    about      TEXT        NOT NULL DEFAULT '' CHECK (length(about) <= 500),
    -- A retired one takes no new questions. Its items keep it.
    retired_at TIMESTAMPTZ,
    created_by TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_review_field_name
    ON nettrades_review_field (lower(btrim(name))) WHERE retired_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_reviewer (
    principal_id  TEXT        PRIMARY KEY REFERENCES nettrades_principal (principal_id),
    -- Questions at a time. 0: none are sent; taking one from the list works.
    capacity      INTEGER     NOT NULL DEFAULT 5 CHECK (capacity BETWEEN 0 AND 100),
    away_until    TIMESTAMPTZ,
    last_asked_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS nettrades_field_reviewer (
    field_id     TEXT        NOT NULL REFERENCES nettrades_review_field (field_id),
    principal_id TEXT        NOT NULL REFERENCES nettrades_reviewer (principal_id),
    added_by     TEXT        NOT NULL,
    added_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (field_id, principal_id)
);
CREATE INDEX IF NOT EXISTS nettrades_field_reviewer_person
    ON nettrades_field_reviewer (principal_id);

CREATE TABLE IF NOT EXISTS nettrades_review_item (
    item_id          TEXT        PRIMARY KEY CHECK (item_id ~ '^rev_[0-9A-HJKMNP-TV-Z]{26}$'),
    workspace_id     TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    field_id         TEXT        NOT NULL REFERENCES nettrades_review_field (field_id),
    asked_by         TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    -- waiting: for somebody to take it; asked: assigned_to has it until
    -- due_at; answered; withdrawn: by who asked; deleted: its texts are gone.
    state            TEXT        NOT NULL DEFAULT 'waiting' CHECK (state IN
                                 ('waiting', 'asked', 'answered', 'withdrawn', 'deleted')),
    conversation     TEXT        NOT NULL DEFAULT '' CHECK (length(conversation) <= 200),
    question         TEXT        NOT NULL CHECK (length(question) <= 50000),
    -- What the AI answered, and the model and version. '' for a question that
    -- goes to a person at once.
    ai_answer        TEXT        NOT NULL DEFAULT '' CHECK (length(ai_answer) <= 100000),
    model            TEXT        NOT NULL DEFAULT '' CHECK (length(model) <= 300),
    note             TEXT        NOT NULL DEFAULT '' CHECK (length(note) <= 5000),
    data_class       TEXT        NOT NULL CHECK (data_class ~ '^[a-z][a-z-]{1,40}$'),
    -- Personal data of a special category (GDPR, Article 9).
    special_category BOOLEAN     NOT NULL DEFAULT false,
    -- Whether it may be used for training: NULL means that nobody has said.
    training_consent BOOLEAN,
    objected_at      TIMESTAMPTZ,
    assigned_to      TEXT        REFERENCES nettrades_principal (principal_id),
    due_at           TIMESTAMPTZ,
    -- When the routing looks at a waiting item again. NULL: everybody who
    -- could be asked has been; somebody has to take it from the list.
    route_at         TIMESTAMPTZ DEFAULT now(),
    escalated_at     TIMESTAMPTZ,
    verdict          TEXT        CHECK (verdict IN ('approve', 'correct', 'answer')),
    answer           TEXT        NOT NULL DEFAULT '' CHECK (length(answer) <= 100000),
    answered_by      TEXT        REFERENCES nettrades_principal (principal_id),
    answered_at      TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((state = 'asked') = (assigned_to IS NOT NULL)),
    CHECK ((state = 'asked') = (due_at IS NOT NULL)),
    CHECK (state = 'waiting' OR route_at IS NULL),
    CHECK (state <> 'answered' OR (verdict IS NOT NULL AND answered_at IS NOT NULL
                                   AND answered_by <> asked_by)),
    CHECK (state <> 'deleted' OR (question = '' AND ai_answer = '' AND note = ''
                                  AND answer = '' AND conversation = ''))
);
-- Each index holds only what its question is about, so it stays small however
-- many items there are.
CREATE INDEX IF NOT EXISTS nettrades_review_item_mine
    ON nettrades_review_item (asked_by, item_id DESC) WHERE state <> 'deleted';
CREATE INDEX IF NOT EXISTS nettrades_review_item_assigned
    ON nettrades_review_item (assigned_to, item_id) WHERE state = 'asked';
CREATE INDEX IF NOT EXISTS nettrades_review_item_due
    ON nettrades_review_item (due_at) WHERE state = 'asked';
CREATE INDEX IF NOT EXISTS nettrades_review_item_waiting
    ON nettrades_review_item (field_id, item_id) WHERE state = 'waiting';
CREATE INDEX IF NOT EXISTS nettrades_review_item_route
    ON nettrades_review_item (route_at) WHERE state = 'waiting' AND route_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_review_item_answered
    ON nettrades_review_item (answered_by, item_id DESC) WHERE state = 'answered';

CREATE TABLE IF NOT EXISTS nettrades_review_ask (
    item_id      TEXT        NOT NULL REFERENCES nettrades_review_item (item_id),
    principal_id TEXT        NOT NULL REFERENCES nettrades_principal (principal_id),
    asked_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at     TIMESTAMPTZ,
    outcome      TEXT        CHECK (outcome IN ('answered', 'passed', 'timed_out', 'withdrawn')),
    PRIMARY KEY (item_id, principal_id),
    CHECK ((outcome IS NULL) = (ended_at IS NULL))
);

CREATE TABLE IF NOT EXISTS nettrades_review_change (
    id         BIGSERIAL   NOT NULL,
    action     TEXT        NOT NULL CHECK (action ~ '^[a-z_]{2,40}$'),
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id, changed_at)
) PARTITION BY RANGE (changed_at);
CREATE TABLE IF NOT EXISTS nettrades_review_change_other
    PARTITION OF nettrades_review_change DEFAULT;
CREATE INDEX IF NOT EXISTS nettrades_review_change_at
    ON nettrades_review_change (changed_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_review_field', 'nettrades_reviewer',
        'nettrades_field_reviewer', 'nettrades_review_item', 'nettrades_review_ask',
        'nettrades_review_change'] LOOP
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
                    'review_asked', 'review_answered', 'review_unanswered'));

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
      FROM nettrades_review_change;

-- As in 0026, and also for the records of the reviews.
CREATE OR REPLACE FUNCTION nettrades_keep_months(event_table TEXT, keep_days INTEGER)
    RETURNS SETOF TEXT
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = public, pg_temp
    SET lock_timeout = '2s'
    SET timezone = 'UTC' AS $$
DECLARE
    moment TEXT := CASE event_table
        WHEN 'nettrades_inference_request' THEN 'created_at'
        WHEN 'nettrades_signin_event' THEN 'occurred_at'
        WHEN 'nettrades_egress_audit' THEN 'initiated_at'
        WHEN 'nettrades_file_change' THEN 'changed_at'
        WHEN 'nettrades_review_change' THEN 'changed_at' END;
    rest TEXT := event_table || '_other';
    first DATE;
    part TEXT;
BEGIN
    IF moment IS NULL THEN
        RAISE EXCEPTION 'no event table %', event_table;
    END IF;
    IF keep_days IS NULL OR keep_days < 30 THEN
        RAISE EXCEPTION 'at least 30 days are kept';
    END IF;
    -- One at a time, should two replicas be at it.
    PERFORM pg_advisory_xact_lock(hashtextextended('nettrades_keep_months ' || event_table, 0));

    -- This month and the next three, and any month whose rows are in the
    -- default partition. Attached rather than created in place: rows go on
    -- being stored meanwhile.
    FOR first IN EXECUTE format(
        'SELECT generate_series(date_trunc(''month'', now()),'
        ' date_trunc(''month'', now()) + interval ''3 months'', ''1 month'')::date'
        ' UNION SELECT date_trunc(''month'', %I)::date FROM %I ORDER BY 1', moment, rest)
    LOOP
        part := event_table || to_char(first, '"_p"YYYY_MM');
        CONTINUE WHEN to_regclass('public.' || part) IS NOT NULL;
        EXECUTE format('CREATE TABLE %I (LIKE %I INCLUDING DEFAULTS INCLUDING CONSTRAINTS'
                       ' INCLUDING STORAGE)', part, event_table);
        EXECUTE format('WITH moved AS (DELETE FROM %I WHERE %I >= %L AND %I < %L RETURNING *)'
                       ' INSERT INTO %I SELECT * FROM moved',
                       rest, moment, first, moment, first + interval '1 month', part);
        EXECUTE format('ALTER TABLE %I ATTACH PARTITION %I FOR VALUES FROM (%L) TO (%L)',
                       event_table, part, first, (first + interval '1 month')::date);
    END LOOP;

    -- Months that ended before the time that is kept.
    FOR part IN
        SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
         WHERE i.inhparent = ('public.' || event_table)::regclass
           AND c.relname ~ '_p[0-9]{4}_[0-9]{2}$'
           AND to_date(right(c.relname, 7), 'YYYY_MM') + interval '1 month'
               <= now() - make_interval(days => keep_days)
         ORDER BY 1
    LOOP
        EXECUTE format('DROP TABLE %I', part);
        RETURN NEXT part;
    END LOOP;
END
$$;

SELECT nettrades_keep_months('nettrades_review_change', 3650);
