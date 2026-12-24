-- =============================================================================
-- 0014_inference_request.sql: one record per request to the Coordinator's
-- OpenAI-compatible inference API (#26)
-- =============================================================================
-- POST /v1/chat/completions writes one row when the request ends:
--
--   request_id     the ID sent back in the X-Request-Id header, so a caller
--                  and an administrator can talk about the same request.
--   key_id, principal_id, workspace_id
--                  who asked: the application key (#179) and its owner and
--                  workspace; all NULL for the service key.
--   model          the model asked for (NULL: the NODEs' default model).
--   placement      where it ran: "local" (this Coordinator's NODEs) or
--                  "provider" (a registered data-centre engine, #180), and
--                  provider, that engine's name. NULL when it ran nowhere.
--   data_class     ADR-037's class the request was placed with.
--   stream         whether the answer was streamed.
--   status         ok; engine_error (the engine answered with an error or
--                  could not be reached); interrupted (the caller went
--                  away, or the stream broke); no_placement (nothing may
--                  serve it).
--   http_status    the status sent to the caller.
--   prompt_tokens, completion_tokens
--                  from the engine's usage, when it gives them.
--   first_token_ms, duration_ms
--                  time to the first streamed chunk, and to the end.
--
-- No row holds the prompt, the answer, or any key: this is a record of use,
-- not of content.
--
-- Row-Level Security: the application's roles see every row; inside
-- tenancy.workspace_scope() a session reads only its own workspace's rows,
-- and cannot change them.
--
-- Expand only (ADR-041): one new table; nothing existing changes.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_inference_request (
    id                BIGSERIAL   PRIMARY KEY,
    request_id        TEXT        NOT NULL UNIQUE CHECK (request_id ~ '^req_[0-9a-f]{32}$'),
    route             TEXT        NOT NULL CHECK (route IN ('chat.completions')),
    key_id            TEXT        REFERENCES nettrades_application_key (key_id),
    principal_id      TEXT        REFERENCES nettrades_principal (principal_id),
    workspace_id      TEXT        REFERENCES nettrades_workspace (workspace_id),
    model             TEXT        CHECK (length(model) <= 200),
    placement         TEXT        CHECK (placement IN ('local', 'provider')),
    provider          TEXT        CHECK (length(provider) <= 100),
    data_class        TEXT        NOT NULL,
    stream            BOOLEAN     NOT NULL,
    status            TEXT        NOT NULL CHECK (status IN ('ok', 'engine_error',
                                      'interrupted', 'no_placement')),
    http_status       INTEGER     NOT NULL CHECK (http_status BETWEEN 100 AND 599),
    prompt_tokens     INTEGER     CHECK (prompt_tokens >= 0),
    completion_tokens INTEGER     CHECK (completion_tokens >= 0),
    first_token_ms    INTEGER     CHECK (first_token_ms >= 0),
    duration_ms       INTEGER     NOT NULL CHECK (duration_ms >= 0),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((placement = 'provider') = (provider IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS nettrades_inference_request_key
    ON nettrades_inference_request (key_id, created_at);
CREATE INDEX IF NOT EXISTS nettrades_inference_request_workspace
    ON nettrades_inference_request (workspace_id, created_at);

ALTER TABLE nettrades_inference_request ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_inference_request FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_inference_request;
CREATE POLICY application ON nettrades_inference_request
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

GRANT SELECT ON nettrades_inference_request TO nettrades_workspace_scope;
DROP POLICY IF EXISTS workspace_scope ON nettrades_inference_request;
CREATE POLICY workspace_scope ON nettrades_inference_request
    FOR SELECT TO nettrades_workspace_scope
    USING (workspace_id = current_setting('nettrades.workspace_id', true));
