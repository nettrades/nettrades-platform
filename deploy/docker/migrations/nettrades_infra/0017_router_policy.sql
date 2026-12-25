-- =============================================================================
-- 0017_router_policy.sql: how the administrator wants requests routed, and
-- what the router did with each request (#435, ADR-045 decisions 3 and 9)
-- =============================================================================
--   nettrades_router_policy (exactly one row, id = 1)
--     failover          try the next engine when one fails before it has
--                       sent anything (on by default).
--     max_attempts      how many engines one request may try, 1 to 5.
--     wait_target_ms    how long the first token may take before other
--                       engines come first, 100 ms to 60 s.
--     first_token_limit_seconds
--                       how long an engine may take to begin a streamed
--                       answer while another one is left to try, 1 to 600 s.
--     auto_models       the models the name "auto" stands for, the best
--                       first: a JSON list of {model, images, tools,
--                       context_tokens}, checked by router_policy.validate.
--     changed_by, changed_at
--
--   nettrades_router_policy_change (one row per change)
--     previous and policy (JSON), changed_by, changed_at. Written in the
--     same transaction as the change (src/core/router_policy.py::set_policy).
--
--   nettrades_inference_request (0014) gets three columns, all empty for
--   older rows:
--     served_model      the model that answered; it differs from model only
--                       when the caller asked for "auto" or for none.
--     attempts          how many engines were tried.
--     route_us          microseconds from reading the request to sending it
--                       to the first engine.
--
-- Expand only (ADR-041): two new tables and three new columns without a
-- NOT NULL, so the previous release keeps working against this schema.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_router_policy (
    id                        SMALLINT    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    failover                  BOOLEAN     NOT NULL DEFAULT TRUE,
    max_attempts              SMALLINT    NOT NULL DEFAULT 3
                                          CHECK (max_attempts BETWEEN 1 AND 5),
    wait_target_ms            INTEGER     NOT NULL DEFAULT 2000
                                          CHECK (wait_target_ms BETWEEN 100 AND 60000),
    first_token_limit_seconds INTEGER     NOT NULL DEFAULT 60
                                          CHECK (first_token_limit_seconds BETWEEN 1 AND 600),
    auto_models               JSONB       NOT NULL DEFAULT '[]'::jsonb
                                          CHECK (jsonb_typeof(auto_models) = 'array'),
    changed_by                TEXT        NOT NULL DEFAULT '',
    changed_at                TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO nettrades_router_policy (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS nettrades_router_policy_change (
    id          BIGSERIAL   PRIMARY KEY,
    previous    JSONB       NOT NULL,
    policy      JSONB       NOT NULL,
    changed_by  TEXT        NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE nettrades_router_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_router_policy FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_router_policy;
CREATE POLICY application ON nettrades_router_policy
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

ALTER TABLE nettrades_router_policy_change ENABLE ROW LEVEL SECURITY;
ALTER TABLE nettrades_router_policy_change FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS application ON nettrades_router_policy_change;
CREATE POLICY application ON nettrades_router_policy_change
    TO nettrades_app, nettrades_migrate
    USING (true) WITH CHECK (true);

ALTER TABLE nettrades_inference_request
    ADD COLUMN IF NOT EXISTS served_model TEXT
        CONSTRAINT nettrades_inference_request_served_model_check
        CHECK (length(served_model) <= 200),
    ADD COLUMN IF NOT EXISTS attempts SMALLINT
        CONSTRAINT nettrades_inference_request_attempts_check
        CHECK (attempts >= 0),
    ADD COLUMN IF NOT EXISTS route_us INTEGER
        CONSTRAINT nettrades_inference_request_route_us_check
        CHECK (route_us >= 0);
