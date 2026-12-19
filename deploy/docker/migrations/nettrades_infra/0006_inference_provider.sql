-- =============================================================================
-- 0006_inference_provider.sql: data-centre inference providers registered on
-- the Coordinator (issue #180, ADR-045 decision 1)
-- =============================================================================
-- NVIDIA Dynamo, vLLM or SGLang in the organisation's own data centre, reached
-- through a gateway that requires an API key (src/core/inference_providers.py).
--
--   nettrades_inference_provider (one row per provider)
--     name                the administrator's name for it; also the OpenBao
--                         path secret/nettrades-providers/<name>
--     kind                dynamo, vllm, sglang or openai-compatible
--     endpoint            the gateway's https base URL
--     models              [{name, identity}]: the models it serves, each with
--                         its model identity (ADR-045 decision 2)
--     data_class_ceiling  the most restricted ADR-037 data class it may
--                         receive; it also takes every less restricted class
--     jurisdiction        ISO 3166-1 country code of its site (ADR-040)
--     credential_ref      where the key is in OpenBao. The key itself is never
--                         stored in this database.
--     enabled, status, last_test_at, last_test_error
--                         only enabled providers whose last test passed serve
--
--   nettrades_inference_provider_change (one row per change)
--     register, test, enable, disable, remove; written in the same
--     transaction as the change. Kept after a provider is removed, so it has
--     no foreign key.
--
-- Expand only (ADR-041): two new tables, nothing existing changes, so the
-- previous release keeps working against this schema.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_inference_provider (
    name                TEXT        PRIMARY KEY
                                    CHECK (name ~ '^[a-z0-9][a-z0-9-]{0,62}$'),
    kind                TEXT        NOT NULL
                                    CHECK (kind IN ('dynamo', 'vllm', 'sglang', 'openai-compatible')),
    endpoint            TEXT        NOT NULL CHECK (endpoint LIKE 'https://%'),
    models              JSONB       NOT NULL
                                    CHECK (jsonb_typeof(models) = 'array'
                                           AND jsonb_array_length(models) >= 1),
    data_class_ceiling  TEXT        NOT NULL
                                    CHECK (data_class_ceiling IN ('network', 'organisation',
                                           'confidential-provider', 'trusted-provider',
                                           'shareable')),
    jurisdiction        TEXT        NOT NULL CHECK (jurisdiction ~ '^[A-Z]{2}$'),
    credential_ref      TEXT        NOT NULL,
    enabled             BOOLEAN     NOT NULL DEFAULT TRUE,
    status              TEXT        NOT NULL DEFAULT 'untested'
                                    CHECK (status IN ('untested', 'ok', 'failed')),
    last_test_at        TIMESTAMPTZ,
    last_test_error     TEXT        NOT NULL DEFAULT '',
    created_by          TEXT        NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by          TEXT        NOT NULL,
    changed_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_inference_provider_change (
    id          BIGSERIAL   PRIMARY KEY,
    provider    TEXT        NOT NULL,
    action      TEXT        NOT NULL
                            CHECK (action IN ('register', 'test', 'enable', 'disable', 'remove')),
    detail      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    changed_by  TEXT        NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS nettrades_inference_provider_change_provider
    ON nettrades_inference_provider_change (provider, changed_at);
