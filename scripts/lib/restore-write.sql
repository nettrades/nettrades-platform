-- =============================================================================
-- FILE: scripts/lib/restore-write.sql
-- PURPOSE:
--   After restore.sh loaded a backup and brought its tables up to date, before
--   any service starts: what was decided since the backup counts again (#622).
--   restore-read.sql read it from the database that was there before.
--
--   - Conversations that people deleted are deleted again. The rules, the holds
--     and who may read others' conversations are those of before the restore,
--     so what a hold covers stays, and the record of it is complete. What
--     somebody wanted to be forgotten is forgotten again.
--   - Who was closed, and what was revoked or removed, stays so. A NODE keeps
--     the key that it has now.
--   - Projects that were deleted are deleted again, with their documents, and
--     nobody gets back into one that they were taken out of.
--   - Data that were deleted because their person asked for it are deleted again:
--     the job people.erase does it as soon as the services are there.
--   - The operational mode is the stricter one of the two.
--
--   Nothing is given back this way: people, keys and roles that were added since
--   the backup are gone, as after every restore.
--
--   All of it is one transaction. Prints what it did, a line for each kind.
--
-- SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
-- =============================================================================
\set ON_ERROR_STOP on
\set QUIET on
SET client_min_messages = warning;
SET search_path = public, pg_temp;
BEGIN;

CREATE FUNCTION pg_temp.carry() RETURNS TABLE (what TEXT, number BIGINT)
    LANGUAGE plpgsql AS $$
DECLARE
    kinds CONSTANT TEXT[][] := ARRAY[
        -- kind, table, its key, the time, what goes with it, for a person
        ['person', 'nettrades_principal', 'principal_id', 'disabled_at', 'disabled_by, disabled_reason', 'accounts closed again'],
        ['key', 'nettrades_application_key', 'key_id', 'revoked_at', 'revoked_by, revoked_reason', 'application keys revoked again'],
        ['invitation', 'nettrades_invitation', 'invitation_id', 'revoked_at', 'revoked_by', 'invitations taken back again'],
        ['node_token', 'nettrades_node_enrolment_token', 'id', 'revoked_at', 'revoked_by', 'join tokens revoked again'],
        ['node_token', 'nettrades_node_enrolment_token', 'id', 'used_at', 'used_by_node_key', 'join tokens used already'],
        ['node', 'nettrades_node_credential', 'node_key', 'revoked_at', '', 'NODEs removed again'],
        ['peer', 'nettrades_wireguard_peer', 'peer_id', 'revoked_at', 'revoked_by', 'VPN connections revoked again']];
    k TEXT[];
    more TEXT;
BEGIN
    IF (SELECT array_agg(tenant_id ORDER BY tenant_id) FROM nettrades_tenant) IS DISTINCT FROM
       (SELECT array_agg(line #>> '{row,tenant_id}' ORDER BY line #>> '{row,tenant_id}')
          FROM carried WHERE line->>'kind' = 'tenant') THEN
        RETURN QUERY SELECT 'the backup is of another installation: nothing was carried over', NULL::BIGINT;
        RETURN;
    END IF;

    INSERT INTO nettrades_conversation_rules OVERRIDING SYSTEM VALUE
        SELECT r.* FROM carried, jsonb_populate_record(NULL::nettrades_conversation_rules, line->'row') r
         WHERE line->>'kind' = 'rules' ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS number = ROW_COUNT; what := 'changes of the rules for conversations'; RETURN NEXT;
    PERFORM setval(pg_get_serial_sequence('nettrades_conversation_rules', 'version'), max(version))
       FROM nettrades_conversation_rules HAVING max(version) IS NOT NULL;

    INSERT INTO nettrades_conversation_hold AS h
        SELECT r.* FROM carried, jsonb_populate_record(NULL::nettrades_conversation_hold, line->'row') r
         WHERE line->>'kind' = 'hold'
        ON CONFLICT (hold_id) DO UPDATE SET ends_at = EXCLUDED.ends_at, ended_by = EXCLUDED.ended_by,
            end_reason = EXCLUDED.end_reason
         WHERE (h.ends_at, h.ended_by) IS DISTINCT FROM (EXCLUDED.ends_at, EXCLUDED.ended_by);
    GET DIAGNOSTICS number = ROW_COUNT; what := 'holds'; RETURN NEXT;

    INSERT INTO nettrades_conversation_access AS a
        SELECT r.* FROM carried, jsonb_populate_record(NULL::nettrades_conversation_access, line->'row') r
         WHERE line->>'kind' = 'access'
           AND EXISTS (SELECT 1 FROM nettrades_principal p WHERE p.principal_id = r.reader)
        ON CONFLICT (access_id) DO UPDATE SET ends_at = EXCLUDED.ends_at, ended_by = EXCLUDED.ended_by
         WHERE (a.ends_at, a.ended_by) IS DISTINCT FROM (EXCLUDED.ends_at, EXCLUDED.ended_by);
    GET DIAGNOSTICS number = ROW_COUNT; what := 'rights to read conversations'; RETURN NEXT;

    -- The record, and after it what people deleted.
    CREATE TEMP TABLE record ON COMMIT DROP AS
        SELECT r.* FROM carried, jsonb_populate_record(NULL::nettrades_conversation_change, line->'row') r
         WHERE line->>'kind' = 'record';
    INSERT INTO nettrades_conversation_change SELECT * FROM record ON CONFLICT DO NOTHING;
    PERFORM setval(pg_get_serial_sequence('nettrades_conversation_change', 'id'), max(id))
       FROM record HAVING max(id) IS NOT NULL;
    UPDATE nettrades_conversation c SET deleted_at = r.changed_at FROM record r
     WHERE r.action = 'delete' AND c.principal_id = r.changed_by AND c.deleted_at IS NULL
       AND (c.conversation_id = r.target
            OR (r.target = c.principal_id AND c.created_at <= r.changed_at
                AND r.detail->'places' @> jsonb_build_array(jsonb_build_array(c.workspace_id, c.agents))));
    GET DIAGNOSTICS number = ROW_COUNT; what := 'conversations deleted again'; RETURN NEXT;
    DELETE FROM nettrades_memory m USING record r
     WHERE r.action = 'forget' AND m.principal_id = r.changed_by
       AND m.workspace_id = r.detail->>'workspace_id'
       AND (m.memory_id = r.target OR (r.target = m.principal_id AND m.created_at <= r.changed_at));
    GET DIAGNOSTICS number = ROW_COUNT; what := 'memories deleted again'; RETURN NEXT;

    -- A NODE that joined again has another key.
    UPDATE nettrades_node_credential n SET public_key = r.public_key, endpoint = r.endpoint,
           created_at = r.created_at, revoked_at = r.revoked_at
      FROM carried, jsonb_populate_record(NULL::nettrades_node_credential, line->'row') r
     WHERE line->>'kind' = 'node' AND n.node_key = r.node_key AND n.public_key <> r.public_key;
    GET DIAGNOSTICS number = ROW_COUNT; what := 'NODEs with a new key'; RETURN NEXT;

    FOREACH k SLICE 1 IN ARRAY kinds LOOP
        SELECT coalesce(string_agg(format(', %1$I = r.%1$I', btrim(c)), ''), '') INTO more
          FROM regexp_split_to_table(k[5], ',') c WHERE btrim(c) <> '';
        EXECUTE format('UPDATE %1$I t SET %3$I = r.%3$I %4$s FROM carried,'
                       ' jsonb_populate_record(NULL::%1$I, line->''row'') r'
                       ' WHERE line->>''kind'' = %5$L AND t.%2$I = r.%2$I'
                       ' AND t.%3$I IS NULL AND r.%3$I IS NOT NULL'
                       -- An invitation that was accepted before the backup stays so.
                       ' AND to_jsonb(t)->>''accepted_at'' IS NULL', k[2], k[3], k[4], more, k[1]);
        GET DIAGNOSTICS number = ROW_COUNT; what := k[6]; RETURN NEXT;
    END LOOP;

    DELETE FROM nettrades_tenant_role t USING carried
     WHERE line->>'kind' = 'role' AND t.principal_id = line #>> '{row,principal_id}'
       AND t.role = line #>> '{row,role}';
    GET DIAGNOSTICS number = ROW_COUNT; what := 'roles taken away again'; RETURN NEXT;
    DELETE FROM nettrades_workspace_membership t USING carried
     WHERE line->>'kind' = 'member' AND t.principal_id = line #>> '{row,principal_id}'
       AND t.workspace_id = line #>> '{row,workspace_id}' AND line #>> '{row,role}' IS NULL;
    GET DIAGNOSTICS number = ROW_COUNT; what := 'people taken out of workspaces again'; RETURN NEXT;
    UPDATE nettrades_workspace_membership t SET role = line #>> '{row,role}' FROM carried
     WHERE line->>'kind' = 'member' AND t.principal_id = line #>> '{row,principal_id}'
       AND t.workspace_id = line #>> '{row,workspace_id}' AND t.role <> line #>> '{row,role}';
    GET DIAGNOSTICS number = ROW_COUNT; what := 'roles in workspaces'; RETURN NEXT;
    DELETE FROM nettrades_group t USING carried
     WHERE line->>'kind' = 'group' AND t.group_id = line #>> '{row,group_id}';
    GET DIAGNOSTICS number = ROW_COUNT; what := 'groups deleted again'; RETURN NEXT;
    DELETE FROM nettrades_group_member t USING carried
     WHERE line->>'kind' = 'group_member' AND t.principal_id = line #>> '{row,principal_id}'
       AND t.group_id = line #>> '{row,group_id}';
    GET DIAGNOSTICS number = ROW_COUNT; what := 'people taken out of groups again'; RETURN NEXT;
    DELETE FROM nettrades_group_workspace t USING carried
     WHERE line->>'kind' = 'group_workspace' AND t.group_id = line #>> '{row,group_id}'
       AND t.workspace_id = line #>> '{row,workspace_id}';
    GET DIAGNOSTICS number = ROW_COUNT; what := 'workspaces closed for groups again'; RETURN NEXT;

    -- First who isn't in a project any more, then what is gone altogether.
    DELETE FROM nettrades_project_member t USING carried
     WHERE line->>'kind' = 'project_member' AND t.project_id = line #>> '{row,project_id}'
       AND t.principal_id = line #>> '{row,principal_id}' AND line #>> '{row,role}' IS NULL;
    GET DIAGNOSTICS number = ROW_COUNT; what := 'people taken out of projects again'; RETURN NEXT;
    UPDATE nettrades_project_member t SET role = line #>> '{row,role}' FROM carried
     WHERE line->>'kind' = 'project_member' AND t.project_id = line #>> '{row,project_id}'
       AND t.principal_id = line #>> '{row,principal_id}' AND t.role <> line #>> '{row,role}';
    GET DIAGNOSTICS number = ROW_COUNT; what := 'roles in projects'; RETURN NEXT;
    CREATE TEMP TABLE gone ON COMMIT DROP AS
        SELECT DISTINCT line #>> '{row,project_id}' AS project_id FROM carried
         WHERE line->>'kind' = 'project';
    DELETE FROM nettrades_project_member t USING gone WHERE t.project_id = gone.project_id;
    DELETE FROM nettrades_document t USING gone WHERE t.project_id = gone.project_id;
    UPDATE nettrades_file t SET state = 'deleted', deleted_at = now() FROM gone
     WHERE t.project_id = gone.project_id AND t.state = 'ready';
    UPDATE nettrades_project t SET deleted_at = now(), sealed = NULL FROM gone
     WHERE t.project_id = gone.project_id AND t.deleted_at IS NULL;
    GET DIAGNOSTICS number = ROW_COUNT; what := 'projects deleted again'; RETURN NEXT;

    INSERT INTO nettrades_erasure AS e (principal_id, received_on, started_by, started_at)
        SELECT r.principal_id, r.received_on, r.started_by, r.started_at
          FROM carried, jsonb_populate_record(NULL::nettrades_erasure, line->'row') r
         WHERE line->>'kind' = 'erasure'
           AND EXISTS (SELECT 1 FROM nettrades_principal p WHERE p.principal_id = r.principal_id)
        ON CONFLICT DO NOTHING;
    -- One that was finished when the backup was made has nothing in it.
    SELECT count(*) INTO number FROM nettrades_erasure WHERE finished_at IS NULL;
    what := 'people whose data are deleted again'; RETURN NEXT;
    IF number > 0 THEN
        UPDATE nettrades_job SET next_run_at = now() WHERE name = 'people.erase';
    END IF;

    WITH now AS (
        SELECT line #>> '{row,mode}' AS mode FROM carried WHERE line->>'kind' = 'mode'
    ), changed AS (
        UPDATE nettrades_operational_mode m SET mode = now.mode, changed_by = 'restore', changed_at = now()
          FROM now, nettrades_operational_mode old
         WHERE old.id = m.id
           AND array_position(ARRAY['sovereign', 'hybrid', 'cloud'], now.mode)
             < array_position(ARRAY['sovereign', 'hybrid', 'cloud'], m.mode)
        RETURNING old.mode AS previous, m.mode AS mode
    )
    INSERT INTO nettrades_operational_mode_change (previous_mode, mode, changed_by)
        SELECT previous, mode, 'restore' FROM changed;
    GET DIAGNOSTICS number = ROW_COUNT; what := 'stricter operational mode'; RETURN NEXT;
END
$$;

CREATE TEMP TABLE carried (line JSONB) ON COMMIT DROP;
\pset format unaligned
\pset tuples_only on
\pset fieldsep ': '
\copy carried FROM STDIN
-- THE LINES come here: restore.sh puts them in.
SELECT * FROM pg_temp.carry() WHERE number IS NULL OR number > 0;
COMMIT;
