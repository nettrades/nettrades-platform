-- =============================================================================
-- 0040_conversations.sql - people's conversations, on the Coordinator (#643)
-- =============================================================================
--   nettrades_conversation         a row for each conversation of a person in a
--                                  workspace. Its title is encrypted.
--   nettrades_message              what was asked and answered. A message is
--                                  never changed or replaced: another answer
--                                  to the same question, or a question that
--                                  was asked again in other words, is one
--                                  more message with the same parent.
--   nettrades_conversation_change  a record per deletion, download and upload,
--                                  by month, also in nettrades_audit. It says
--                                  how many, never what was in them.
--
-- src/core/conversations.py makes and reads them. The texts are encrypted
-- with a key that comes from the files' key (0026). words is what a person
-- finds their own messages by: keyed hashes that differ for every person.
--
-- Both tables are partitioned by the person, so what a person does reads one
-- of 32 parts. Row-Level Security shows the role nettrades_workspace_scope
-- only what belongs to the person in nettrades.principal_id.
--
-- Expand only (ADR-041): new tables, and one more in the view and in
-- nettrades_keep_months().
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_conversation (
    conversation_id TEXT        NOT NULL CHECK (conversation_id ~ '^cnv_[0-9A-HJKMNP-TV-Z]{26}$'),
    principal_id    TEXT        NOT NULL,
    workspace_id    TEXT        NOT NULL REFERENCES nettrades_workspace (workspace_id),
    key_id          TEXT        NOT NULL REFERENCES nettrades_file_key (key_id),
    title           BYTEA       NOT NULL,
    -- Whether an agent took part. If not, only models did.
    agents          BOOLEAN     NOT NULL DEFAULT false,
    -- The number that the last message got, and the one a person sees last.
    last_number     INTEGER     NOT NULL DEFAULT 0,
    shown           INTEGER     NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- When the last message came.
    changed_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Since then nobody sees it, and the clean-up removes it.
    deleted_at      TIMESTAMPTZ,
    PRIMARY KEY (principal_id, conversation_id)
) PARTITION BY HASH (principal_id);

CREATE TABLE IF NOT EXISTS nettrades_message (
    principal_id    TEXT        NOT NULL,
    conversation_id TEXT        NOT NULL,
    number          INTEGER     NOT NULL CHECK (number > 0),
    -- The message before it; 0: it is the first one.
    parent          INTEGER     NOT NULL CHECK (parent >= 0 AND parent < number),
    role            TEXT        NOT NULL CHECK (role IN ('user', 'assistant')),
    -- writing: the answer isn't complete; stopped: the person stopped it;
    -- failed: it ended with an error.
    state           TEXT        NOT NULL CHECK (state IN ('writing', 'complete', 'stopped', 'failed')),
    sealed          BYTEA,
    words           BIGINT[]    NOT NULL DEFAULT '{}',
    -- What the person noted about it: a question to an expert, a rating.
    marks           JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (principal_id, conversation_id, number),
    FOREIGN KEY (principal_id, conversation_id)
        REFERENCES nettrades_conversation (principal_id, conversation_id),
    CHECK (state = 'writing' OR sealed IS NOT NULL)
) PARTITION BY HASH (principal_id);

DO $$
DECLARE t TEXT; n INTEGER;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_conversation', 'nettrades_message'] LOOP
        FOR n IN 0..31 LOOP
            EXECUTE format('CREATE TABLE IF NOT EXISTS %I PARTITION OF %I'
                           ' FOR VALUES WITH (MODULUS 32, REMAINDER %s)',
                           t || '_h' || to_char(n, 'FM00'), t, n);
        END LOOP;
    END LOOP;
END
$$;

-- A person's list, the last one first.
CREATE INDEX IF NOT EXISTS nettrades_conversation_list
    ON nettrades_conversation (principal_id, changed_at DESC, conversation_id DESC)
    WHERE deleted_at IS NULL;
-- What the clean-up looks for: by workspace and age, because how long a
-- conversation is kept can differ from one workspace to the next.
CREATE INDEX IF NOT EXISTS nettrades_conversation_deleted
    ON nettrades_conversation (workspace_id, agents, changed_at) WHERE deleted_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS nettrades_conversation_age
    ON nettrades_conversation (workspace_id, agents, changed_at) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS nettrades_conversation_change (
    id         BIGSERIAL   NOT NULL,
    action     TEXT        NOT NULL CHECK (action ~ '^[a-z][a-z_]{1,30}$'),
    target     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id, changed_at)
) PARTITION BY RANGE (changed_at);
CREATE TABLE IF NOT EXISTS nettrades_conversation_change_other
    PARTITION OF nettrades_conversation_change DEFAULT;
CREATE INDEX IF NOT EXISTS nettrades_conversation_change_at
    ON nettrades_conversation_change (changed_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nettrades_conversation', 'nettrades_message',
                             'nettrades_conversation_change'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS application ON %I', t);
        EXECUTE format('CREATE POLICY application ON %I TO nettrades_app, nettrades_migrate'
                       ' USING (true) WITH CHECK (true)', t);
        EXECUTE format('REVOKE ALL ON %I FROM nettrades_workspace_scope', t);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['nettrades_conversation', 'nettrades_message'] LOOP
        EXECUTE format('DROP POLICY IF EXISTS person_scope ON %I', t);
        EXECUTE format('CREATE POLICY person_scope ON %I TO nettrades_workspace_scope'
                       ' USING (principal_id = current_setting(''nettrades.principal_id'', true))'
                       ' WITH CHECK (principal_id = current_setting(''nettrades.principal_id'', true))', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO nettrades_workspace_scope', t);
    END LOOP;
END
$$;
GRANT INSERT ON nettrades_conversation_change TO nettrades_workspace_scope;
GRANT USAGE ON SEQUENCE nettrades_conversation_change_id_seq TO nettrades_workspace_scope;
DROP POLICY IF EXISTS person_scope ON nettrades_conversation_change;
CREATE POLICY person_scope ON nettrades_conversation_change
    FOR INSERT TO nettrades_workspace_scope
    WITH CHECK (changed_by = current_setting('nettrades.principal_id', true));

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
      FROM nettrades_fairness_change
    UNION ALL
    SELECT 'connection', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_connection_change
    UNION ALL
    SELECT 'update', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_update_change
    UNION ALL
    SELECT 'conversation', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_conversation_change;

-- As in 0027, and also for the records of the conversations.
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
        WHEN 'nettrades_review_change' THEN 'changed_at'
        WHEN 'nettrades_conversation_change' THEN 'changed_at' END;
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

SELECT nettrades_keep_months('nettrades_conversation_change', 3650);
