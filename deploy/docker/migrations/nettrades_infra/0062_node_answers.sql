-- =============================================================================
-- 0062_node_answers.sql - computers that answer for the organisation (#611,
-- ADR-024)
-- =============================================================================
-- answers: whether a NODE may be asked other people's questions. An
-- administrator turns it on for each computer; a NODE that joins has it off,
-- also when it joins again.
--
-- A change reaches every replica at once, like that of a revoked NODE
-- (0024). It has a name of its own, because the NODE stays.
--
-- nettrades_inference_request.placement says "computers" for an answer of
-- theirs, with the provider "Computers", as the RPC cluster does (0020).
--
-- Expand only (ADR-041): a column with a default, one more action and one more
-- placement. An older version runs with it.
-- =============================================================================
ALTER TABLE nettrades_node_credential
    ADD COLUMN IF NOT EXISTS answers BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE nettrades_node_change DROP CONSTRAINT IF EXISTS nettrades_node_change_action_check;
ALTER TABLE nettrades_node_change ADD CONSTRAINT nettrades_node_change_action_check
    CHECK (action IN ('create_token', 'revoke_token', 'enrol', 'revoke', 'answers'));

ALTER TABLE nettrades_inference_request
    DROP CONSTRAINT IF EXISTS nettrades_inference_request_placement_check,
    DROP CONSTRAINT IF EXISTS nettrades_inference_request_check,
    ADD CONSTRAINT nettrades_inference_request_placement_check
        CHECK (placement IN ('local', 'cluster', 'computers', 'provider')),
    ADD CONSTRAINT nettrades_inference_request_check
        CHECK ((placement IN ('cluster', 'computers', 'provider')) = (provider IS NOT NULL));

CREATE OR REPLACE FUNCTION nettrades_announce_node_answers() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_notify('nettrades_changes', 'node_answers:' || NEW.target);
    RETURN NULL;
END
$$;

CREATE OR REPLACE TRIGGER announce_answers
    AFTER INSERT ON nettrades_node_change
    FOR EACH ROW WHEN (NEW.action = 'answers')
    EXECUTE FUNCTION nettrades_announce_node_answers();
